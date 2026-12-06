/**
 * @file main_glue.c
 * @brief Composition glue (Architecture §11): every callback that
 *        connects two components lives here, so neither side ever
 *        depends on the other. app_main wires each one at the boot
 *        point where both sides exist.
 */
#include <stddef.h>

#include "esp_attr.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include <stdio.h>
#include <string.h>

#include "api_http.h"
#include "autopid.h"
#include "battery_monitor.h"
#include "ble_manager.h"
#include "button_manager.h"
#include "can_manager.h"
#include "car_gps.h"
#include "cmdline_manager.h"
#include "data_logger.h"
#include "external_storage.h"
#include "filesystem.h"
#include "fw_update.h"
#include "ha_webhooks.h"
#include "http_server_manager.h"
#include "led_manager.h"
#include "obd_chip.h"
#include "ota_manager.h"
#include "restart_tracker.h"
#include "script_engine.h"
#include "sleep_manager.h"
#include "usb_acm_cli.h"
#include "espnetlink_link.h"
#include "wifi_manager.h"
#include "dev_status_manager.h"
#include "usb_host_manager.h"

#include "main_factory.h"
#include "main_glue.h"
#include "main_seclog.h"

/** Composition glue: SD mount events flip filesystem's /sd backend. */
static void on_sd_event(bool mounted)
{
    filesystem_sd_set_mounted(mounted);
}

/** The SD slot summary for GET /api/status (2026-10-25): the web UI's
 *  notice bar and the pages that mention the card read it on the poll
 *  they make anyway. Composition glue: dev_status_manager must not know
 *  external_storage. False = no card in the slot (no `sd` object). */
static bool sd_summary(dev_status_sd_t *out)
{
    external_storage_status_t st;

    if (external_storage_status(&st) != ESP_OK ||
        st.state == EXTERNAL_STORAGE_ABSENT)
    {
        return false;
    }

    snprintf(out->state, sizeof(out->state), "%s",
             external_storage_state_str(st.state));
    snprintf(out->reason, sizeof(out->reason), "%s", st.reason);
    snprintf(out->name, sizeof(out->name), "%s", st.card_known ? st.name : "");
    out->capacity_bytes = st.card_known ? st.capacity_bytes : 0;
    out->serial = st.card_known ? st.serial : 0;
    return true;
}

void main_glue_wire_sd(void)
{
    external_storage_set_callback(on_sd_event);
    dev_status_manager_set_sd_provider(sd_summary);
}

/** Composition glue: the OTA session drives the "do not power off" LED
 *  indication (fast-blinking red beats everything while flashing). */
static void on_ota_event(ota_manager_state_t state)
{
    static const led_manager_state_t OTA_LED =
        { .mode = LED_MANAGER_BLINK_FAST, .r = 255 };

    if (state == OTA_MANAGER_RECEIVING)
    {
        led_manager_set(LED_MANAGER_PRIO_CRITICAL, &OTA_LED);
    }
    else
    {
        led_manager_clear(LED_MANAGER_PRIO_CRITICAL);
    }

    /* the session's one listener: an image taken or refused is also an
       entry of the security log */
    main_seclog_ota(state);
}

void main_glue_wire_ota_led(void)
{
    ota_manager_set_event_cb(on_ota_event);
}

/** Composition glue: complete CLI lines from the BLE console run through
 *  cmdline_manager; output notifies back over the CLI OUT characteristic
 *  (neither component depends on the other). */
static void ble_cli_sink(const char *data, size_t len, void *arg)
{
    (void)arg;
    ble_manager_cli_write(data, len);
}

static void on_ble_cli_line(const char *line)
{
    /* NimBLE host task context: enqueue only. Inline exec here wedged
     * the BLE stack on long commands (GATT "Unlikely Error"); the
     * dispatcher task runs the line and streams output via the sink.
     * On a full queue the async API answers "busy" itself. */
    (void)cmdline_manager_exec_line_async(line, ble_cli_sink, NULL);
}

