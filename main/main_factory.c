/**
 * @file main_factory.c
 * @brief The device's factory reset: the settings partition, the data
 *        partition and NVS (the crash report and the backup key written
 *        back), never the SD card. The full reset (2026-12-04) leaves the
 *        key out and has the next start remove what the device wrote to
 *        the card. See main_factory.h for the contract and the history.
 */
#include "main_factory.h"

#include <stdbool.h>

#include "esp_attr.h"
#include "esp_log.h"
#include "esp_partition.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"

#include "config_backup.h"
#include "external_storage.h"
#include "filesystem.h"
#include "restart_tracker.h"
#include "settings_manager.h"

static const char *TAG = "main";

#define FR_TASK_STACK 8192 /* nvs_flash_init's page scan is the deep one */

/* the full reset's note for the next start (the fresh NVS): the SD card's
   logs and backup copies are still to go */
#define FR_NVS_NS   "main_factory"
#define FR_NVS_CARD "card"

/* the start behind a full reset: how long the card may take to mount, and
   how long an empty slot is watched before it counts as empty (the detect
   task's debounce) */
#define FR_CARD_WAIT_MS   5000
#define FR_CARD_ABSENT_MS 2000

typedef struct
{
    bool              bare;
    bool              full;
    esp_err_t         err;
    SemaphoreHandle_t done;
} fr_job_t;

static bool s_busy; /* one reset at a time (the web route and the console) */
/* what this start did with the card */
static main_factory_card_t s_card EXT_RAM_BSS_ATTR;

/* what the device writes to the card (data_logger, log_sinks,
   config_backup): the folders a full reset removes */
static const char *const CARD_DIRS[] =
{
    "/sd/logs",
    "/sd/devlog",
    "/sd/backups",
};

/* the first failure wins; every step still runs */
static void note(esp_err_t *first, esp_err_t err, const char *what)
{
    if (err == ESP_OK)
    {
        return;
    }

    ESP_LOGE(TAG, "factory reset: %s failed: %s", what, esp_err_to_name(err));

    if (*first == ESP_OK)
    {
        *first = err;
    }
}

/* safe mode's settings partition: raw, the owner never came up */
static esp_err_t erase_raw(const char *label)
{
    const esp_partition_t *part = esp_partition_find_first(
        ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, label);

    if (part == NULL)
    {
        return ESP_ERR_NOT_FOUND;
    }

    return esp_partition_erase_range(part, 0, part->size);
}

/* the note a full reset leaves in the fresh NVS */
static esp_err_t card_note_set(void)
{
    nvs_handle_t h;
    esp_err_t    err = nvs_open(FR_NVS_NS, NVS_READWRITE, &h);

    if (err != ESP_OK)
    {
        return err;
    }

    err = nvs_set_u8(h, FR_NVS_CARD, 1);

    if (err == ESP_OK)
    {
        err = nvs_commit(h);
    }

    nvs_close(h);
    return err;
}

static bool card_note_get(void)
{
    nvs_handle_t h;
    uint8_t      v = 0;

    /* read only: a device that never had a full reset has no namespace,
       and this start does not make one */
    if (nvs_open(FR_NVS_NS, NVS_READONLY, &h) != ESP_OK)
    {
        return false;
    }

    bool set = (nvs_get_u8(h, FR_NVS_CARD, &v) == ESP_OK && v != 0);

    nvs_close(h);
    return set;
}

static void card_note_clear(void)
{
    nvs_handle_t h;

    if (nvs_open(FR_NVS_NS, NVS_READWRITE, &h) != ESP_OK)
    {
        return;
    }

    (void)nvs_erase_key(h, FR_NVS_CARD);
    (void)nvs_commit(h);
    nvs_close(h);
}

static esp_err_t wipe(bool bare, bool full)
{
    esp_err_t first = ESP_OK;

    /* 1. the settings partition */
    note(&first, bare ? erase_raw("settings") : settings_manager_factory_reset(),
         "settings");

    /* 2. the data partition, unmounted first (filesystem_wipe) */
    note(&first, filesystem_wipe(), "data partition");

    /* 3. NVS: the key into RAM when this boot never read it (safe mode),
          the partition erased and made again, the crash report and the
          key written back. nvs_flash_erase() closes every open handle
          first; the WiFi driver's next write fails until the restart.
          The full reset leaves the key out: it is gone with the erase. */
    bool key = !full && (config_backup_key_load() == ESP_OK);

    note(&first, nvs_flash_erase(), "nvs erase");

    esp_err_t err = nvs_flash_init();

    note(&first, err, "nvs init");

    if (err == ESP_OK)
    {
        (void)restart_tracker_restore_report(); /* NOT_FOUND: none stored */

        if (key)
        {
            note(&first, config_backup_key_rewrite(), "backup key");
        }

        if (full)
        {
            /* the card's folders go at the next start (main_factory.h) */
            note(&first, card_note_set(), "the note for the SD card");
        }
    }

    return first;
}

static void job_task(void *arg)
{
    fr_job_t *job = arg;

    job->err = wipe(job->bare, job->full);
    xSemaphoreGive(job->done);
    vTaskDelete(NULL);
}

