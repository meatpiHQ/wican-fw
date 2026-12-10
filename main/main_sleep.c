/**
 * @file main_sleep.c
 * @brief Composition-root glue: the ordered shutdown sequence
 *        sleep_manager runs right before powering down (the
 *        prepare-callback pattern, sleep_manager itself depends on
 *        none of these components). Order mirrors legacy
 *        sleep_mode.c: data producers first, tunnels/advertisements,
 *        then the radios, storage last.
 */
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

void main_sleep_wire(void)
{
    (void)sleep_manager_set_prepare_cb(on_prepare_sleep);
    (void)data_logger_set_reader_cb(on_log_read);
}
