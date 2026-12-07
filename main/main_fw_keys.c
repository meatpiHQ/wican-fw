/**
 * @file main_fw_keys.c
 * @brief The keys whose signature this firmware takes on an update (see the
 *        header). A key stands here as the SHA-256 digest of its public
 *        half, 64 hex characters: what `python tools\fw_sign.py digest`
 *        prints for a key file, and what ESP-IDF calls the key digest of
 *        Secure Boot v2. A digest is public; the key file never comes near
 *        a repository.
 */
#include "main_fw_keys.h"

#include <stdbool.h>
#include <string.h>

#include "esp_attr.h"
#include "esp_log.h"
#include "sdkconfig.h"

#include "fw_update.h"
#include "ota_manager.h"

static const char *TAG = "main";

#define FW_KEYS_MAX 4

/* THE RELEASE KEYS: the digest of each (one line, 64 hex characters in
 * quotes). The first is the release key made on 2026-12-08; it is the one
 * tools/release.json names. With a second line a spare key is trusted too,
 * so a lost or leaked release key can be dropped by the next release. The
 * terminating NULL stays. */
static const char *const RELEASE_KEY_DIGESTS[] =
{
    "51897d23261c8a434cc5d9ef7e9fd048066f26db3ced34eccff49a58da1fc0d6",
    NULL,
};

#ifndef CONFIG_WICAN_FW_BENCH_KEY_DIGEST
#define CONFIG_WICAN_FW_BENCH_KEY_DIGEST ""
#endif

/* A bench build's own key. The text in front of the digest is what
 * tools\fw_sign.py looks for in an image: a release must not carry it. */
static const char BENCH_KEY[] =
    "WICAN-BENCH-FW-KEY:" CONFIG_WICAN_FW_BENCH_KEY_DIGEST;
#define BENCH_KEY_DIGEST (BENCH_KEY + sizeof("WICAN-BENCH-FW-KEY:") - 1U)

static uint8_t s_keys[FW_KEYS_MAX][32] EXT_RAM_BSS_ATTR;
static size_t s_count EXT_RAM_BSS_ATTR;
static bool s_bench EXT_RAM_BSS_ATTR;
static bool s_loaded EXT_RAM_BSS_ATTR;

static int nibble(char c)
{
    if (c >= '0' && c <= '9')
    {
        return c - '0';
    }

    if (c >= 'a' && c <= 'f')
    {
        return c - 'a' + 10;
    }

    if (c >= 'A' && c <= 'F')
    {
        return c - 'A' + 10;
    }

    return -1;
}

/** 64 hex characters into the next free place. False: not a digest. */
static bool add(const char *hex)
{
    uint8_t d[32];

    if (hex == NULL || strlen(hex) != 64U || s_count >= FW_KEYS_MAX)
    {
        return false;
    }

    for (size_t i = 0; i < sizeof(d); i++)
    {
        int hi = nibble(hex[2U * i]);
        int lo = nibble(hex[2U * i + 1U]);

        if (hi < 0 || lo < 0)
        {
            return false;
        }

        d[i] = (uint8_t)((hi << 4) | lo);
    }

    memcpy(s_keys[s_count++], d, sizeof(d));
    return true;
}

const uint8_t (*main_fw_keys(size_t *count))[32]
{
    if (!s_loaded)
    {
        s_loaded = true;

        for (size_t i = 0; RELEASE_KEY_DIGESTS[i] != NULL; i++)
        {
            if (!add(RELEASE_KEY_DIGESTS[i]))
            {
                /* a typing mistake here must not end in a firmware that
                   silently trusts nobody, or everybody */
                ESP_LOGE(TAG, "release key %u is no SHA-256 digest (64 hex "
                         "characters): not trusted", (unsigned)i + 1U);
            }
        }

        if (BENCH_KEY_DIGEST[0] != '\0')
        {
            s_bench = add(BENCH_KEY_DIGEST);

            if (!s_bench)
            {
                ESP_LOGE(TAG, "CONFIG_WICAN_FW_BENCH_KEY_DIGEST is no SHA-256 "
                         "digest (64 hex characters): not trusted");
            }
        }
    }

    if (count != NULL)
    {
        *count = s_count;
    }

    return s_keys;
}

void main_fw_keys_wire(void)
{
    static ota_manager_signing_t s_signing EXT_RAM_BSS_ATTR;
    size_t count = 0;

    s_signing.trusted = main_fw_keys(&count);
    s_signing.trusted_count = count;
    s_signing.unsigned_ok = fw_update_developer_mode;
    (void)ota_manager_set_signing(&s_signing);

    if (s_bench)
    {
        ESP_LOGW(TAG, "this image trusts a BENCH signing key (%.16s...): a "
                 "bench build, never a release", BENCH_KEY_DIGEST);
    }
}
