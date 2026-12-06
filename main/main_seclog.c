/**
 * @file main_seclog.c
 * @brief The security log's wiring in the composition root (see the header):
 *        the web server's events, what was done with the recorded data, a
 *        firmware taken or refused, and what this start is.
 */
#include "main_seclog.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

#include "data_logger.h"
#include "external_storage.h"
#include "fw_update.h"
#include "http_server_manager.h"
#include "restart_tracker.h"
#include "security_log.h"

#include "main_factory.h"

/* ---- the web server ------------------------------------------------------------------- */

/** The server's event as the log files it; @p word replaces the server's
 *  detail where the event itself is the detail. */
typedef struct
{
    security_log_event_t event;
    const char          *word;
} seclog_map_t;

static void on_http_security(http_security_event_t event, const char *peer,
                             const char *detail)
{
    static const seclog_map_t MAP[] =
    {
        [HTTP_SECURITY_LOGIN]            = { SECURITY_LOG_LOGIN, NULL },
        [HTTP_SECURITY_LOGIN_FAILED]     = { SECURITY_LOG_LOGIN_FAILED, NULL },
        [HTTP_SECURITY_LOGOUT]           = { SECURITY_LOG_LOGOUT, NULL },
        [HTTP_SECURITY_TOKEN_REFUSED]    = { SECURITY_LOG_TOKEN_REFUSED, NULL },
        [HTTP_SECURITY_CROSS_SITE]       = { SECURITY_LOG_CROSS_SITE, NULL },
        [HTTP_SECURITY_PASSWORD_SET]     = { SECURITY_LOG_PASSWORD, "set" },
        [HTTP_SECURITY_PASSWORD_CHANGED] = { SECURITY_LOG_PASSWORD, "changed" },
        [HTTP_SECURITY_PASSWORD_REMOVED] = { SECURITY_LOG_PASSWORD, "removed" },
        [HTTP_SECURITY_TOKEN_CREATED]    = { SECURITY_LOG_TOKEN_CREATED, NULL },
        [HTTP_SECURITY_TOKEN_REVOKED]    = { SECURITY_LOG_TOKEN_REVOKED, NULL },
    };

    if ((size_t)event >= sizeof(MAP) / sizeof(MAP[0]) ||
        MAP[event].event == SECURITY_LOG_NONE)
    {
        return;
    }

    bool        has_peer = peer != NULL && peer[0] != '\0';
    const char *word = MAP[event].word != NULL ? MAP[event].word : detail;

    if (event == HTTP_SECURITY_PASSWORD_SET && !has_peer)
    {
        /* no request behind it: the device's own first setup stored it */
        word = "set by the setup";
    }

    security_log_event(MAP[event].event,
                       has_peer ? SECURITY_LOG_VIA_HTTP : SECURITY_LOG_VIA_DEVICE,
                       peer, word);
}

/* ---- the recorded data (2026-12-05) --------------------------------------------------- */

/** The data logger handed recorded data out, or removed its oldest file to
 *  make room: records of the data class, which a reader that comes every
 *  day fills without touching the logins and the changes. The file routes
 *  file a log file themselves (api_http); one that somebody removed is a
 *  change. */
static void on_logger_audit(data_logger_audit_t what, const char *peer)
{
    switch (what)
    {
        case DATA_LOGGER_AUDIT_EXPORT:
            security_log_event(SECURITY_LOG_DATA_READ, SECURITY_LOG_VIA_HTTP,
                               peer, "export");
            break;

        case DATA_LOGGER_AUDIT_TRACK:
            security_log_event(SECURITY_LOG_DATA_READ, SECURITY_LOG_VIA_HTTP,
                               peer, "track");
            break;

        case DATA_LOGGER_AUDIT_RETENTION:
            /* the logger's own rule (`max_files`): nobody asked */
            security_log_event(SECURITY_LOG_DATA_EXPIRED, SECURITY_LOG_VIA_DEVICE,
                               "", "oldest file, to make room");
            break;

        default:
            break;
    }
}

/** A format of the SD card was accepted: it erases what the card held. */
static void on_card_format(bool console, const char *peer, const char *found)
{
    security_log_event(SECURITY_LOG_CARD_FORMAT,
                       console ? SECURITY_LOG_VIA_CONSOLE : SECURITY_LOG_VIA_HTTP,
                       console ? "" : peer, found);
}

void main_seclog_wire(void)
{
    http_server_manager_set_security_sink(on_http_security);
    (void)data_logger_set_audit_cb(on_logger_audit);
    (void)external_storage_set_format_cb(on_card_format);
}

/* ---- a firmware taken or refused -------------------------------------------------------- */

