/**
 * @file main_sleep.c
 * @brief Composition-root glue: the ordered shutdown sequence
 *        sleep_manager runs right before powering down (the
 *        prepare-callback pattern, sleep_manager itself depends on
 *        none of these components). Order mirrors legacy
 *        sleep_mode.c: data producers first, tunnels/advertisements,
 *        then the radios, storage last. And the battery alerts' way
 *        out (2026-12-10): what is set up that takes one, and the
 *        hand-over to the broker and to Home Assistant.
 */
#include <stdio.h>
#include <time.h>

#include "esp_attr.h"

#include "autopid.h"
#include "ble_http.h"
#include "ble_j2534.h"
#include "ble_manager.h"
#include "can_manager.h"
#include "data_logger.h"
#include "espnetlink_link.h"
#include "ext_manager.h"
#include "led_manager.h"
#include "uds_manager.h"
#include "external_storage.h"
#include "ha_webhooks.h"
#include "imu_manager.h"
#include "j1939.h"
#include "mdns_manager.h"
#include "mqtt_manager.h"
#include "sleep_manager.h"
#include "usb_host_manager.h"
#include "usb_acm_cli.h"
#include "j2534_server.h"
#include "vpn_manager.h"
#include "wifi_manager.h"
#include "fw_update.h"

#include "main_sleep.h"

static void on_prepare_sleep(void)
{
    /* 2026-12-01: Home Assistant hears "going to sleep" from the device (the
       push's `sleep_state: sleeping`, the cause, the wake time) while
       everything is still up; INVALID_STATE = no webhook, nothing waited
       for. A Home Assistant on the LAN answers in tens of ms; one that
       answers late or not at all (the car is away from home) holds the way
       down for the wait at most, and the push ends by itself inside it: the
       radios never go down under a push (IDF's own E line otherwise) */
    (void)ha_webhooks_flush(HA_WEBHOOKS_FLUSH_MS);
    (void)fw_update_stop(); /* a download in flight is dropped first */
    (void)autopid_stop();
    (void)j1939_stop(); /* gives its bus subscription back first */
    (void)uds_manager_stop();
    (void)ext_manager_stop();
    (void)can_manager_stop();
    /* 2026-12-10 (Ali): nothing is logged while the unit sleeps. The intake
       closes here, what was queued before is written, and the rows a rule
       would write between two naps are not taken (issue #1128) */
    (void)data_logger_stop_for_sleep();
    /* says "offline" on the status topic and waits for the broker's word
       (2 s at most) before it disconnects: it needs the uplink, so it
       stays ahead of the tunnel and the radios (GitHub issue 1111) */
    (void)mqtt_manager_stop();
    (void)vpn_manager_stop();
    (void)mdns_manager_stop();
    (void)ble_j2534_stop();
    /* the live data ends and the gyro goes off; the motion detectors run on
       (a rule may hear a bump between two naps) */
    (void)imu_manager_live_stop();
    (void)j2534_server_stop();
    (void)usb_acm_cli_stop();
    /* 2026-10-01: the dongle link task polls the uplink; park it before
       the USB host and WiFi go (it printed "uplink: wifi -> none" after
       "components down" on the sleep bench) */
    (void)espnetlink_link_stop();
    (void)usb_host_manager_stop(); /* waits for its teardown (bounded) */
    (void)wifi_manager_stop();
    (void)ble_http_stop();
    (void)ble_manager_stop();
    (void)external_storage_stop();
    (void)led_manager_stop(); /* LED dark through the naps (legacy
                                 led_set_level(0,0,0) parity) */
}

/* Store and forward (2026-11-06): a drive's rows on the SD card are pulled
   by the Home Assistant integration once the car is home, through
   /api/logger/export, and the car at home is a car with the engine off:
   the sleep countdown runs meanwhile. Every read that carries rows keeps
   the device awake a minute more (sleep_manager caps it at ten minutes
   past the first read of a countdown), so the backfill finishes before the
   entry instead of waiting for the next drive. The dashboard's history
   reads count the same. Runs on the httpd task after the response. */
static void on_log_read(uint32_t rows)
{
    (void)rows;
    (void)sleep_manager_activity(60); /* INVALID_STATE = nothing counts */
}

