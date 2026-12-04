/** @file main_fw_keys.h
 *  @brief WHOSE FIRMWARE THIS DEVICE TAKES (Ali, 2026-12-02: "Developer
 *         mode switch"; item D1 of the EU cybersecurity list). A release is
 *         signed with MeatPi's key, in ESP-IDF's Secure Boot v2 format
 *         (`python tools\fw_sign.py sign`). The firmware knows the key by
 *         its digest and takes an update only when it carries a signature
 *         of a key in the table here, unless the owner switched developer
 *         mode on (the setting `developer_mode` of fw_update): then an
 *         UPLOADED image is taken as before, and an update from the
 *         manifest still needs the signature. The check itself is
 *         ota_manager's (ota_sig.h).
 *
 *         The table is EMPTY until the release key exists: a build that
 *         names no key checks no signature, as every build before
 *         2026-12-04. A bench build adds the bench PC's own key
 *         (CONFIG_WICAN_FW_BENCH_KEY_DIGEST, .\build.ps1 -BenchKey). */
#pragma once

#include <stddef.h>
#include <stdint.h>

/** The table of trusted key digests (32 bytes each) and their number, 0
 *  when this build names no key. Parsed at the first call; the pointer
 *  stays valid. Usable before any component is initialised (safe mode). */
const uint8_t (*main_fw_keys(size_t *count))[32];

/** Hand the table and developer mode to ota_manager. After
 *  ota_manager_init(), before any update session. */
void main_fw_keys_wire(void);