void main_seclog_ota(ota_manager_state_t state)
{
    ota_manager_status_t st;
    char                 what[SECURITY_LOG_DETAIL_LEN];

    if ((state != OTA_MANAGER_READY && state != OTA_MANAGER_FAILED) ||
        ota_manager_status(&st) != ESP_OK)
    {
        return;
    }

    /* the updater's own download, or an upload somebody sent (the session
       kept the sender's address) */
    security_log_via_t via = st.piped ? SECURITY_LOG_VIA_DEVICE
                                      : SECURITY_LOG_VIA_HTTP;
    const char *who = st.piped ? "" : st.origin;
    bool judged = st.signing && (strcmp(st.signature, "none") == 0 ||
                                 strcmp(st.signature, "damaged") == 0 ||
                                 strcmp(st.signature, "unknown_key") == 0);

    if (state == OTA_MANAGER_READY)
    {
        /* the version, and that it came in without a trusted signature
           (developer mode let it) when that is so */
        snprintf(what, sizeof(what), "%.20s%s", st.version,
                 judged ? " unsigned" : "");
        security_log_event(SECURITY_LOG_FW_INSTALLED, via, who, what);
        return;
    }

    if (judged)
    {
        snprintf(what, sizeof(what), "signature %s", st.signature);
    }
    else
    {
        snprintf(what, sizeof(what), "%.*s", (int)sizeof(what) - 1, st.error);
    }

    security_log_event(SECURITY_LOG_FW_REFUSED, via, who, what);
}

/* ---- what this start is ------------------------------------------------------------------- */

/** Who asked for the restart that this start follows, as the log's way. */
static security_log_via_t via_of(uint16_t source)
{
    switch (source)
    {
        case RESTART_TRACKER_SOURCE_WEB_UI:
        case RESTART_TRACKER_SOURCE_CONFIG_SERVER:
            return SECURITY_LOG_VIA_HTTP;

        case RESTART_TRACKER_SOURCE_CMDLINE:
        case RESTART_TRACKER_SOURCE_CONSOLE:
            return SECURITY_LOG_VIA_CONSOLE;

        case RESTART_TRACKER_SOURCE_BUTTON:
            return SECURITY_LOG_VIA_BUTTON;

        default:
            return SECURITY_LOG_VIA_DEVICE;
    }
}

void main_seclog_note_start(void)
{
    restart_tracker_record_t r;
    bool reset = restart_tracker_get_latest_record(&r) == ESP_OK &&
                 r.was_planned &&
                 r.planned_reason == RESTART_TRACKER_PLANNED_REASON_FACTORY_RESET;

    /* a full reset says what became of the SD card's logs and backup
       copies at this start (main_factory_boot() ran just before) */
    const char *card = NULL;

    switch (main_factory_card())
    {
        case MAIN_FACTORY_CARD_ERASED: card = "full, card erased";      break;
        case MAIN_FACTORY_CARD_ABSENT: card = "full, no readable card"; break;
        case MAIN_FACTORY_CARD_FAILED: card = "full, card not erased";  break;
        default:                                                        break;
    }

    if (reset)
    {
        /* the reset erased the log with everything else in /data: this is
           the first record of the new one. The same firmware runs before
           and after it, so the restart record is there to read. */
        security_log_event(SECURITY_LOG_FACTORY_RESET, via_of(r.source), "",
                           (card != NULL) ? card
                           : (r.source == RESTART_TRACKER_SOURCE_SAFE_MODE)
                               ? "from safe mode" : "");
    }
    else if (card != NULL)
    {
        /* the card's part ran at a start that is not the reset's own (the
           power went before the first one was through): still a record */
        security_log_event(SECURITY_LOG_FACTORY_RESET, SECURITY_LOG_VIA_DEVICE,
                           "", card);
    }

    /* the previous firmware is back: from the updater's job record, not the
       restart record (two firmwares need not lay out the PSRAM alike, and
       the restart tracker's state does not survive that) */
    switch (fw_update_boot_rollback())
    {
        case FW_UPDATE_ROLLBACK_BY_APP:
            security_log_event(SECURITY_LOG_FW_ROLLBACK, SECURITY_LOG_VIA_DEVICE,
                               "", "after three crashes");
            break;

        case FW_UPDATE_ROLLBACK_BY_BOOTLOADER:
            security_log_event(SECURITY_LOG_FW_ROLLBACK, SECURITY_LOG_VIA_DEVICE,
                               "", "by the bootloader");
            break;

        default:
            break;
    }

    if (fw_update_developer_mode())
    {
        /* a start fact: the log counts the starts in one record */
        security_log_event(SECURITY_LOG_DEVELOPER_MODE, SECURITY_LOG_VIA_DEVICE,
                           "", "on at this start");
    }
}
