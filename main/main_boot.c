/**
 * @file main_boot.c
 * @brief Boot scaffolding for the composition root: the init/start step
 *        helpers (degrade, never halt, §4.3), the boot RAM map every
 *        step feeds, and the boot HEALTH report (2026-07-19): error/
 *        warning counts, flash-op counters, registry occupancy, printed
 *        for the bench AND latched as fault codes when out of budget.
 */
#include "esp_intr_alloc.h"
#include <stdio.h>

#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "ble_manager.h"
#include "bridge_manager.h"
#include "can_manager.h"
#include "cmdline_manager.h"
#include "data_logger.h"
#include "dev_status_manager.h"
#include "event_manager.h"
#include "flash_jobs.h"
#include "http_server_manager.h"
#include "ip4_routes.h"
#include "j1939.h"
#include "log_manager.h"
#include "partition_migrate.h"
#include "restart_tracker.h"
#include "settings_manager.h"

#include "main_boot.h"

static const char *TAG = "main";

/* ---- boot RAM map (meatpi 2026-07-05: find the internal-RAM eaters) ---------
 * Every init/start step records its INTERNAL-heap delta; the table prints
 * after the boot line as `WICAN RAMMAP <step>=<bytes>` (positive =
 * consumed). One boot = the whole consumption map. Since 2026-07-19 each
 * step also records its DURATION; steps >= 50 ms print as
 * `WICAN BOOTTIME <step>=<ms>`: the boot-latency map (Ali: "it takes
 * long to boot?"). */
typedef struct
{
    const char *name;
    int32_t     delta;
    uint32_t    ms;
    uint32_t    min_free; /* the internal heap's minimum since boot, at the step's end */
} ram_step_t;

/* 96 overflowed without a word: a boot is 131 steps since 2026-10-03, so
   the last 32 start steps (obd_chip, ble, can, autopid ... http) were never
   on the map. PSRAM: written by the boot task only, read once. */
static ram_step_t s_ram_map[192] EXT_RAM_BSS_ATTR;
static size_t s_ram_map_n;
static size_t s_ram_map_lost;    /* steps that found the table full */

static uint32_t internal_free_now(void)
{
    return heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
}