void main_glue_wire_ble_cli(void)
{
    ble_manager_set_cli_handler(on_ble_cli_line);
}

/** Composition glue: the ESPNetLink dongle's GPS fixes (usb_acm_cli's
 *  console poll, or espnetlink_link's HTTP poll over the dongle's AP / USB
 *  link) become first-class autopid parameters, so a fix reaches HA
 *  (autopid_data), the data_logger, the dashboard and event rules with no
 *  per-consumer GPS code. Only a live fix is published; the last known
 *  position persists in autopid's cache. Poll-task context: non-blocking.
 *  Since 2026-12-02 only the source GET /api/gps serves publishes (the
 *  `gps_sources` order of usb_acm_cli): a source behind another with a
 *  live fix, or left out of the list, publishes nothing. */
static bool gps_served(usb_acm_gps_src_t mine)
{
    usb_acm_gps_t g;
    usb_acm_gps_src_t src;

    return usb_acm_cli_gps_get_src(&g, &src) == ESP_OK && g.valid &&
           src == mine;
}

static void gps_to_autopid(const usb_acm_gps_t *g, usb_acm_gps_src_t mine)
{
    if (g == NULL || !g->valid || !gps_served(mine))
    {
        return;
    }

    autopid_publish_external("gps_latitude",   "\xC2\xB0", g->latitude);
    autopid_publish_external("gps_longitude",  "\xC2\xB0", g->longitude);
    autopid_publish_external("gps_altitude",   "m",        g->altitude_m);
    autopid_publish_external("gps_speed",      "km/h",     g->speed_kmph);
    autopid_publish_external("gps_heading",    "\xC2\xB0", g->heading_deg);
    autopid_publish_external("gps_satellites", "",
                             (double)g->satellites);
}

/** The car's own fix (car_gps, 2026-11-26) in the dongle-fix shape that
 *  /api/gps and HA's device_tracker read. The car counts no satellites;
 *  its dilution of precision becomes the accuracy as the dongle's HDOP
 *  does (x 5 m). */
static void car_to_acm(const car_gps_fix_t *c, usb_acm_gps_t *g)
{
    memset(g, 0, sizeof(*g));
    g->valid = c->valid;
    g->latitude = c->latitude;
    g->longitude = c->longitude;
    g->altitude_m = c->has_altitude ? c->altitude_m : 0.0;
    g->speed_kmph = c->has_speed ? c->speed_kmph : 0.0;
    g->heading_deg = c->has_heading ? c->heading_deg : 0.0;
    g->accuracy_m = c->has_dop ? (int)(c->dop * 5.0 + 0.5) : 0;
    g->age_ms = c->age_ms;
}

static void usb_gps_to_autopid(const usb_acm_gps_t *g)
{
    gps_to_autopid(g, USB_ACM_GPS_SRC_USB);
}

static void link_gps_to_autopid(const usb_acm_gps_t *g)
{
    gps_to_autopid(g, USB_ACM_GPS_SRC_LINK);
}

/** The car's fix as a source of GET /api/gps (`car` in gps_sources). */
static esp_err_t car_gps_source(usb_acm_gps_t *out)
{
    car_gps_fix_t c;

    if (car_gps_get(&c) != ESP_OK)
    {
        memset(out, 0, sizeof(*out));
        return ESP_ERR_NOT_FOUND;
    }

    car_to_acm(&c, out);
    return ESP_OK;
}

/** The car's fix as the gps_* values, when it is the fix /api/gps serves
 *  (gps_sources). Only what the car sent is published (no altitude of 0
 *  for an altitude it did not send). Poller-task context. */
