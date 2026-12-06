/**
 * @file main_gps.c
 * @brief The GPS glue of the composition root (main_glue.h): the dongle's
 *        and the car's fixes as the gps_* AutoPID values, and the sources
 *        GET /api/gps serves in the order of usb_acm_cli's gps_sources.
 *        Out of main_glue.c (2026-12-06) for the 700-line limit.
 */
#include <stdbool.h>
#include <string.h>

#include "autopid.h"
#include "car_gps.h"
#include "espnetlink_link.h"
#include "usb_acm_cli.h"

#include "main_glue.h"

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
