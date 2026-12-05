/** @file main_seclog.h
 *  @brief WHO REPORTS TO THE SECURITY LOG THROUGH THE COMPOSITION ROOT
 *         (2026-12-04, the logging item F1 of the EU cybersecurity list).
 *
 *  Most components that have something to report call
 *  security_log_event() themselves. These cannot or should not:
 *    - data_logger and external_storage (2026-12-05), which stay free of
 *      the log and of each other: the logger tells a listener who read the
 *      export or a track and when its retention removed a file, the card's
 *      component tells one that a format was accepted, and both listeners
 *      are here;
 *    - http_server_manager, on which the log's own route depends: it hands
 *      its events (logins, wrong passwords, refused tokens, the admin
 *      password, the app tokens) to a listener, and the listener is here;
 *    - ota_manager, whose one event listener is the composition root's
 *      already (the LED): a firmware taken or refused is filed from there;
 *    - facts about this start that only the composition root sees
 *      together: the start follows a factory reset (the reset erased the
 *      log, so this is the new log's first record), the firmware went back
 *      to the previous one, developer mode is on.
 */
#pragma once

#include "ota_manager.h"

/** The web server's security events go to the log, and so do the data
 *  logger's and the SD card's. After http_server_manager_init() and
 *  security_log_init(). */
void main_seclog_wire(void);

/** What this start is, for the log: once, after security_log_start() and
 *  after the settings were applied (developer mode is a setting). */
void main_seclog_note_start(void);

/** An update session changed its state (main_glue.c's listener passes it
 *  on): an image taken or refused is filed. */
void main_seclog_ota(ota_manager_state_t state);