static void car_gps_to_autopid(const car_gps_fix_t *c)
{
    if (c == NULL || !c->valid || !gps_served(USB_ACM_GPS_SRC_CAR))
    {
        return;
    }

    autopid_publish_external("gps_latitude", "\xC2\xB0", c->latitude);
    autopid_publish_external("gps_longitude", "\xC2\xB0", c->longitude);

    if (c->has_altitude)
    {
        autopid_publish_external("gps_altitude", "m", c->altitude_m);
    }

    if (c->has_speed)
    {
        autopid_publish_external("gps_speed", "km/h", c->speed_kmph);
    }

    if (c->has_heading)
    {
        autopid_publish_external("gps_heading", "\xC2\xB0", c->heading_deg);
    }
}

void main_glue_wire_gps(void)
{
    usb_acm_cli_set_gps_sink(usb_gps_to_autopid);
    espnetlink_link_set_gps_sink(link_gps_to_autopid);
    /* /api/gps (usb_acm_cli's route) serves the first live fix in the
       order of its gps_sources setting (2026-12-02; default usb, link,
       car): the USB connector's own, the dongle's HTTP-polled one (the
       WiFi-modem topology has no console at all), the car's */
    usb_acm_cli_set_gps_source(USB_ACM_GPS_SRC_LINK, espnetlink_link_gps_get);
    usb_acm_cli_set_gps_source(USB_ACM_GPS_SRC_CAR, car_gps_source);
    /* the car's own fix: car_gps assembles the GPS_* AutoPID values (a
       vehicle profile's or the user's own rows, 2026-12-02); they reach
       it through the value sink (main_glue_wire_autopid_logger) */
    car_gps_set_sink(car_gps_to_autopid);
}

/** The USB connector summary for GET /api/status (2026-10-13): the web UI's
 *  header pill and ESPNetLink bar read it on the poll they make anyway.
 *  The kind follows the wizard's own rule (setup.js usbKind): the dongle
 *  whenever espnetlink_link has it in hand (on the wire or as a console),
 *  else an Ethernet driver with a device, else a receiver by its NMEA
 *  stream or the u-blox vendor id, else whatever enumerated. Composition
 *  glue: dev_status_manager must not know the USB components. */
static bool usb_summary(dev_status_usb_t *out)
{
    usb_host_manager_status_t u;
    espnetlink_link_status_t nl;
    usb_acm_gps_t g;

    if (usb_host_manager_status(&u) != ESP_OK)
    {
        return false;
    }

    bool have_nl = espnetlink_link_status(&nl) == ESP_OK;
    bool is_nl = have_nl && (nl.usb_attached || nl.dongle_console ||
                             (u.dev_present && u.dev_vid == 0x303a &&
                              u.dev_pid == 0x4007));

    if (is_nl)
    {
        out->kind = DEV_STATUS_USB_ESPNETLINK;
        snprintf(out->device_id, sizeof(out->device_id), "%s", nl.device_id);
        snprintf(out->sim, sizeof(out->sim), "%s", nl.dongle_sim);
        out->lte = nl.health_valid && nl.lte_connected;
        snprintf(out->operator_name, sizeof(out->operator_name), "%s",
                 nl.operator_name);
        out->fix = nl.gps_valid || (nl.health_valid && nl.dongle_gps_fix);
        out->satellites = espnetlink_link_gps_get(&g) == ESP_OK
                              ? g.satellites : 0;
        out->no_fix_s = nl.no_fix_s;
        out->no_fix_hint = nl.no_fix_hint;
        return true;
    }
    if (u.eth_connected || (u.device_present && u.driver[0] != '\0'))
    {
        out->kind = DEV_STATUS_USB_ETH;
        out->link = u.eth_connected && u.ip[0] != '\0';
        snprintf(out->ip, sizeof(out->ip), "%s", u.ip);
        snprintf(out->product, sizeof(out->product), "%s", u.dev_product);
        return true;
    }
    if (u.dev_present)
    {
        bool nmea = usb_acm_cli_connected() &&
                    strcmp(usb_acm_cli_mode(), "nmea") == 0;

        snprintf(out->product, sizeof(out->product), "%s", u.dev_product);
        if (nmea || u.dev_vid == 0x1546)
        {
            out->kind = DEV_STATUS_USB_GPS;
            out->fix = usb_acm_cli_gps_get(&g) == ESP_OK;
            out->satellites = out->fix ? g.satellites : 0;
            return true;
        }
        out->kind = DEV_STATUS_USB_OTHER;
        return true;
    }
    out->kind = DEV_STATUS_USB_NONE;
    return true;
}