static void ram_map_record(const char *name, uint32_t before,
                           int64_t t_start_us)
{
    if (s_ram_map_n < sizeof(s_ram_map) / sizeof(s_ram_map[0]))
    {
        s_ram_map[s_ram_map_n].name = name;
        s_ram_map[s_ram_map_n].delta =
            (int32_t)before - (int32_t)internal_free_now();
        s_ram_map[s_ram_map_n].ms =
            (uint32_t)((esp_timer_get_time() - t_start_us) / 1000);
        s_ram_map[s_ram_map_n].min_free = (uint32_t)heap_caps_get_minimum_free_size(
            MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
        s_ram_map_n++;
    }
    else
    {
        s_ram_map_lost++;
    }
}

void main_boot_ram_map_print(void)
{
    for (size_t i = 0; i < s_ram_map_n; i++)
    {
        if (s_ram_map[i].delta > 256 || s_ram_map[i].delta < -256)
        {
            printf("WICAN RAMMAP %s=%ld\n", s_ram_map[i].name,
                   (long)s_ram_map[i].delta);
        }
    }

    for (size_t i = 0; i < s_ram_map_n; i++)
    {
        if (s_ram_map[i].ms >= 50)
        {
            printf("WICAN BOOTTIME %s=%lu\n", s_ram_map[i].name,
                   (unsigned long)s_ram_map[i].ms);
        }
    }

    /* the boot's transient dips (2026-10-27): the delta map misses a step
       that borrows internal RAM and returns it, yet that moment sets the
       minimum the health audit reads as the floor (ESP-IDF 6.1 moved it
       10 KB with no change in the deltas). A step whose end finds the
       minimum more than 1 KB under the previous step's prints as
       `WICAN RAMMIN <step>=<minimum>`; the last line is the boot's floor. */
    uint32_t prev_min = 0;

    for (size_t i = 0; i < s_ram_map_n; i++)
    {
        if (i > 0 && s_ram_map[i].min_free + 1024 < prev_min)
        {
            printf("WICAN RAMMIN %s=%lu\n", s_ram_map[i].name,
                   (unsigned long)s_ram_map[i].min_free);
        }

        prev_min = s_ram_map[i].min_free;
    }

    if (s_ram_map_n > 0)
    {
        printf("WICAN RAMMIN end=%lu\n",
               (unsigned long)s_ram_map[s_ram_map_n - 1].min_free);
    }

    if (s_ram_map_lost > 0)
    {
        /* the map is a diagnostic: say so, do not latch a fault */
        ESP_LOGW(TAG, "boot RAM map full: %u steps not recorded",
                 (unsigned)s_ram_map_lost);
    }
}

/** Start one component; a failure degrades, never halts boot (§4.3). */
bool main_boot_start(const char *name, esp_err_t (*start_fn)(void))
{
    uint32_t before = internal_free_now();
    int64_t t0 = esp_timer_get_time();
    esp_err_t err = start_fn();

    if (err != ESP_OK)
    {
        ESP_LOGE(TAG, "%s_start failed: %s (continuing degraded)", name,
                 esp_err_to_name(err));
    }

    ram_map_record(name, before, t0);
    return err == ESP_OK;
}

/* ---- boot health report (meatpi 2026-07-19: detect the silent-failure
 * classes, every-boot flash rewrites, registry overflow, ESP_LOGE'd
 * degradations nobody read. Printed lines are bench-parsed; breaches
 * LATCH a fault code (the automotive-DTC model: manual clear only). */

/* Steady-state boot flash budget. A clean boot after the 2026-07-19
 * settings fix measures ~10 erases (littlefs metadata); the pre-fix bug
 * (37 files rewritten every boot) measured 37+. First boot after a
 * defaults change legitimately fills+persists: the budget stays above
 * that but far below the rewrite-everything pathology. */
#define BOOT_ERASE_BUDGET 64

/** Report a registry's occupancy; latch a fault when nearly full. */
static void cap_check(const char *name, size_t used, size_t cap)
{
    printf("WICAN CAPS %s=%u/%u\n", name, (unsigned)used, (unsigned)cap);

    if (cap - used < 2)
    {
        char detail[48];

        snprintf(detail, sizeof(detail), "%s at %u/%u", name,
                 (unsigned)used, (unsigned)cap);
        dev_status_manager_fault_raise("registry_headroom", detail);
    }
}

void main_boot_health_report(void)
{
    uint32_t errors = 0;
    uint32_t warnings = 0;

    log_manager_health(&errors, &warnings);
    printf("WICAN HEALTH errors=%lu warnings=%lu\n",
           (unsigned long)errors, (unsigned long)warnings);

    if (errors > 0)
    {
        char detail[48];

        snprintf(detail, sizeof(detail), "%lu error lines at boot",
                 (unsigned long)errors);
        dev_status_manager_fault_raise("boot_errors", detail);
    }

    dev_status_flash_t fl;

    if (dev_status_manager_flash(&fl) == ESP_OK)
    {
        printf("WICAN FLASH writes=%lu wbytes=%lu erases=%lu ebytes=%lu\n",
               (unsigned long)fl.write_count, (unsigned long)fl.write_bytes,
               (unsigned long)fl.erase_count, (unsigned long)fl.erase_bytes);

        if (fl.erase_count > BOOT_ERASE_BUDGET)
        {
            char detail[48];

            snprintf(detail, sizeof(detail), "%lu erases during boot",
                     (unsigned long)fl.erase_count);
            dev_status_manager_fault_raise("boot_flash_budget", detail);
        }
    }

    size_t used;
    size_t cap;
    int eu, ec, tu, tc;

    settings_manager_capacity(&used, &cap);
    cap_check("settings", used, cap);
    cmdline_manager_capacity(&used, &cap);
    cap_check("cmdline", used, cap);
    log_manager_sinks_capacity(&used, &cap);
    cap_check("log_sinks", used, cap);
    log_manager_levels_capacity(&used, &cap);
    cap_check("log_levels", used, cap);
    bridge_manager_capacity(&eu, &ec, &tu, &tc);
    cap_check("bridge_ep", (size_t)eu, (size_t)ec);
    cap_check("bridge_tr", (size_t)tu, (size_t)tc);

    size_t su, sc, au, ac;

    event_manager_capacity(&su, &sc, &au, &ac);
    cap_check("events_src", su, sc);
    cap_check("events_act", au, ac);

    ble_manager_channel_capacity(&used, &cap);
    cap_check("ble_ch", used, cap);
    can_manager_capacity(&used, &cap);
    cap_check("can_subs", used, cap);
    http_server_manager_capacity(&used, &cap);
    cap_check("http_routes", used, cap);
    j1939_capacity(&used, &cap);
    cap_check("j1939_msgs", used, cap);
    j1939_tp_capacity(&used, &cap);
    cap_check("j1939_tp", used, cap);
    ip4_routes_capacity(&used, &cap);
    cap_check("ip4_routes", used, cap);
    restart_tracker_hooks_capacity(&used, &cap);
    cap_check("rt_hooks", used, cap);
    /* the logger's name table (issue #1107): at boot it holds what a carried
       record still points at; `GET /api/logger` has its live numbers */
    data_logger_capacity(&used, &cap);
    cap_check("logger_names", used, cap);

    printf("WICAN FAULTS active=%d\n",
           dev_status_manager_faults(NULL, 0));
    esp_intr_dump(NULL); /* TEMP 2026-07-21: ISR core map for the affinity experiment */
}

/** Flash-churn tripwire for the 60 s watch loop: latches ONE fault per
 *  boot when flash erases grow in many consecutive windows, the
 *  "component rewrites flash on a timer" class, caught in the field. */
void main_boot_flash_watch(void)
{
    static uint32_t s_last_erases;
    static int      s_rising_windows;
    static bool     s_raised;
    dev_status_flash_t fl;

    if (dev_status_manager_flash(&fl) != ESP_OK)
    {
        return;
    }

    s_rising_windows = (fl.erase_count > s_last_erases)
                           ? s_rising_windows + 1 : 0;
    s_last_erases = fl.erase_count;

    if (s_rising_windows >= 10 && !s_raised)
    {
        s_raised = true; /* data_logger-class streaming is legit: the
                            fault flags the pattern; the human judges */
        char detail[48];

        snprintf(detail, sizeof(detail), "erases rising 10x60s (now %lu)",
                 (unsigned long)fl.erase_count);
        dev_status_manager_fault_raise("flash_churn", detail);
    }
}

/** The flash worker's refusals (2026-11-01): a marshalled flash job was
 *  refused because the internal heap could not give the worker its stack,
 *  so a settings save, a file write or an update chunk did not happen
 *  (the caller answered its error, the worker logged one W line per 10 s).
 *  Latched ONCE per boot with the count: the device is at its internal-RAM
 *  cliff, the structural fact the health surface exists for. */
void main_boot_flash_jobs_watch(void)
{
    static bool s_raised;
    flash_jobs_stats_t fj;

    if (s_raised)
    {
        return;
    }

    flash_jobs_stats(&fj);

    if (fj.refusals == 0)
    {
        return;
    }

    s_raised = true;

    char detail[56];

    snprintf(detail, sizeof(detail), "%lu flash job(s) refused: no internal RAM",
             (unsigned long)fj.refusals);
    dev_status_manager_fault_raise("flash_jobs_refused", detail);
}

/** Init/register one step. NEVER panics: a deterministic init failure
 *  under ESP_ERROR_CHECK would be a permanent boot loop, the one thing
 *  a field device must not do. A failed init leaves that component
 *  unconfigured (its _start() then refuses per §4.3 step 5) and the rest
 *  of the device keeps working: serial console, and usually the AP + OTA
 *  path for recovery. */
bool main_boot_init(const char *name, esp_err_t (*fn)(void))
{
    uint32_t before = internal_free_now();
    int64_t t0 = esp_timer_get_time();
    esp_err_t err = fn();

    if (err != ESP_OK)
    {
        ESP_LOGE(TAG, "%s failed: %s (continuing degraded)", name,
                 esp_err_to_name(err));
    }

    ram_map_record(name, before, t0);
    return err == ESP_OK;
}

/* ---- the partition table (2026-10-10) ---------------------------------------
 * An OTA writes an app slot only, so a unit updated from the factory
 * firmware (v4.5x) still carries the factory table: nvs, otadata, phy_init,
 * ota_0 and ota_1 as ours, then ONE 6 MB `storage` where this build has
 * `settings` + `storage`. Nothing could persist (41 x persist failed, the
 * boot_errors fault, a factory reset that fails: the field report). The
 * component rewrites the table with this build's when only data partitions
 * differ; the device restarts into the new layout and the data partitions'
 * owners format what they find (the 2026-10-06 superblock probes). One try
 * per restart chain: a boot that follows a migration restart and still sees
 * another layout logs the error and carries on degraded instead of looping. */
static bool s_followed_migration;

bool main_boot_layout_followed_migration(void)
{
    return s_followed_migration;
}

void main_boot_layout(void)
{
    restart_tracker_record_t rec = { 0 };
    bool after_migration =
        restart_tracker_get_latest_record(&rec) == ESP_OK &&
        rec.was_planned != 0 &&
        rec.planned_reason == RESTART_TRACKER_PLANNED_REASON_PARTITION_MIGRATE;

    s_followed_migration = after_migration;
    partition_migrate_result_t result = PARTITION_MIGRATE_OURS;
    uint32_t ms = 0;
    uint32_t before = internal_free_now();
    int64_t t0 = esp_timer_get_time();

    partition_migrate_run(!after_migration, &result, &ms);
    ram_map_record("partition_migrate_run", before, t0);

    if (result == PARTITION_MIGRATE_REWRITTEN)
    {
        /* the lines above must reach the console before the reset */
        vTaskDelay(pdMS_TO_TICKS(200));
        restart_tracker_restart(RESTART_TRACKER_PLANNED_REASON_PARTITION_MIGRATE,
                                RESTART_TRACKER_SOURCE_BOOT, 0);
    }

    if (result == PARTITION_MIGRATE_NEEDED && after_migration)
    {
        ESP_LOGE(TAG, "the partition table is still another layout after a "
                 "migration restart: not trying again (continuing degraded)");
    }
}