/* ---- the battery alerts' way out (2026-12-10) ------------------------------
   sleep_manager finds a low battery or its own protection acting and knows
   nothing of brokers or Home Assistant: these two hooks do. Both run in the
   sleep task and return at once.

   The broker gets one message per alert on `<prefix>/events`. Home
   Assistant reads the alert from the status of its push (`battery_low`,
   `battery_protect`), so one push is asked for now (the interval, 60 s by
   default, would outlast a wake that is there only to send) and the alert
   counts as handed over once Home Assistant took a push that was built
   after that (a late warning, with the battery back, reads there as a new
   `battery_low_last_time`).

   "Handed over" to the broker means: given to the MQTT manager while the
   broker was connected (QoS 1); a connection that drops in that moment is
   not seen here. */

#define ALERT_CLOCK_SET_S 1700000000 /* a clock that was set reads past it */

/* which destination has an alert already: sleep_manager keeps this byte
   with the alert across the restarts of its wakes, so a try that reached
   one of the two does not hand the alert to that one again */
#define ALERT_DONE_MQTT 0x01u
#define ALERT_DONE_HA   0x02u

typedef struct
{
    uint32_t seq;        /* the alert these belong to (sleep_manager's)  */
    bool     ha_asked;   /* a push was asked for                         */
    uint32_t ha_ticket;  /* ... and this tells when it was taken         */
} alert_out_t;

static alert_out_t s_alert_out[2];              /* by kind; the sleep task */
static char s_alert_topic[96] EXT_RAM_BSS_ATTR;
static char s_alert_body[160] EXT_RAM_BSS_ATTR;

static bool alert_has_destination(void)
{
    return mqtt_manager_enabled() || ha_webhooks_active();
}

static bool alert_to_mqtt(const sleep_manager_alert_t *alert)
{
    if (!mqtt_manager_connected())
    {
        return false; /* the broker is not there yet: asked again in 1 s */
    }

    bool protect = (alert->kind == SLEEP_MANAGER_ALERT_PROTECT);
    /* the shape of the default rules' messages on this topic: `event`,
       `voltage`, `ts` (when it happened; of a moment without a clock, the
       first time the unit had one; "" while it has none), and `recovered`
       when the message comes late and the battery is back */
    time_t when = (time_t)alert->time;
    char ts[24] = "";

    if (when > ALERT_CLOCK_SET_S)
    {
        struct tm tm;

        gmtime_r(&when, &tm);
        strftime(ts, sizeof(ts), "%Y-%m-%dT%H:%M:%SZ", &tm);
    }

    snprintf(s_alert_topic, sizeof(s_alert_topic), "%s/events",
             mqtt_manager_topic_prefix());

    int n = snprintf(s_alert_body, sizeof(s_alert_body),
                     "{\"event\":\"%s\",\"voltage\":%.2f,\"level\":%.2f,"
                     "\"ts\":\"%s\"%s}",
                     protect ? "battery_protect" : "battery_low",
                     (double)alert->volts, (double)alert->level, ts,
                     alert->recovered ? ",\"recovered\":true" : "");

    if (n <= 0 || n >= (int)sizeof(s_alert_body))
    {
        return true; /* cannot happen with these sizes; never asked again */
    }

    return mqtt_manager_publish_async(s_alert_topic, s_alert_body, (size_t)n,
                                      1, false) == ESP_OK;
}

static bool alert_send(const sleep_manager_alert_t *alert, uint8_t *progress)
{
    alert_out_t *o = &s_alert_out[
        (alert->kind == SLEEP_MANAGER_ALERT_PROTECT) ? 1 : 0];
    bool done = true;

    if (o->seq != alert->seq)
    {
        *o = (alert_out_t){ .seq = alert->seq }; /* another alert */
    }

    if (mqtt_manager_enabled() && (*progress & ALERT_DONE_MQTT) == 0)
    {
        if (alert_to_mqtt(alert))
        {
            *progress |= ALERT_DONE_MQTT;
        }
        else
        {
            done = false;
        }
    }

    if (ha_webhooks_active() && (*progress & ALERT_DONE_HA) == 0)
    {
        if (!o->ha_asked)
        {
            o->ha_asked = true;
            o->ha_ticket = ha_webhooks_push_soon();
        }

        if (ha_webhooks_pushed(o->ha_ticket))
        {
            *progress |= ALERT_DONE_HA;
        }
        else
        {
            done = false;
        }
    }

    return done;
}

void main_sleep_wire(void)
{
    static const sleep_manager_wake_hooks_t ALERT_HOOKS =
    {
        .has_destination = alert_has_destination,
        .send = alert_send,
    };

    (void)sleep_manager_set_wake_hooks(&ALERT_HOOKS);
    (void)sleep_manager_set_prepare_cb(on_prepare_sleep);
    (void)data_logger_set_reader_cb(on_log_read);
}