void main_glue_wire_usb_status(void)
{
    dev_status_manager_set_usb_provider(usb_summary);
}

/** The current vehicle summary for GET /api/status (2026-10-26): the web
 *  UI's notice bar and the dashboard say when the live tables belong to a
 *  car whose setup never finished (a device set up on one car and plugged
 *  into another). Composition glue: dev_status_manager must not know
 *  autopid. False = no current car (no `vehicle` object). */
static bool vehicle_summary(dev_status_vehicle_t *out)
{
    autopid_vehicle_summary_t v;

    if (!autopid_vehicle_summary(&v))
    {
        return false;
    }

    snprintf(out->name, sizeof(out->name), "%s", v.name);
    snprintf(out->key, sizeof(out->key), "%s", v.key);
    snprintf(out->vin, sizeof(out->vin), "%s", v.vin);
    out->pending = v.pending;
    out->cars = v.cars;
    return true;
}

void main_glue_wire_vehicle_status(void)
{
    dev_status_manager_set_vehicle_provider(vehicle_summary);
}

/** AutoPID's one value sink, to both who read every sample: the logger
 *  and car_gps (2026-12-02: the GPS_* values make the car's own fix; it
 *  ignores every other name at once). AutoPID's tasks: neither blocks. */
static void autopid_values_out(const char *name, const char *unit,
                               double value, bool changed)
{
    data_logger_autopid_sink(name, unit, value, changed);
    car_gps_value(name, unit, value, changed);
}

/** Composition glue: autopid samples -> the logger's params stream
 *  (gated by data_logger's autopid_log setting; both components stay
 *  ignorant of each other) and car_gps. */
void main_glue_wire_autopid_logger(void)
{
    autopid_set_value_sink(autopid_values_out);
}

/** Composition glue: the unit's battery voltage -> the logger's params
 *  stream as `device.batt_voltage` (2026-11-22, store and forward: the
 *  Home Assistant integration fills the device's Battery Voltage sensor
 *  from it, which stayed flat across a drive). One sample every
 *  BATT_LOG_PERIOD_S, the number the status push carries (two decimals);
 *  the logger's `autopid_log` gate decides: `all` takes every sample,
 *  `changed` one that moved BATT_LOG_STEP_V since the last one it took.
 *  esp_timer task: a cached reading and a ring push, nothing blocks. */
#define BATT_LOG_PERIOD_S 10
#define BATT_LOG_STEP_V   0.05f

static esp_timer_handle_t s_batt_log_timer;

static void batt_log_tick(void *arg)
{
    static float s_last = -1000.0f;
    float volts = 0;

    (void)arg;

    if (battery_monitor_voltage(&volts) != ESP_OK)
    {
        return; /* no reading yet */
    }

    float moved = volts - s_last;
    bool changed = moved >= BATT_LOG_STEP_V || moved <= -BATT_LOG_STEP_V;

    if (changed)
    {
        s_last = volts;
    }

    data_logger_device_sink("batt_voltage",
                            (double)((int)(volts * 100)) / 100.0, changed);
}

void main_glue_wire_battery_logger(void)
{
    const esp_timer_create_args_t args =
    {
        .callback = batt_log_tick,
        .name = "batt_log",
    };

    if (s_batt_log_timer == NULL &&
        esp_timer_create(&args, &s_batt_log_timer) == ESP_OK)
    {
        (void)esp_timer_start_periodic(s_batt_log_timer,
                                       BATT_LOG_PERIOD_S * 1000000ULL);
    }
}

