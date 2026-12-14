/**
 * @file main.c
 * @brief WiCAN Pro firmware: the composition root (Architecture §11).
 *
 * main owns nothing but the ORDER: init the owners bottom-up, let every
 * component register (settings/log descriptors, HTTP routes, bridge
 * jacks, see components/bridge_endpoints), run the ONE settings apply
 * pass, then start everything. A component that fails to start leaves the
 * device degraded, never bricked (§4.3): boot always completes.
 *
 * Not composed yet (their components don't exist): internal CAN
 * (TWAI), autopid, sleep_manager. The BLE/WiFi coexistence policy hook
 * watches the dev-status bits here when needed: v1 runs both radios
 * (coex firmware arbitrates airtime).
 */
#include <stdio.h>

#include "esp_event.h"

#include "esp_log.h"
#include "esp_netif.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"

#include "api_http.h"
#include "autopid.h"
#include "ha_webhooks.h"
#include "data_destinations.h"
#include "data_logger.h"
#include "sleep_manager.h"
#include "usb_host_manager.h"
#include "usb_acm_cli.h"
#include "espnetlink_link.h"
#include "car_gps.h"
#include "j2534_server.h"
#include "iperf_manager.h"
#include "can_selftest.h"
#include "vpn_manager.h"
#include "ip4_routes.h"
#include "lwip_guard.h"
#include "main_sleep.h"
#include "battery_monitor.h"
#include "ble_http.h"
#include "ble_j2534.h"
#include "ble_manager.h"
#include "cert_manager.h"
#include "bridge_manager.h"
#include "can_manager.h"
#include "cmdline_manager.h"
#include "config_backup.h"
#include "ext_manager.h"
#include "can_isotp_esp.h"
#include "uds_manager.h"
#include "script_engine.h"
#include "dev_status_manager.h"
#include "event_manager.h"
#include "external_storage.h"
#include "filesystem.h"
#include "http_client_manager.h"
#include "flash_jobs.h"
#include "http_server_manager.h"
#include "i2c_bus.h"
#include "web_ui_v2.h"
#include "imu_manager.h"
#include "interface_manager.h"
#include "j1939.h"
#include "led_manager.h"
#include "log_manager.h"
#include "log_sinks.h"
#include "mdns_manager.h"
#include "mqtt_manager.h"
#include "obd_chip.h"
#include "obd_gate.h"
#include "ota_manager.h"
#include "fw_update.h"
#include "partition_migrate.h"
#include "restart_tracker.h"
#include "rtc_manager.h"
#include "security_log.h"
#include "settings_manager.h"
#include "socket_manager.h"
#include "websocket_manager.h"
#include "wifi_manager.h"

#include "button_manager.h"
#if CONFIG_WICAN_MQTT_BENCH_SURFACE
#include "main_bench.h"
#endif
#include "main_boot.h"
#include "main_cli.h"
#include "main_factory.h"
#include "main_glue.h"
#include "main_heap.h"
#include "main_park.h"
#include "main_fw_keys.h"
#include "main_safemode.h"
#include "main_seclog.h"
#if CONFIG_WICAN_SETUP_REQUIRED
#include "first_setup.h"
#include "main_setup.h"
#endif
#include "bridge_endpoints.h"
#include "mqtt_can.h"
#include "translator_gvret.h"
#include "translator_realdash.h"
#include "translator_slcan.h"

static const char *TAG = "main";

