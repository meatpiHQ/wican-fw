/**
 * @file main_setup.c
 * @brief The factory default mode's composition (see the header). It runs
 *        INSTEAD of the start pass of app_main: every component is
 *        initialised and the settings are applied as in any boot, and then
 *        only these are started:
 *
 *          dev_status_manager   the internal-RAM guard
 *          led_manager          the mode's three colours
 *          battery_monitor      the sleep manager reads it
 *          fw_update's confirm  a new image must be confirmed here too: an
 *                               update can be what brought the device into
 *                               this mode (a unit in use that never changed
 *                               its access point password), and an image
 *                               nobody confirms is rolled back at the next
 *                               restart, which is how this mode ends
 *          obd_chip             the sleep entry puts the chip to sleep
 *          sleep_manager        a unit left in a car must not drain its
 *                               battery because it is not set up
 *          cmdline_manager      the serial console (`setup`, for a bench or
 *                               a factory fixture without a finger)
 *
 *        Nothing else: no WiFi, no Bluetooth, no CAN, no USB, no MQTT, no
 *        web server. The access point and the web server come up when the
 *        window opens (setup_open() below), and the web server then answers
 *        the page and the two setup routes only. Nothing started here is
 *        taken down by hand: the mode ends with a restart.
 */
#include "main_setup.h"

#include <stdio.h>

#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "battery_monitor.h"
#include "cmdline_manager.h"
#include "config_backup.h"
#include "dev_status_manager.h"
#include "first_setup.h"
#include "fw_update.h"
#include "http_server_manager.h"
#include "led_manager.h"
#include "obd_chip.h"
#include "restart_tracker.h"
#include "rtc_manager.h"
#include "sleep_manager.h"
#include "wifi_manager.h"

#include "main_boot.h"

static const char *TAG = "setup";

bool main_setup_needed(void)
{
    return wifi_manager_ap_password_is_factory();
}

/** The window opens: the access point alone, in the window's shape (the
 *  factory password, WPA3 only, one station), and the web server with every
 *  route but the page's and the setup's shut. The filter is set before the
 *  server exists: there is no moment in which it answers anything else. */
static esp_err_t setup_open(void)
{
    esp_err_t err = http_server_manager_serve_only(FIRST_SETUP_ROUTE_PREFIX);

    if (err == ESP_OK)
    {
        err = wifi_manager_setup_ap();
    }

    if (err == ESP_OK)
    {
        err = wifi_manager_start();
    }

    if (err == ESP_OK)
    {
        err = http_server_manager_start();
    }

    return err;
}

static void setup_awake(uint32_t seconds)
{
    /* INVALID_STATE = the sleep manager did not start: nothing to hold off */
    (void)sleep_manager_keep_awake(seconds, "the setup window", false);
}

static void setup_minute(void)
{
    /* a run that stayed up is healthy: this ends a crash streak, as the
       watch loop of a normal boot does */
    (void)restart_tracker_settle(false);
}

/** The sleep entry of this mode: what it started and a sleep must not find
 *  running. The loop first (it would light the LED again between two naps),
 *  then the radio (down already unless the window is open), then the LED. */
static void on_prepare_sleep(void)
{
    first_setup_sleeping();
    (void)wifi_manager_stop();
    (void)led_manager_stop();
}

void main_setup_run(void)
{
    ESP_LOGW(TAG, "this WiCAN is not set up: its access point has the factory "
             "password. The factory default mode starts instead of the "
             "firmware's services");

    /* a factory reset can be what brought the device here, and the copy of
       its settings on the SD card is the undo of that reset. The copies do
       not run in this mode: the boot that starts them is told to hold that
       copy (does nothing unless this boot follows a factory reset) */
    (void)config_backup_note_factory_reset();

    main_boot_start("dev_status_manager", dev_status_manager_start);

    bool led_ok = main_boot_start("led_manager", led_manager_start);
    bool batt_ok = main_boot_start("battery_monitor", battery_monitor_start);

    /* the clock chip is read: what the security log files in this mode (the
       window opened, the passwords set) carries its time. Until 2026-12-04
       the mode never read it and those records had none. The component's
       network task waits for a station link, which this mode never has */
    (void)main_boot_start("rtc_manager", rtc_manager_start);

    main_boot_init("fw_update_confirm_start", fw_update_confirm_start);

    bool obd_ok = main_boot_start("obd_chip", obd_chip_start);

    (void)sleep_manager_set_prepare_cb(on_prepare_sleep);

    bool sleep_ok = main_boot_start("sleep_manager", sleep_manager_start);

    static const first_setup_ops_t OPS =
    {
        .open = setup_open,
        .awake = setup_awake,
        .minute = setup_minute,
    };

    /* the mode's routes and its console command, BEFORE the console runs */
    esp_err_t err = first_setup_start(&OPS);
    bool cli_ok = main_boot_start("cmdline_manager", cmdline_manager_start);

    dev_status_manager_set(DEV_STATUS_BIT_AWAKE);

    /* the bench parses this line, as it parses WICAN BOOT of a normal start */
    printf("WICAN SETUP id=%s mode=%d led=%d batt=%d obd=%d sleep=%d cli=%d\n",
           dev_status_manager_device_id(), err == ESP_OK, led_ok, batt_ok,
           obd_ok, sleep_ok, cli_ok);

    if (err == ESP_OK)
    {
        first_setup_run(); /* never returns */
    }

    /* The mode has no route for the page (the route table is full): a build
       defect, which the stage `factory` catches before a release. The device
       stays dark on the air, which is the safe side, and says so: solid red.
       Safe mode (the button at power-on) still takes another firmware. */
    ESP_LOGE(TAG, "the factory default mode could not start (%s): this "
             "firmware cannot set the device up. Safe mode takes another one",
             esp_err_to_name(err));

    static const led_manager_state_t RED =
    {
        .mode = LED_MANAGER_SOLID, .r = 255, .g = 0, .b = 0,
    };

    (void)led_manager_set(LED_MANAGER_PRIO_ALERT, &RED);

    while (true)
    {
        vTaskDelay(pdMS_TO_TICKS(60000));
        setup_minute();
    }
}