/* ---- button CONFIG MODE (meatpi 2026-07-19, legacy config_mode.c) -----------
 * Long-press while running -> "let me configure the device": BLE off,
 * AP forced up whatever the mode, LED alternating yellow/blue (the
 * legacy pattern), and a 10 min timeout that reboots back into the
 * configured mode: held open while an AP client is attached (someone
 * is mid-configuration). Policy lives HERE: button_manager only reports
 * the press; wifi/ble/led stay ignorant of each other. */

#define GLUE_CONFIG_TIMEOUT_MS 600000

static TaskHandle_t s_cfgmode_task;
static StaticTask_t s_cfgmode_tcb;         /* internal: FreeRTOS object */
static StackType_t s_cfgmode_stack[3072] EXT_RAM_BSS_ATTR; /* LED/count
    only: the radio calls happened before the task spawns */

static void config_mode_task(void *arg)
{
    static const char *TAG = "main";
    bool led_phase = false;
    int idle_ms = 0;

    (void)arg;

    while (idle_ms < GLUE_CONFIG_TIMEOUT_MS)
    {
        /* legacy pattern: alternate solid yellow / solid blue each tick */
        led_manager_state_t s =
        {
            .mode = LED_MANAGER_SOLID,
            .r = led_phase ? 255 : 0,
            .g = led_phase ? 255 : 0,
            .b = led_phase ? 0 : 255,
        };

        led_manager_set(LED_MANAGER_PRIO_ALERT, &s);
        led_phase = !led_phase;

        vTaskDelay(pdMS_TO_TICKS(1000));

        if (wifi_manager_get_ap_station_count() > 0)
        {
            idle_ms = 0; /* someone is configuring: hold the mode open */
        }
        else
        {
            idle_ms += 1000;
        }
    }

    ESP_LOGW(TAG, "config mode timeout: rebooting to configured state");
    led_manager_clear(LED_MANAGER_PRIO_ALERT);
    restart_tracker_restart(RESTART_TRACKER_PLANNED_REASON_CONFIG_RECOVERY,
                            RESTART_TRACKER_SOURCE_BUTTON, 0);
}

static void on_button_longpress(void)
{
    static const char *TAG = "main";

    if (s_cfgmode_task != NULL)
    {
        ESP_LOGI(TAG, "config mode already active");
        return;
    }

    ESP_LOGI(TAG, "button long-press: entering CONFIG MODE "
                  "(BLE off, AP forced up, %d min timeout)",
             GLUE_CONFIG_TIMEOUT_MS / 60000);
    ble_manager_stop();
    wifi_manager_config_ap();
    s_cfgmode_task = xTaskCreateStatic(
        config_mode_task, "config_mode",
        sizeof(s_cfgmode_stack) / sizeof(s_cfgmode_stack[0]), NULL, 5,
        s_cfgmode_stack, &s_cfgmode_tcb);
}

/* ---- Bluetooth pairing: the button and the LED (2026-12-05, the EU
 * cybersecurity list) ----------------------------------------------------------
 * A new phone pairs only while the pairing window is open (ble_manager,
 * README "The pairing window"). A short press of the button opens it, as
 * the page's button does: the hand on the device is the owner's. While an
 * opening with an end is on, however it began, the LED breathes blue in
 * the status slot (free until now): the sign that the press was taken. */

static void on_pairing_window(bool open)
{
    static const led_manager_state_t PAIRING =
        { .mode = LED_MANAGER_BREATHE, .r = 0, .g = 0, .b = 255 };

    if (open)
    {
        led_manager_set(LED_MANAGER_PRIO_STATUS, &PAIRING);
    }
    else
    {
        led_manager_clear(LED_MANAGER_PRIO_STATUS);
    }
}

static void on_button_press(void)
{
    static const char *TAG = "main";

    if (ble_manager_pairing_open(BLE_MANAGER_PAIRING_BY_BUTTON, NULL, NULL) != ESP_OK)
    {
        ESP_LOGI(TAG, "button press: Bluetooth is off, there is no pairing to "
                      "open");
    }
}