void app_main(void)
{
    /* THE VERY FIRST act: button held at power-on = SAFE MODE, a bare
       recovery environment that never loads settings (a corrupt config
       must not be able to crash it). Released = one GPIO read of cost. */
    if (main_safemode_check())
    {
        main_safemode_enter(); /* never returns */
    }

    /* BEFORE any component init: every cJSON allocation firmware-wide
       goes to PSRAM (main_heap policy) */
    main_heap_route_cjson_to_psram();

    /* ---- storage prerequisites ------------------------------------------ */
    esp_err_t err = nvs_flash_init();

    if (err == ESP_ERR_NVS_NO_FREE_PAGES ||
        err == ESP_ERR_NVS_NEW_VERSION_FOUND)
    {
        nvs_flash_erase();
        err = nvs_flash_init();
    }

    if (err != ESP_OK)
    {
        /* settings live on their OWN LittleFS partition, not NVS: a dead
           NVS mainly costs WiFi PHY-cal cache. Degrade, don't loop. */
        ESP_LOGE(TAG, "nvs_flash_init failed: %s (continuing degraded)",
                 esp_err_to_name(err));
    }

    /* ---- log pipeline first: everything below needs somewhere to log -----
       (log_manager_init failure falls back to the raw IDF console) */
    main_boot_init("log_manager_init", log_manager_init);
    /* the internal-stack worker for flash work (2026-10-31): before the
       first component that may run flash work from a PSRAM stack; a boot
       call from this (internal) stack runs in line regardless */
    main_boot_init("flash_jobs_init", flash_jobs_init);
    main_boot_init("restart_tracker_init", restart_tracker_init);

    /* a firmware update awaiting its verify milestone: a run the brake
       would park rolls back to the previous slot instead (never returns
       then); the bootloader's own fallback and a failed boot are recorded
       (fw_update_boot.c). BEFORE the park, AFTER the tracker. */
    main_boot_init("fw_update_boot_check", fw_update_boot_check);

    /* the crash-loop brake: after three runs in a row that crashed before
       they settled, the boot ends here, asleep, before anything else can
       crash again (main_park.c). One call of cost otherwise. */
    main_park_check();

    /* the partition table in flash must be this build's before anything
       mounts a data partition: a unit updated by OTA from the factory
       firmware (v4.5x) still carries the factory table, which has no
       `settings` partition (the 2026-10-10 field report). A migratable
       table is rewritten once and the device restarts (main_boot.c). */
    main_boot_init("partition_migrate_init", partition_migrate_init);
    main_boot_layout();

    main_boot_init("dev_status_manager_init", dev_status_manager_init);
    /* the build id beside the release number (root CMakeLists.txt) */
    dev_status_manager_set_app_build(WICAN_FW_BUILD);

    if (main_boot_layout_followed_migration())
    {
        /* the boots that could not persist (the settings partition was
           missing under the other firmware's table) latched boot_errors:
           void now, and a user who just updated must not see "1 fault" */
        if (dev_status_manager_fault_clear("boot_errors") == ESP_OK)
        {
            ESP_LOGW(TAG, "boot_errors fault cleared: latched while the "
                     "partition table was another firmware's");
        }
    }

    /* ---- HAL + core owners ------------------------------------------------ */
    main_boot_init("external_storage_init", external_storage_init);
    main_boot_init("filesystem_init", filesystem_init);
    /* glue: the composition root wires SD mount events to the /sd backend
       (neither component depends on the other) */
    main_glue_wire_sd();
    main_boot_init("settings_manager_init", settings_manager_init);
    main_boot_init("log_manager_register_settings",
              log_manager_register_settings);
    /* same pattern for the other early-init components: their {cli}
       settings descriptors register here; each component then registers
       its own console commands on the settings boot apply */
    main_boot_init("dev_status_manager_register_settings",
              dev_status_manager_register_settings);
    main_boot_init("restart_tracker_register_settings",
              restart_tracker_register_settings);
    main_boot_init("external_storage_register_settings",
              external_storage_register_settings);
    main_boot_init("filesystem_register_settings",
              filesystem_register_settings);
    /* the security log (item F1 of the EU cybersecurity list): its queue
       from here on, so that whoever reports below is heard; the files are
       read and written from security_log_start() */
    main_boot_init("security_log_init", security_log_init);

    /* §9.2 exception: settings_manager can't register with log_manager
       (cycle), the composition root does it */
    static const log_descriptor_t SETTINGS_LOG =
        { "settings_manager", ESP_LOG_INFO };

    log_manager_register(&SETTINGS_LOG);

    main_boot_init("esp_netif_init", esp_netif_init);
    main_boot_init("esp_event_loop_create_default",
              esp_event_loop_create_default);
    main_boot_init("http_server_manager_init", http_server_manager_init);
    main_boot_init("i2c_bus_init", i2c_bus_init); /* the shared peripheral bus */

    /* ---- components register descriptors / routes / endpoints ------------ */
    main_boot_init("wifi_manager_init", wifi_manager_init);
    /* the bus-conversation gate BEFORE its two requester sides */
    main_boot_init("obd_gate_init", obd_gate_init);
    main_boot_init("obd_chip_init", obd_chip_init);
    main_boot_init("ble_manager_init", ble_manager_init);
    main_boot_init("socket_manager_init", socket_manager_init);
    main_boot_init("websocket_manager_init", websocket_manager_init);
    /* the external log sinks (tcp/udp/ws/file): registers its settings;
       its sinks join log_manager at start (below) */
    main_boot_init("log_sinks_init", log_sinks_init);
    main_boot_init("bridge_manager_init", bridge_manager_init);
    main_boot_init("can_manager_init", can_manager_init);
    /* the J1939 listener reads the native bus: descriptors only here */
    main_boot_init("j1939_init", j1939_init);
    /* optional add-on packs register their settings/jacks/providers
       here (no-op in stock builds, see ext_manager.h) */
    main_boot_init("ext_manager_init", ext_manager_init);
    /* the public build's native ISO-TP provider (esp_isotp over
       can_manager): registers ONLY when no pack did (single-writer
       slot), so right after ext_manager_init and before the slot's
       consumers (uds_manager, j2534_server) start */
    main_boot_init("can_isotp_esp_init", can_isotp_esp_init);
    main_boot_init("uds_manager_init", uds_manager_init);
    main_boot_init("script_engine_init", script_engine_init);
    /* its ECU flash lock, read from NVS just above, reaches the CAN
       transmit path, the web server and the sleep entry from here on */
    main_glue_wire_flash_lock();
    main_boot_init("led_manager_init", led_manager_init);
    main_boot_init("rtc_manager_init", rtc_manager_init);
    main_boot_init("imu_manager_init", imu_manager_init);
    main_boot_init("battery_monitor_init", battery_monitor_init);
    main_boot_init("cert_manager_init", cert_manager_init);
    main_boot_init("http_client_manager_init", http_client_manager_init);
    main_boot_init("mdns_manager_init", mdns_manager_init);
    main_boot_init("mqtt_manager_init", mqtt_manager_init);
    main_boot_init("mqtt_can_init", mqtt_can_init);
    main_boot_init("lwip_guard_init", lwip_guard_init); /* the resolver guard (issue 1024) */
    main_boot_init("ip4_routes_init", ip4_routes_init); /* the VPN's route table */
    main_boot_init("vpn_manager_init", vpn_manager_init);
    main_boot_init("iperf_manager_init", iperf_manager_init);
    /* the CAN self-test (issue #1023): above can_manager and obd_chip */
    main_boot_init("can_selftest_init", can_selftest_init);
    main_boot_init("sleep_manager_init", sleep_manager_init);
    main_boot_init("usb_host_manager_init", usb_host_manager_init);
    main_boot_init("usb_acm_cli_init", usb_acm_cli_init);
    main_boot_init("espnetlink_link_init", espnetlink_link_init);
    main_boot_init("car_gps_init", car_gps_init); /* the car's GPS_* values */
    main_boot_init("j2534_server_init", j2534_server_init);
    /* BLE stream-channel consumers: settings/log descriptors only here;
       their channels register in _start(), before ble_manager_start() */
    main_boot_init("ble_http_init", ble_http_init);
    main_boot_init("ble_j2534_init", ble_j2534_init);
    main_boot_init("cmdline_manager_init", cmdline_manager_init);
    main_boot_init("button_manager_init", button_manager_init);
    main_boot_init("interface_manager_init", interface_manager_init);
    main_boot_init("event_manager_init", event_manager_init); /* BEFORE the
        components that declare sources/actions in their inits */
    main_boot_init("autopid_init", autopid_init); /* /data mounted above */
    main_boot_init("ha_webhooks_init", ha_webhooks_init); /* HA telemetry link */
    main_boot_init("data_destinations_init", data_destinations_init); /* MQTT /
        HTTP(S) / ABRP cyclic pushes of the autopid snapshot */
    main_boot_init("data_logger_init", data_logger_init);
    /* the backup that carries everything: its settings descriptor here, the
       key and the copies worker at start (issue #979) */
    main_boot_init("config_backup_init", config_backup_init);
    main_boot_init("ota_manager_init", ota_manager_init); /* before api_http */
    /* the manifest updater: its settings descriptor and the job record;
       the task at start (2026-10-18) */
    main_boot_init("fw_update_init", fw_update_init);
    main_boot_init("api_http_init", api_http_init);
    /* network-trust lockdown: untrusted STA networks get 403 on every
       inbound admin surface (API/UI/WS); own-AP + USB stay open */
    (void)http_server_manager_set_request_gate(
        wifi_manager_http_request_allowed);
#if CONFIG_WICAN_SETUP_REQUIRED
    /* the first-use rules (items A2 and A5 of the EU cybersecurity list):
       the admin password is mandatory, and until the first one is set the
       page asks for it and nothing else answers. BEFORE the settings'
       apply pass below. Off in a plain build (main/Kconfig.projbuild). */
    http_server_manager_set_password_mandatory(true);
    ESP_LOGI(TAG, "first-use rules on: the admin password is mandatory");
    main_boot_init("first_setup_init", first_setup_init);
#endif
    main_boot_init("wifi_manager_register_http", wifi_manager_register_http);
    main_boot_init("battery_monitor_register_http",
              battery_monitor_register_http);
    main_boot_init("led_manager_register_http", led_manager_register_http);
    main_boot_init("autopid_register_http", autopid_register_http);
    main_boot_init("obd_chip_register_http", obd_chip_register_http);
    main_boot_init("can_selftest_register_http", can_selftest_register_http);
    main_boot_init("ha_webhooks_register_http", ha_webhooks_register_http);
    main_boot_init("data_destinations_register_http",
              data_destinations_register_http);
    main_boot_init("event_manager_register_http", event_manager_register_http);
    main_boot_init("rtc_manager_register_http", rtc_manager_register_http);
    main_boot_init("external_storage_register_http",
              external_storage_register_http);
    main_boot_init("data_logger_register_http", data_logger_register_http);
    main_boot_init("imu_manager_register_http", imu_manager_register_http);
    main_boot_init("cert_manager_register_http", cert_manager_register_http);
    main_boot_init("vpn_manager_register_http", vpn_manager_register_http);
    main_boot_init("sleep_manager_register_http",
              sleep_manager_register_http);
    main_boot_init("usb_host_manager_register_http",
              usb_host_manager_register_http);
    main_boot_init("usb_acm_cli_register_http", usb_acm_cli_register_http);
    main_boot_init("espnetlink_link_register_http",
              espnetlink_link_register_http);
    main_boot_init("j2534_server_register_http",
              j2534_server_register_http);
    main_boot_init("ble_manager_register_http", ble_manager_register_http);
    main_boot_init("can_manager_register_http", can_manager_register_http);
    main_boot_init("j1939_register_http", j1939_register_http);
    main_boot_init("uds_manager_register_http", uds_manager_register_http);
    main_boot_init("script_engine_register_http", script_engine_register_http);
    main_boot_init("config_backup_register_http", config_backup_register_http);
    main_boot_init("fw_update_register_http", fw_update_register_http);
    main_boot_init("security_log_register_http", security_log_register_http);
    /* CLI commands: each component registers its own INSIDE its settings
       apply, gated by its `cli` setting (meatpi 2026-07-05, ownership
       lives in the component, not here); main_cli adds only the
       composites + pending stubs */
    main_boot_init("main_cli_register", main_cli_register);
    /* the adapter layer: fixed jacks now; the settings-named socket/WS
       jacks at its start (after the settings apply pass below) */
    main_boot_init("bridge_endpoints_init", bridge_endpoints_init);
    /* CAN framing codecs (bridge_manager translators): register before
       bridge_manager_start builds the configured bridges. */
    main_boot_init("translator_slcan_init", translator_slcan_init);
    main_boot_init("translator_realdash_init", translator_realdash_init);
    main_boot_init("translator_gvret_init", translator_gvret_init);
    /* built-in web UI: v2 XOR none (Kconfig WICAN_WEBUI). Registers its
       asset table only if it's the selected build; the catch-all is
       installed last, so /api + /ws always win. */
    main_boot_init("web_ui_v2_register", web_ui_v2_register);
    /* glue: OTA session state drives the CRITICAL LED indication */
    main_glue_wire_ota_led();
    /* glue: the product's image names (ota_manager refuses the rest), the
       uplink word for the cellular policy and the HA push's update keys */
    main_glue_wire_fw_update();
    /* whose firmware an update may be: the trusted signing keys and the
       owner's developer mode (item D1; no key in this build, no check) */
    main_fw_keys_wire();
    /* glue: BLE console lines run through cmdline_manager */
    main_glue_wire_ble_cli();
    main_glue_wire_pairing();
    /* glue: the web route's factory reset is the device's full wipe */
    main_glue_wire_factory_reset();
    main_glue_wire_restart_hold();
    /* glue: the web server's logins, refusals and password changes go to
       the security log, and so does what the data logger hands out or
       removes and a format of the SD card */
    main_seclog_wire();

    /* ---- the ONE settings apply pass, then start everything --------------- */
    main_boot_init("settings_manager_start", settings_manager_start);
    main_boot_init("log_manager_start", log_manager_start);
    /* the security log's files, in every mode (the factory default mode
       below sets the passwords, which is what the log is for), and what
       this start is: after a factory reset, after a rollback, in developer
       mode */
    main_boot_init("security_log_start", security_log_start);
    /* the start behind a full factory reset removes the SD card's logs and
       backup copies here: before anything that writes to the card is
       started, and before the factory default mode below, which starts
       nothing (item F2 of the EU cybersecurity list, main_factory.h).
       Every other start reads one NVS key */
    (void)main_factory_boot();
    main_seclog_note_start();

#if CONFIG_WICAN_SETUP_REQUIRED
    /* a device that is not set up (its access point still has the factory
       password, the same on every device) starts no radio and no service:
       the factory default mode INSTEAD of the start pass below (item A1 of
       the EU cybersecurity list, main_setup.h). It ends with a restart */
    if (main_setup_needed())
    {
        main_setup_run(); /* never returns */
    }
#endif

    /* the internal-RAM guard: its 10 s timer latches `internal_ram_low`
       with the heap's numbers. Never started until 2026-11-14 (the status
       manager is passive otherwise, so nobody missed the call): a unit at
       5 KB of internal RAM reported a logger fault and nothing else */
    main_boot_start("dev_status_manager", dev_status_manager_start);

    bool fs_ok = main_boot_start("filesystem", filesystem_start);
    bool sd_ok = main_boot_start("external_storage", external_storage_start);
    /* the shared I2C bus before the three chips on it (2026-12-14): a chip
       the last reset cut off in a transfer is freed, a line held low is
       named once and latched as `i2c_bus_stuck`. The chips' starts below
       then fail degraded, each within its time limit: until this day the
       IMU's had none and a line held low stopped the boot there */
    main_boot_start("i2c_bus", i2c_bus_start);
    /* LED first among the peripherals: boot state is visible early */
    bool led_ok = main_boot_start("led_manager", led_manager_start);
    bool rtc_ok = main_boot_start("rtc_manager", rtc_manager_start);
    bool imu_ok = main_boot_start("imu_manager", imu_manager_start);
    bool batt_ok = main_boot_start("battery_monitor",
                                   battery_monitor_start);
    bool wifi_ok = main_boot_start("wifi_manager", wifi_manager_start);
    /* esp-mdns tracks interface events itself: safe pre-network */
    bool mdns_ok = main_boot_start("mdns_manager", mdns_manager_start);
    /* certs before mqtt: cert_set consumers borrow at start */
    bool cert_ok = main_boot_start("cert_manager", cert_manager_start);
    /* network-gated internally; starts its own waiter task */
    bool mqtt_ok = main_boot_start("mqtt_manager", mqtt_manager_start);
    /* network-gated internally like mqtt; no ordering coupling (meatpi
       2026-07-07: consumers behind the tunnel just retry) */
    main_boot_start("vpn_manager", vpn_manager_start);
    /* passive diagnostic; sessions start from the `iperf` CLI command */
    main_boot_start("iperf_manager", iperf_manager_start);
    /* passive too: a run starts from the page, the route or `can_selftest run` */
    main_boot_start("can_selftest", can_selftest_start);
    /* glue: imu/battery events -> <prefix>/events via the async path */
#if CONFIG_WICAN_MQTT_BENCH_SURFACE
    /* glue: the MQTT bench surface (bench/cmd burst + bench/echo). A bench
       build only since 2026-12-03 (.\build.ps1 -Bench): whoever may publish
       on the broker can make the unit publish a burst, fetch an address and
       store the answer as a file, so no released image carries it. */
    ESP_LOGI(TAG, "MQTT bench surface on: a bench build, not a release image");
    main_boot_start("main_bench", main_bench_start);
#endif
    /* a new image is confirmed to the bootloader HERE, before the OBD chip
       hears a word from it (Ali, 2026-11-21, issue #1075): from the chip's
       bring-up on, no power cut brings the previous firmware back (one from
       6.0.0-beta.5 or older writes its older chip firmware over the chip's
       and pulses the chip's reset line). An image that crashes before this
       line still falls back in the bootloader. No flash access when the
       image is confirmed already (fw_update.h). */
    main_boot_init("fw_update_confirm_start", fw_update_confirm_start);
    /* async since 2026-07-26 (was ~2 s of the 4.1 s boot): returns once
       the bring-up task is launched; consumers gate inside obd_chip, so
       obd=1 in the boot line = launch ok, chip outcome = the component's
       own "started:"/"bring-up failed" log lines */
    bool obd_ok = main_boot_start("obd_chip", obd_chip_start);
    /* channels MUST register before the GATT table is built (below) */
    main_boot_start("ble_http", ble_http_start);
    main_boot_start("ble_j2534", ble_j2534_start);
    bool ble_ok = main_boot_start("ble_manager", ble_manager_start);
    /* arbitration AFTER both radios exist (it actuates them) */
    main_boot_start("interface_manager", interface_manager_start);
    /* AFTER obd_chip + battery_monitor: it polls one, watches the other */
    /* CAN bus up before its consumers (firmware ISO-TP + add-on jacks
     * need the shared handle); pack endpoints are registered before
     * bridge_manager pulls them */
    main_boot_start("can_manager", can_manager_start);
    /* subscribes to the bus that just came up (it never transmits); before
       autopid, which reads its values */
    main_boot_start("j1939", j1939_start);
    main_boot_start("ext_manager", ext_manager_start);
    main_boot_start("uds_manager", uds_manager_start);
    main_boot_start("script_engine", script_engine_start);
    bool apid_ok = main_boot_start("autopid", autopid_start);
    /* HA telemetry poster: reads autopid's snapshot + cached config */
    main_boot_start("ha_webhooks", ha_webhooks_start);
    /* data destinations poster - autopid snapshot -> MQTT / HTTP(S) / ABRP
       (network- and broker-gated inside; mqtt_manager started above) */
    main_boot_start("data_destinations", data_destinations_start);
    /* AFTER external_storage: its writer follows the card mount state */
    main_boot_start("data_logger", data_logger_start);
    /* glue: autopid samples -> the logger's params stream */
    main_glue_wire_autopid_logger();
    /* glue: the battery voltage into the same stream (device.batt_voltage) */
    main_glue_wire_battery_logger();
    /* the backup key (NVS) and the copies worker; AFTER the filesystem, the
       card and every component whose files it mirrors (its first sweep
       runs 20 s later) */
    main_boot_start("config_backup", config_backup_start);
    /* the wired uplink; network-gated consumers pick it up via the
       ETH_CONNECTED bit exactly like the STA */
    main_boot_start("usb_host_manager", usb_host_manager_start);
    main_boot_start("usb_acm_cli", usb_acm_cli_start);
    /* the ESPNetLink dongle as the internet uplink: zero-touch pairing
       over USB, then its WiFi AP (USB = power only) or USB-Ethernet;
       AFTER wifi_manager + usb_host_manager (it reads both) */
    main_boot_start("espnetlink_link", espnetlink_link_start);
    main_boot_start("car_gps", car_gps_start);
    /* glue: dongle GPS fixes (console poll OR the HTTP poll over the
       AP/USB) -> autopid parameters (gps_*), so they flow to HA / logger /
       dashboard / rules like any polled value; and the HTTP cache backs
       /api/gps when there is no console */
    main_glue_wire_gps();
    main_glue_wire_usb_status();
    /* glue: the status poll says which car the live tables belong to */
    main_glue_wire_vehicle_status();
    main_boot_start("j2534_server", j2534_server_start);
    /* glue: button long-press -> config mode (AP up, BLE off);
       start AFTER both radios exist (the callback actuates them) */
    main_glue_wire_button();
    main_boot_start("button_manager", button_manager_start);
    /* glue first (the ordered shutdown callback), then arm, LAST
       among the features: everything it powers down exists by now */
    main_sleep_wire();
    main_boot_start("sleep_manager", sleep_manager_start);
    /* dispatcher + timers; sources/actions registered at inits above */
    bool evt_ok = main_boot_start("event_manager", event_manager_start);
    bool sock_ok = main_boot_start("socket_manager", socket_manager_start);
    /* ws routes must register before http_server_manager_start (below) */
    bool ws_ok = main_boot_start("websocket_manager",
                                 websocket_manager_start);
    /* jacks from the applied settings (socket/WS names) + the USB
       port-B UART: MUST precede bridge_manager_start (registration
       is pre-start only) */
    bool usb_ok = main_boot_start("bridge_endpoints",
                                  bridge_endpoints_start);
    /* mqtt0 jack + canmqtt codec (no-op when mqtt_can disabled),
       same pre-bridge_manager_start registration contract */
    main_boot_start("mqtt_can", mqtt_can_start);
    /* external log sinks AFTER websocket_manager (ws_log channel) and
       external_storage (file sink mount-follow); all gates default off */
    main_boot_start("log_sinks", log_sinks_start);
    bool br_ok = main_boot_start("bridge_manager", bridge_manager_start);
    /* the CLI must be up before bridges pull its endpoint queue */
    bool cli_ok = main_boot_start("cmdline_manager", cmdline_manager_start);
    bool ota_ok = main_boot_start("ota_manager", ota_manager_start);
    /* the manifest updater's task: after ota_manager (its pipe) and the
       network owners (it waits for the network bit itself) */
    bool fwu_ok = main_boot_start("fw_update", fw_update_start);
    /* glue: the names in the certificate the HTTPS server makes for this
       unit at its first start */
    main_glue_wire_https();
    bool http_ok = main_boot_start("http_server_manager",
                                   http_server_manager_start);

    dev_status_manager_set(DEV_STATUS_BIT_AWAKE);

    /* ---- boot report (the system bench parses these lines) ---------------- */
    printf("WICAN BOOT id=%s fs=%d sd=%d led=%d rtc=%d imu=%d batt=%d "
           "wifi=%d mdns=%d cert=%d mqtt=%d obd=%d ble=%d sock=%d ws=%d "
           "bridge=%d cli=%d usb=%d ota=%d http=%d apid=%d evt=%d fwu=%d\n",
           dev_status_manager_device_id(), fs_ok, sd_ok, led_ok, rtc_ok,
           imu_ok, batt_ok, wifi_ok, mdns_ok, cert_ok, mqtt_ok, obd_ok,
           ble_ok, sock_ok, ws_ok, br_ok, cli_ok, usb_ok, ota_ok, http_ok,
           apid_ok, evt_ok, fwu_ok);

    dev_status_memory_t mem;

    /* deep: the PSRAM heap is walked for its largest block, 3 to 4 ms with
       interrupts off. Once, here; the watch below does not. */
    if (dev_status_manager_memory_deep(&mem) == ESP_OK)
    {
        printf("WICAN MEM internal_free=%lu internal_largest=%lu "
               "psram_free=%lu psram_largest=%lu\n",
               (unsigned long)mem.internal.free,
               (unsigned long)mem.internal.largest_block,
               (unsigned long)mem.psram.free,
               (unsigned long)mem.psram.largest_block);
    }

    main_boot_ram_map_print();
    main_boot_health_report();

    ESP_LOGI(TAG, "WiCAN Pro up (v6 composition)");

    /* fragmentation watch: DEBUG-level memory report every 60 s (§12b);
       the flash-churn tripwire rides the same cadence */
    while (true)
    {
        vTaskDelay(pdMS_TO_TICKS(60000));

        main_boot_flash_watch();
        main_boot_flash_jobs_watch();

        /* a run that stayed up RESTART_TRACKER_SETTLE_S is healthy: this
           ends a crash streak (no flash; a no-op once it is marked) */
        (void)restart_tracker_settle(false);

        if (dev_status_manager_memory(&mem) == ESP_OK)
        {
            ESP_LOGD(TAG, "mem: int %lu/%lu (largest %lu, min %lu) "
                     "psram %lu/%lu (min %lu)",
                     (unsigned long)mem.internal.free,
                     (unsigned long)mem.internal.total,
                     (unsigned long)mem.internal.largest_block,
                     (unsigned long)mem.internal.min_free,
                     (unsigned long)mem.psram.free,
                     (unsigned long)mem.psram.total,
                     (unsigned long)mem.psram.min_free);
        }
    }
}
