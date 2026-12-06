/** @file main_setup.h
 *  @brief THE FACTORY DEFAULT MODE (Ali, 2026-12-03; item A1 of the EU
 *         cybersecurity list): a device that is not set up starts no radio
 *         and no service. "Not set up" is one fact: its access point still
 *         has the factory password, which is the same on every device and
 *         printed in the manual. The LED cycles red, green, blue. Holding
 *         the button 5 s opens the setup window: the access point with the
 *         factory password, WPA3 only, one station, and a page that asks
 *         for the access point's new password and the admin password and
 *         for nothing else. They are stored when the button is pressed once
 *         more, and the device restarts into normal use. A window nobody
 *         uses closes after 3 minutes (10 at most) with a restart back into
 *         this mode.
 *
 *         Only in a build with the first-use rules (CONFIG_WICAN_SETUP_REQUIRED,
 *         main/Kconfig.projbuild). The mode's rules live in the component
 *         first_setup; this file is its composition: what the device starts
 *         instead of everything, and how the window comes up. */
#pragma once

#include <stdbool.h>

/** True when the device is not set up. After settings_manager_start(): the
 *  answer is about the access point password the boot applied. */
bool main_setup_needed(void);

/** The factory default mode INSTEAD of the rest of the composition. Call
 *  after settings_manager_start() and log_manager_start(). NEVER returns:
 *  the mode ends with a restart. */
void main_setup_run(void) __attribute__((noreturn));