void main_glue_wire_pairing(void)
{
    ble_manager_set_pairing_cb(on_pairing_window);
}

/* ---- HTTPS (2026-12-05): the names in the unit's own certificate -------------
 * The certificate is made once, at the first start of the HTTPS server, so
 * these are the names of that moment: the unit's name (it never changes),
 * the same name as the home network resolves it, and the access point's
 * address as stored then. A browser warns about a certificate that nobody
 * vouches for whatever name it holds; the names serve a client that pins
 * the certificate and checks the name too. */
void main_glue_wire_https(void)
{
    static const char *TAG = "main";
    char name[40];
    char local[48];
    char ap[20] = "";
    const char *alt[3];
    size_t count = 0;

    snprintf(name, sizeof(name), "wican_%s", dev_status_manager_device_id());
    snprintf(local, sizeof(local), "%s.local", name);
    alt[count++] = local;
    alt[count++] = name;

    if (wifi_manager_get_ap_ip(ap, sizeof(ap)) == ESP_OK && ap[0] != '\0')
    {
        alt[count++] = ap;
    }

    if (http_server_manager_set_tls_names(name, alt, count) != ESP_OK)
    {
        ESP_LOGW(TAG, "https: the certificate's names were not taken");
    }
}

void main_glue_wire_button(void)
{
    button_manager_set_longpress_cb(on_button_longpress);
    button_manager_set_press_cb(on_button_press);
}

/* ---- firmware updates (2026-10-18, internal/TASK_fw_update.md) ----------------
 * Policy lives HERE: fw_update knows neither the dongle nor the radios, and
 * ota_manager knows no product. */

/* the project names a WiCAN PRO image may carry: the constant name of the
   new builds, the versioned names of the v6 alfas and the v4.5x factory
   firmware (the bench-proven downgrade stays open), and the legacy tree's */
static const char *const WICAN_IMAGE_PREFIXES[] =
{
    "wican-fw_obd_pro",
    "wican-pro",
};

/** The uplink a download would take, and whether it is the dongle's LTE:
 *  the station on a network of its own carries the default route (the
 *  wire does not take it over, prefer_usb_route false); on the dongle's
 *  own access point or the USB link alone the bytes are mobile data. */
static const char *fwu_uplink(bool *is_cellular)
{
    espnetlink_link_status_t nl;
    bool have_nl = espnetlink_link_status(&nl) == ESP_OK;

    *is_cellular = false;

    if (have_nl && nl.uplink == ESPNETLINK_UPLINK_ESPNETLINK_AP)
    {
        *is_cellular = true;
        return "espnetlink";
    }

    if (dev_status_manager_is_set(DEV_STATUS_BIT_STA_CONNECTED))
    {
        return "wifi";
    }

    if (have_nl && nl.uplink == ESPNETLINK_UPLINK_ESPNETLINK_USB)
    {
        *is_cellular = true;
        return "espnetlink_usb";
    }

    if (dev_status_manager_is_set(DEV_STATUS_BIT_ETH_CONNECTED))
    {
        return "eth";
    }

    return "none";
}

/** The HA push's `fw_update_available` / `fw_latest_version` (poster task,
 *  a PSRAM stack: the snapshot is a static, and fw_update_status() reads
 *  no flash by contract since the beta.1 field crash of 2026-10-21). */
static bool fwu_ha_provider(bool *available, char *latest, size_t cap)
{
    static fw_update_status_t st EXT_RAM_BSS_ATTR;

    if (fw_update_status(&st) != ESP_OK)
    {
        return false;
    }

    *available = st.enabled && st.available && st.installable;
    snprintf(latest, cap, "%s", (st.enabled && st.have_latest) ? st.latest_version
                                                              : "");
    return true;
}

/* ---- the dongle relay (2026-10-19): espnetlink_link's calls in the shape
 * fw_update asked for (fw_update_dongle_ops_t) */

