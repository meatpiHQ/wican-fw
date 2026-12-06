set(main_srcs "main.c"
              "main_boot.c"
              "main_cli.c"
              "main_factory.c"
              "main_fw_keys.c"
              "main_glue.c"
              "main_gps.c"
              "main_heap.c"
              "main_park.c"
              "main_safemode.c"
              "main_seclog.c"
              "main_sleep.c")

# The MQTT bench surface is no part of a released image (2026-12-03): a bench
# build only (main/Kconfig.projbuild, .\build.ps1 -Bench).
if(CONFIG_WICAN_MQTT_BENCH_SURFACE)
    list(APPEND main_srcs "main_bench.c")
endif()

# The factory default mode (item A1 of the EU cybersecurity list) exists in a
# build with the first-use rules only (main/Kconfig.projbuild,
# .\build.ps1 -SetupRequired).
if(CONFIG_WICAN_SETUP_REQUIRED)
    list(APPEND main_srcs "main_setup.c")
endif()

idf_component_register(
    SRCS ${main_srcs}
    INCLUDE_DIRS "."
    EMBED_FILES "web/safemode.html"
    REQUIRES api_http autopid ha_webhooks data_destinations battery_monitor ble_manager bridge_manager
             ble_http ble_j2534
             bridge_endpoints
             can_manager can_selftest j1939 can_isotp_esp ext_manager uds_manager script_engine
             usb_acm_cli espnetlink_link car_gps j2534_server
             data_logger event_manager
             cert_manager cmdline_manager config_backup dev_status_manager
             external_storage filesystem http_client_manager
             http_server_manager i2c_bus
             imu_manager interface_manager iperf_manager led_manager
             log_manager log_sinks mdns_manager
             mqtt_can mqtt_manager obd_chip obd_gate ota_manager partition_migrate
             fw_update
             restart_tracker rtc_manager security_log settings_manager socket_manager
             sleep_manager usb_host_manager vpn_manager ip4_routes lwip_guard flash_jobs
             websocket_manager wifi_manager esp_driver_uart esp_netif
             web_ui_v2
             translator_slcan translator_realdash translator_gvret
             esp_timer nvs_flash app_update spi_flash
             button_manager multipart_upload esp_wifi esp_http_server
             esp_partition esp_driver_gpio
             first_setup
)