static esp_err_t run(bool bare, bool full)
{
    static StaticSemaphore_t done_buf; /* internal: FreeRTOS object */

    if (s_busy)
    {
        return ESP_ERR_INVALID_STATE;
    }

    s_busy = true;

    fr_job_t job = { .bare = bare, .full = full, .err = ESP_FAIL };

    job.done = xSemaphoreCreateBinaryStatic(&done_buf);

    if (full)
    {
        ESP_LOGW(TAG, "factory reset, full: wiping the settings, the data "
                 "partition and NVS with the backup key; the SD card's "
                 "logs and backup copies go at the restart");
    }
    else
    {
        ESP_LOGW(TAG, "factory reset: wiping the settings, the data "
                 "partition and NVS (the SD card is kept)");
    }

    /* its own task, an internal-RAM stack (the default heap): the flash
       erases run with the cache off */
    if (xTaskCreate(job_task, "factory_rst", FR_TASK_STACK, &job, 5, NULL) !=
        pdPASS)
    {
        ESP_LOGE(TAG, "factory reset: task alloc failed");
        s_busy = false;
        return ESP_ERR_NO_MEM;
    }

    xSemaphoreTake(job.done, portMAX_DELAY);

    if (job.err == ESP_OK)
    {
        ESP_LOGW(TAG, "factory reset: done, the restart runs the defaults");
    }

    s_busy = false;
    return job.err;
}

esp_err_t main_factory_reset(void)
{
    return run(false, false);
}

esp_err_t main_factory_reset_full(void)
{
    return run(false, true);
}

esp_err_t main_factory_reset_bare(void)
{
    return run(true, false);
}

/* ---- the start behind a full reset: the SD card's folders ------------------------ */

/* the card as the detect task finds it: mounted, or nothing to mount */
static main_factory_card_t card_wait(void)
{
    for (int ms = 0; ms < FR_CARD_WAIT_MS; ms += 100)
    {
        external_storage_status_t st;

        vTaskDelay(pdMS_TO_TICKS(100));

        if (external_storage_is_mounted())
        {
            return MAIN_FACTORY_CARD_ERASED; /* to be earned below */
        }

        if (ms < FR_CARD_ABSENT_MS ||
            external_storage_status(&st) != ESP_OK)
        {
            continue; /* the slot is still being looked at */
        }

        /* an empty slot, or a card that holds no filesystem the device
           mounts (exFAT, blank): it never wrote a file there */
        if (st.state == EXTERNAL_STORAGE_ABSENT ||
            st.state == EXTERNAL_STORAGE_UNREADABLE)
        {
            return MAIN_FACTORY_CARD_ABSENT;
        }

        if (st.state == EXTERNAL_STORAGE_FAILED)
        {
            return MAIN_FACTORY_CARD_FAILED;
        }
    }

    return MAIN_FACTORY_CARD_FAILED; /* a card that never mounted */
}

main_factory_card_t main_factory_boot(void)
{
    if (!card_note_get())
    {
        return MAIN_FACTORY_CARD_NONE;
    }

    ESP_LOGW(TAG, "factory reset, full: this start removes the SD card's "
             "logs and backup copies before anything else is started");

    esp_err_t err = external_storage_start();

    s_card = (err == ESP_OK) ? card_wait() : MAIN_FACTORY_CARD_FAILED;

    if (s_card == MAIN_FACTORY_CARD_ERASED)
    {
        uint32_t files = 0;

        for (size_t i = 0; i < sizeof(CARD_DIRS) / sizeof(CARD_DIRS[0]); i++)
        {
            uint32_t n = 0;

            err = filesystem_delete_tree(CARD_DIRS[i], &n);
            files += n;

            if (err != ESP_OK && err != ESP_ERR_NOT_FOUND)
            {
                ESP_LOGE(TAG, "factory reset, full: %s could not be removed "
                         "whole (%s)", CARD_DIRS[i], esp_err_to_name(err));
                s_card = MAIN_FACTORY_CARD_FAILED;
            }
        }

        if (s_card == MAIN_FACTORY_CARD_ERASED)
        {
            ESP_LOGW(TAG, "factory reset, full: the SD card's logs and "
                     "backup copies are removed (%lu file(s))",
                     (unsigned long)files);
        }
    }
    else if (s_card == MAIN_FACTORY_CARD_ABSENT)
    {
        ESP_LOGW(TAG, "factory reset, full: no SD card that WiCAN reads is "
                 "in the slot, nothing to remove (a card put in later is "
                 "not touched)");
    }
    else
    {
        ESP_LOGE(TAG, "factory reset, full: the SD card did not mount, its "
                 "logs and backup copies are NOT removed");
    }

    /* as it was: the start pass starts the card as always, and the factory
       default mode starts nothing. The detect task's memory is static: the
       idle task has to see the task off before it is used again. */
    (void)external_storage_stop();
    vTaskDelay(pdMS_TO_TICKS(100));

    /* last: a power cut before this line repeats the removal at the next
       start. A card that failed is not tried again at every start; the
       log and the security log's record say that it was not erased. */
    card_note_clear();
    return s_card;
}

main_factory_card_t main_factory_card(void)
{
    return s_card;
}