static void endpoint_copy(const espnetlink_endpoint_t *in,
                          fw_update_dongle_endpoint_t *out)
{
    memset(out, 0, sizeof(*out));
    out->present = in->present;
    out->reachable = in->reachable;
    out->steady = in->steady;
    out->usb_attached = in->usb_attached;
    strlcpy(out->host, in->host, sizeof(out->host));
    strlcpy(out->via, in->via, sizeof(out->via));
    strlcpy(out->device_id, in->device_id, sizeof(out->device_id));
    strlcpy(out->fw_version, in->fw_version, sizeof(out->fw_version));
    out->api_level = in->api_level;
}

static esp_err_t fwd_endpoint(fw_update_dongle_endpoint_t *out)
{
    espnetlink_endpoint_t ep;
    esp_err_t err = espnetlink_link_endpoint(&ep);

    if (err != ESP_OK)
    {
        memset(out, 0, sizeof(*out));
        return err;
    }

    endpoint_copy(&ep, out);
    return ESP_OK;
}

static esp_err_t fwd_hold(bool hold)
{
    return espnetlink_link_hold(hold);
}

static void fwd_expect_reboot(void)
{
    espnetlink_link_expect_dongle_reboot();
}

static esp_err_t fwd_identify(int timeout_ms, fw_update_dongle_endpoint_t *out)
{
    espnetlink_endpoint_t ep;
    esp_err_t err = espnetlink_link_identify_now(timeout_ms, &ep);

    if (out != NULL)
    {
        if (err == ESP_OK)
        {
            endpoint_copy(&ep, out);
        }
        else
        {
            memset(out, 0, sizeof(*out));
        }
    }

    return err;
}

static const fw_update_dongle_ops_t FWD_OPS =
{
    .endpoint = fwd_endpoint,
    .hold = fwd_hold,
    .expect_reboot = fwd_expect_reboot,
    .identify = fwd_identify,
};

void main_glue_wire_fw_update(void)
{
    (void)fw_update_set_dongle_ops(&FWD_OPS);
    (void)ota_manager_set_product(
        "WiCAN PRO", WICAN_IMAGE_PREFIXES,
        sizeof(WICAN_IMAGE_PREFIXES) / sizeof(WICAN_IMAGE_PREFIXES[0]));
    (void)fw_update_set_uplink_provider(fwu_uplink);
    (void)ha_webhooks_set_fw_provider(fwu_ha_provider);
}

/* the web route's two resets: the plain one, and the full one that also
   drops the backup key and has the next start remove the SD card's logs
   and backup copies (main_factory.h) */
static esp_err_t factory_reset_fn(bool full)
{
    return full ? main_factory_reset_full() : main_factory_reset();
}

void main_glue_wire_factory_reset(void)
{
    (void)api_http_set_factory_reset(factory_reset_fn);
}

/* ---- no restart while the OBD chip's firmware or an ECU is written ---------------- */

static const char *restart_hold(void)
{
    if (obd_chip_kept_for_update())
    {
        return "the OBD chip's firmware is being updated";
    }

    /* a script past its flash_commit() is writing an ECU (2026-11-27) */
    return script_engine_busy_reason();
}

void main_glue_wire_restart_hold(void)
{
    restart_tracker_set_hold(restart_hold);
}

/* ---- the script engine's ECU flash lock reaches the rest of the device ------------ */

/* GET, HEAD and OPTIONS change nothing: the script engine is asked about
   the rest (it refuses them while a script is past its flash_commit()) */
static bool flash_lock_http_gate(int method, const char *uri)
{
    bool read_only = method == HTTP_GET || method == HTTP_HEAD ||
                     method == HTTP_OPTIONS;

    return script_engine_http_allowed(read_only, uri);
}

void main_glue_wire_flash_lock(void)
{
    can_manager_set_tx_gate(script_engine_tx_allowed);
    (void)http_server_manager_set_lock_gate(flash_lock_http_gate);
    sleep_manager_set_busy_check(script_engine_busy_reason);
}
