/** @file main_factory.h
 *  @brief The device's FACTORY RESET (2026-10-26, Ali: "factory reset is
 *         factory reset: it should bring the device back to its factory
 *         state; nothing on the SD card, everything else should go").
 *
 *  Everything on the internal flash that is not the firmware goes: the
 *  settings partition, the data partition (/data: the vehicles and their
 *  tables, the trouble-code databases and DBC files, the scripts, the
 *  dashboard, the certificate sets, the backup copy on the flash, the web
 *  UI cache) and NVS (the WiFi calibration cache, the latched faults, the
 *  firmware update job, the restart tracker's records). Two things go back
 *  into the fresh NVS on purpose: the stored crash report (no setting: a
 *  user who resets first and asks for help second still has it, safe
 *  mode's rule since 2026-10-05) and the backup key (the copy on the SD
 *  card and every backup file the device made stay openable; without it
 *  the undo of a reset from the card would need a key file nobody was
 *  asked to download). The SD card is never touched. The firmware slots,
 *  the OTA record and the PHY calibration partition are not data.
 *
 *  The FULL reset (2026-12-04, item F2 of the EU cybersecurity list: the
 *  owner's way to delete the personal data before the device changes
 *  hands) goes further in two places. The backup key is NOT written back:
 *  every encrypted backup this device made, wherever a copy of it lies, can
 *  no longer be opened by it or by anything else that has no key file. And
 *  what the device wrote to the SD card goes too: the data logger's folder
 *  (/sd/logs: the logged values and positions, the GPX tracks, the recorded
 *  CAN frames, the store and forward journal), the device log's folder
 *  (/sd/devlog) and the backup copies (/sd/backups, of every device that
 *  used this card). Nothing else on the card: not a file the owner or a
 *  script put there, not the page's cache. The files are deleted, not
 *  overwritten.
 *
 *  The card's part runs at the START behind the reset, not in the reset:
 *  while the firmware runs, the logger, the device log and the copies hold
 *  files open there, and a FAT file that is deleted under an open handle
 *  is written to afterwards. The reset leaves a note in the fresh NVS;
 *  main_factory_boot() finds it before any component that writes to the
 *  card is started, in every mode (the factory default mode too, which
 *  starts nothing else), mounts the card, removes the three folders, and
 *  takes the note away when it is done: a power cut on the way repeats it
 *  at the next start. Safe mode has no full reset (it mounts no card).
 *
 *  The caller restarts afterwards (restart_tracker, reason FACTORY_RESET):
 *  the next boot finds both LittleFS partitions blank, formats them
 *  quietly (the first-boot paths) and runs the defaults. Until 2026-10-26
 *  the console's `factoryreset` and the web route deleted the settings
 *  files only, and safe mode erased the settings partition and NVS.
 *
 *  The work runs on its own task with an internal-RAM stack (the flash
 *  cache is off while a block erases), whatever the caller's stack; the
 *  caller waits, a few seconds (the 5.9 MB data partition). Every step
 *  runs even after an earlier one failed (a wipe that stops at the first
 *  error leaves a half-reset device); the first error is returned. */
#pragma once

#include "esp_err.h"

/** The composition is up (main_cli's `factoryreset`, the web route
 *  through api_http_set_factory_reset): the settings partition through
 *  its owner, the data partition through filesystem_wipe(), NVS. */
esp_err_t main_factory_reset(void);

/** The same with the backup key dropped and the note that makes the next
 *  start erase the SD card's logs and backup copies (above). */
esp_err_t main_factory_reset_full(void);

/** What became of the SD card at the start behind a full reset. */
typedef enum
{
    MAIN_FACTORY_CARD_NONE = 0, /**< this start follows no full reset        */
    MAIN_FACTORY_CARD_ERASED,   /**< the three folders are gone (or were not
                                     there)                                  */
    MAIN_FACTORY_CARD_ABSENT,   /**< no card in the slot at this start, or
                                     one with no filesystem the device
                                     mounts (it never wrote there)           */
    MAIN_FACTORY_CARD_FAILED,   /**< a card that did not mount, or a file
                                     that could not be removed               */
} main_factory_card_t;

/** The start's half of a full reset: once per boot, from the main task,
 *  after external_storage_init(), filesystem_init() and the card's mount
 *  callback are in place and BEFORE anything that writes to the card is
 *  started. Without the note it reads one NVS key and returns NONE. With
 *  it: the card is started, waited for (5 s at most), the folders removed,
 *  the card stopped again (the start pass starts it as always), the note
 *  taken away. */
main_factory_card_t main_factory_boot(void);

/** What main_factory_boot() found at this start (NONE before it ran). */
main_factory_card_t main_factory_card(void);

/** Safe mode (main_safemode.c): no component started, so the settings
 *  partition is erased raw (a settings layer too corrupt to load must not
 *  stand in the way), the data partition through filesystem_wipe() (which
 *  needs no init), NVS; the key is read from NVS first so it can go back.
 *  Never the full one. */
esp_err_t main_factory_reset_bare(void);
