/** @file main_glue.h
 *  @brief Composition-root glue: the cross-component callbacks main
 *         installs so components stay ignorant of each other (§11).
 *         Each wire function defines AND installs its callback
 *         (main_sleep_wire precedent); app_main calls each one at the
 *         boot point where both sides exist. */
#pragma once

/** SD mount events flip filesystem's /sd backend. */
void main_glue_wire_sd(void);

/** OTA session state drives the CRITICAL LED indication. */
void main_glue_wire_ota_led(void);

/** BLE console lines run through cmdline_manager (async). */
void main_glue_wire_ble_cli(void);

/** Dongle GPS fixes (console or HTTP poll) become autopid parameters
 *  (gps_*); the HTTP cache backs /api/gps without a console. */
void main_glue_wire_gps(void);

/** The USB connector summary provider for GET /api/status (2026-10-13):
 *  after the USB components started. */
void main_glue_wire_usb_status(void);

/** The current vehicle summary provider for GET /api/status (2026-10-26):
 *  the web UI's notice bar and the dashboard say when the live tables
 *  belong to a car whose setup never finished. After autopid_init. */
void main_glue_wire_vehicle_status(void);

/** Autopid samples feed data_logger's params stream. */
void main_glue_wire_autopid_logger(void);

/** The unit's battery voltage feeds data_logger's params stream
 *  (`device.batt_voltage`, one sample every 10 s). */
void main_glue_wire_battery_logger(void);

/** Button long-press -> CONFIG MODE (BLE off, AP forced up, legacy
 *  yellow/blue LED alternation, 10 min timeout-reboot held open while
 *  an AP client is attached). */
void main_glue_wire_button(void);
/** The LED breathes blue while the Bluetooth pairing window is open. Call
 *  before ble_manager_start(). */
void main_glue_wire_pairing(void);
/** The names the unit's own certificate for HTTPS holds. Call after
 *  wifi_manager_start() (the access point's address) and before
 *  http_server_manager_start(). */
void main_glue_wire_https(void);

/** Firmware updates (2026-10-18): the product's image names for
 *  ota_manager's refusal, the uplink word (and whether it costs mobile
 *  data) for fw_update's cellular policy, and the HA push's update keys.
 *  After ota_manager_init / fw_update_init / ha_webhooks_init. */
void main_glue_wire_fw_update(void);

/** The factory reset the web route performs is the device's own wipe
 *  (main_factory.c: the settings partition, the data partition and NVS),
 *  not the settings partition alone (2026-10-26). With the route's
 *  "full": true it is main_factory_reset_full(): the backup key goes too,
 *  and the next start removes the SD card's logs and backup copies
 *  (2026-12-04). After api_http_init. */
void main_glue_wire_factory_reset(void);

/** No restart while the OBD chip's firmware is being written (Ali,
 *  2026-11-21, issue #1075): restart_tracker asks obd_chip through this
 *  hold. The restart route answers 409 meanwhile, every restart the
 *  firmware plans itself waits for the write to end. */
void main_glue_wire_restart_hold(void);

/** The script engine's ECU flash lock (2026-11-27) reaches the rest of the
 *  device through three gates, wired here since 2026-11-30 (the script
 *  engine's init called the three setters itself): only the script runner
 *  transmits on the CAN bus while the lock holds, changes over HTTP are
 *  refused while a script is past its flash_commit(), and no sleep entry
 *  starts under such a run (the restart hold above asks the same
 *  question). Right behind script_engine_init(), which has read the lock's
 *  record by then, and before any component starts: a start that follows a
 *  restart in the middle of a flash is locked from its first frame. */
void main_glue_wire_flash_lock(void);
