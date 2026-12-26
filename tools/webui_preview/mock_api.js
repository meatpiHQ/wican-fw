/* WiCAN web-UI preview: in-page mock of the device /api + /ws surface.
 * Injected before the app script by make_preview.py; window.fetch and
 * window.WebSocket are replaced. Data shapes mirror the real firmware
 * (settings/schemas auto-extracted from the C field tables into
 * __MOCK_SETTINGS__; the rest hand-written from live captures). */
(function () {
  "use strict";
  const S = window.__MOCK_SETTINGS__ || {};

  /* ---- realistic value overrides on top of the extracted defaults ---- */
  const ov = (c, v) => { if (S[c]) Object.assign(S[c].values, v); };
  ov("wifi_manager", { mode: "apsta", sta_ssid: "HomeWiFi", sta_password: "********", ap_ssid: "WiCAN_E349" });
  /* a probe's own station values, e.g. { sta_vpn_pause: true } (2026-10-11) */
  if ((window.__mockPreset || {}).wifi) ov("wifi_manager", window.__mockPreset.wifi);
  ov("ble_manager", { enabled: false });
  /* a probe's own Bluetooth values, e.g. { enabled: true, ble_ram_profile: "lean" } (2026-10-31) */
  /* a preset that switches Bluetooth on stands for a device that runs it, which holds a passkey of its owner's
     (2026-12-04: the device refuses the factory one); a probe of a device from before that rule names 123456 */
  if ((window.__mockPreset || {}).ble) ov("ble_manager", { ...(window.__mockPreset.ble.enabled ? { passkey: 421337 } : {}), ...window.__mockPreset.ble });
  ov("mqtt_manager", { enabled: true, broker: "mqtt://10.42.0.1:1883", topic_prefix: "wican" });
  /* a probe's own MQTT values, e.g. { enabled: false } (2026-11-03, the Status row) */
  if ((window.__mockPreset || {}).mqtt) ov("mqtt_manager", window.__mockPreset.mqtt);
  ov("ha_webhooks", { enabled: true, url: "http://homeassistant.local:8123/api/webhook/8f4a21be", interval_s: 15 });
  ov("data_destinations", { enabled: true, destinations: [
    { name: "dest1", type: "mqtt", enabled: true, url: "~/autopid", period_s: 5, auth: "none", auth_token: "", auth_name: "", basic_username: "", basic_password: "", api_key: "", query: "", cert_set: "", car_model: "", retain: true, full_first: true, networks: "" },
    { name: "cloud", type: "https", enabled: true, url: "https://telemetry.example.com/wican", period_s: 30, auth: "bearer", auth_token: "", auth_name: "", basic_username: "", basic_password: "", api_key: "", query: "src=wican", cert_set: "homeca", car_model: "", retain: true, full_first: true, networks: "HomeWiFi,Garage" },
    { name: "abrp", type: "abrp", enabled: true, url: "", period_s: 10, auth: "api_key_query", auth_token: "", auth_name: "", basic_username: "", basic_password: "", api_key: "", query: "", cert_set: "", car_model: "hyundai:ioniq5:22:77", retain: true, full_first: true, networks: "Garage" },
  ] });
  /* "when to send" (2026-12-14): a probe's own rules for the first row, e.g. { only_car_online: true }; a row
     without the keys is a table stored before that day (both rules off) */
  if ((window.__mockPreset || {}).webhookKeepOpen === false) S.ha_webhooks.values.keep_open = false;
  if ((window.__mockPreset || {}).destTable) S.data_destinations.values.destinations = window.__mockPreset.destTable;
  if ((window.__mockPreset || {}).destRules) Object.assign(S.data_destinations.values.destinations[0], window.__mockPreset.destRules);
  ov("autopid", { enabled: true, vehicle: "Corolla 2021" });
  /* a probe's own Automate values, e.g. { custom_init: "STP53;ATSH726" } (2026-11-11) */
  if ((window.__mockPreset || {}).autopid) ov("autopid", window.__mockPreset.autopid);
  /* the word of a chain that the OBD chip stores at every send (a protocol preset, a link word): the firmware's rule */
  const storesWord = (chain) => String(chain || "").split(";").map((e) => e.replace(/[ \t]/g, "").toUpperCase())
    .find((s) => s.startsWith("ATLNK") || (s !== "STPC" && /^(STP|VTP)[0-9A-F]{1,3}$/.test(s))) || "";
  /* the type inits the device holds (stats.held): read at its boot, like the firmware, so a
     save shows here after a restart alone (a probe may write state.held itself) */
  const HELD_AT_BOOT = {};
  for (const k of ["std_init", "custom_init", "specific_init"]) {
    const w = storesWord(S.autopid && S.autopid.values[k]);
    if (w) HELD_AT_BOOT[k] = w;
  }
  if ((window.__mockPreset || {}).j1939Active === true) ov("j1939", { enabled: true, mode: "active" });
  else if ((window.__mockPreset || {}).j1939Listening === true) ov("j1939", { enabled: true });
  ov("data_logger", { enabled: false });
  /* store and forward (2026-11-06): the data_logger document a scene wants
     (e.g. {enabled:true, format:"jsonl", autopid_log:"all"}) */
  if ((window.__mockPreset || {}).logger) ov("data_logger", window.__mockPreset.logger);
  ov("vpn_manager", { enabled: true, type: "wireguard", address: "10.66.0.2", routes: "10.66.0.0/24", endpoint: "vpn.example.com", port: 51820 });
  /* a probe's VPN setting (2026-11-06): after the defaults above, which would undo it */
  if ((window.__mockPreset || {}).imuManager) ov("imu_manager", window.__mockPreset.imuManager);
  if ((window.__mockPreset || {}).vpnManager) ov("vpn_manager", window.__mockPreset.vpnManager);
  ov("usb_host_manager", { enabled: true, role: "host" });
  /* the "gps_off" USB scene is a receiver ignored because the USB GPS receiver switch
     is off (usb_acm_cli v2, issue #978: `gps` default true, `console` default false) */
  if ((window.__mockPreset || {}).usb === "gps_off") ov("usb_acm_cli", { gps: false });
  /* a probe's order of the GPS sources (usb_acm_cli.gps_sources, 2026-12-11) */
  if ((window.__mockPreset || {}).gpsSources !== undefined) ov("usb_acm_cli", { gps_sources: window.__mockPreset.gpsSources });
  /* the carrier settings the wizard relays to the dongle (Quick Setup's USB step) */
  ov("espnetlink", { apn: "", apn_user: "", apn_password: "" });
  ov("event_manager", {
    enabled: true,
    timers: [{ name: "dest1", period_s: 5 }],
    rules: [
      { name: "dest1", on: "timer.tick", match: { timer: "dest1" }, do: "mqtt.publish", with: { topic: "~/autopid", payload: "${autopid.data}" } },
      { name: "bump_event", on: "imu.bump", do: "mqtt.publish", with: { topic: "~/events", payload: "{\"event\":\"bump\"}" } },
      { name: "low_batt", on: "battery.threshold", enabled: false, do: "http.post", with: { url: "http://example.com/alert", body: "{\"v\":${volts}}" } },
    ],
  });

  /* a probe's own rules (2026-12-03, probe_groups.mjs) */
  if ((window.__mockPreset || {}).eventManager) ov("event_manager", window.__mockPreset.eventManager);

  const now = () => Math.floor(Date.now() / 1000);

  /* what GET /api/sleep (and a hold) answer: the countdown counted down from the first read */
  /* what GET /api/imu answers (2026-12-16); `tick`: a read moves a running measurement on */
  const imuStatus = (tick) => {
    const m = state.imu, base = { activity: "stationary", accel: m.accel === undefined ? { x: 0.018, y: -0.989, z: -0.129 } : m.accel, temp: 34.5, live: !!m.live };
    if (!m.live) return { ...base, bump: null };
    if (tick && m.state === "measuring" && !m.moving) {
      m.progress = Math.min(100, m.progress + 34);
      if (m.progress >= 100) { m.state = "level"; m.starts = 0; m.bend = false; m.time = Math.floor(Date.now() / 1000); }
    }
    const w = Math.sin(Date.now() / 900), known = m.state === "ready";
    return { ...base, ts_ms: 123456, gyro: m.gyro === undefined ? { x: -1.08, y: -0.64, z: -1.38 } : m.gyro, rate: 50, accel_range: 2, gyro_range: 500,
      level: { state: m.state, progress: m.state === "measuring" ? m.progress : 0, moving: m.state === "measuring" && !!m.moving, failed: !!m.failed,
        starts: m.state === "level" ? m.starts : 0, bend: m.state === "level" && !!m.bend, time: m.time },
      car: m.state === "none" || m.state === "measuring" ? null : m.car || { yaw_rate: +(9 * w).toFixed(2), accel: known ? +(0.31 * w).toFixed(3) : null,
        corner: known ? +(0.22 * w).toFixed(3) : null, pitch: known ? 1.2 : null, roll: known ? -0.8 : null },
      bump: { g: 0.42, axes: 4, age_s: 12 }, samples: 6000, errors: 0, late: 0,
      streams: { websocket: { listening: false, frames: 0, samples: 0, dropped: 0 }, bluetooth: { listening: false, frames: 0, samples: 0, dropped: 0 } } };
  };
  const sleepStatus = () => {
    const sm = (S.sleep_manager && S.sleep_manager.values) || {};
    const sp = state.sleepPending;
    if (sp && !sp.t0) sp.t0 = Date.now();
    const left = sp ? Math.max(0, Math.ceil(sp.in_s - (Date.now() - sp.t0) / 1000)) : 0;
    const hold = sp && state.holdUntil > Date.now() ? Math.ceil((state.holdUntil - Date.now()) / 1000) : 0;
    /* a client's requests (2026-12-01): state.keepAwake = { until: ms, by } is a
       keep-awake lease; a sleep that was asked for is state.sleepPending =
       { cause: "request", in_s, wake_after_s, by } */
    const ka = state.keepAwake && state.keepAwake.until > Date.now() ? state.keepAwake : null;
    const asked = sp && sp.cause === "request" ? sp : null;
    return { enabled: sm.enabled !== false, state: sp && !asked && sm.enabled !== false ? "low_voltage" : "normal", voltage: state.batteryV,
      keep_awake_s: ka ? Math.ceil((ka.until - Date.now()) / 1000) : 0, keep_awake_by: ka ? ka.by || "" : "",
      wake_after_s: asked ? asked.wake_after_s || 0 : 0, request_by: asked ? asked.by || "" : "",
      sleep_v: (sm.sleep_mv || 13100) / 1000, wake_v: (sm.wake_mv || 13200) / 1000, naps: 0,
      pending: sp ? sp.cause : "none", sleep_in_s: left, critical_v: 11.9, critical_s: 300,
      hold_s: hold, holds_left: 3 - state.holds, holds_max: 3,
      activity_s: sp && state.logReadUntil > Date.now() ? Math.ceil((state.logReadUntil - Date.now()) / 1000) : 0,
      activity_why: sp && state.logReadUntil > Date.now() ? "log" : "",
      /* the short wake and the battery alerts (2026-12-10): state.shortWake = true is a boot that is up only
         to send (a hold makes it a normal wake), state.batteryLow the warning given, state.protect the
         protection's note { active, volts, time, count }, state.batteryLowLast the record of the last
         warning { volts, time } */
      short_wake: !!state.shortWake, short_wake_s: state.shortWake ? 30 : 0, alert_wakes: state.shortWake ? 1 : 0,
      battery_low: !!state.batteryLow, battery_low_v: sm.batt_alert ? (sm.batt_alert_mv || 12100) / 1000 : 0,
      battery_low_last: state.batteryLowLast || { volts: 0, time: 0 },
      protect: state.protect || { active: false, volts: 0, time: 0, count: 0 } };
  };
  /* what /api/usb, /api/espnetlink, /api/usb/acm and /api/gps answer for the USB
     scene state.usb names (Quick Setup's USB step, 2026-10-07): "none",
     "espnetlink_fresh" (on the cable, pairing on hold behind the factory AP
     password), "espnetlink" (paired, WiCAN on the dongle's WiFi: LTE and GPS live),
     "espnetlink_home" (paired, WiCAN on the home WiFi: the dongle standing by),
     "eth" (an ASIX adapter with an address), "eth_nolink" (the adapter, no cable),
     "gps" (a u-blox receiver read by the console, with a fix), "gps_nofix" (the
     receiver identified, the console off: read after the restart), "gps_car" (the
     receiver read, the fix served is the car's own: `car` before `usb` in
     gps_sources), "car" (nothing on the connector, the car's fix), "unknown" (a
     memory stick). A valid /api/gps names its source since 2026-12-02. `device` on /api/usb is the enumerated device whatever its class
     (the shape the GPS part needs from the firmware) */
  const usbScene = () => {
    const k = state.usb;
    if (!k) return null;
    const usb0 = { enabled: true, device_present: false, host_active: true, eth_connected: false, driver: "", ip: "", attaches: 0, vid: "0000", pid: "0000", vbus: true };
    const nl0 = { enabled: true, mode: "wifi_modem", auto_pair: true, paired: false, ssid: "", device_id: "", uplink: "wifi", on_link: false, host: "",
      pair_blocked_factory_pw: false, last_error: "", dongle_fw: "", dongle_api: 0, dongle_api_min: 7, health_unsupported: false,
      usb: { attached: false, dongle_console: false, pair_state: "idle", cuts: 0, vbus_cycles: 0, errors: 0 }, gps: { valid: false }, dongle: { valid: false }, polls: 0, failures: 0, link_ups: 0 };
    const nlv = (S.espnetlink && S.espnetlink.values) || {};
    /* dongle api 8 + the carrier relay (2026-10-07): `apn` is the WiCAN's setting,
       `carrier_synced` whether the pairing pass found the dongle holding it */
    const fw = { dongle_fw: "v1.22-41-gf2f6aa2", dongle_api: 8, dongle_api_min: 7, device_id: "206ef1894a5d", apn: nlv.apn || "", carrier_synced: true, carrier_note: "", prefs: { agnss: "on", wifi_ap: "not_managed" } };
    /* the dongle's health as WiCAN relays it (`sim`, `stage`, `ip` and `age_s` are
       dongle api 8; read over the cable during pairing too, so a fresh device sees
       them before its restart) */
    const health = { valid: true, lte_connected: true, attached: true, rssi_dbm: -67, operator: "ALDI Mobile", network_type: "eMTC", ip: "10.86.12.44", sim: "ready", stage: "connected", gps_fix: false, usb_data: true, age_s: 2 };
    const paired = { ...nl0, ...fw, paired: true, ssid: "ESPNetLink_894A5D", usb: { attached: false, pair_state: "done", cuts: 1, vbus_cycles: 0, errors: 0 } };
    /* the car's own fix (car_gps): no satellites, the accuracy from its dilution of precision */
    const carFix = { valid: true, source: "car", latitude: 48.858370, longitude: 2.294481, accuracy: 6, altitude: 35, speed: 15.83, heading: 123.4, satellites: 0, age_ms: 700 };
    const fix = { valid: true, source: "usb", latitude: -25.344400, longitude: 131.036900, accuracy: 4, altitude: 88.8, speed: 0.3, heading: 270.5, satellites: 9, age_ms: 800 };
    const nofix = { valid: false };
    const ublox = { vid: "1546", pid: "01a7", class: "cdc", product: "u-blox 7 - GPS/GNSS Receiver" };
    /* /api/usb/acm since 2026-10-07: `reading` (the console enabled and its RX task on the
       device) and `mode` ("nmea" once a receiver's sentences arrived, else "console") */
    /* `gps` and `console` since 2026-10-11 (usb_acm_cli v2): the two switches as applied */
    const off = { connected: false, reading: false, mode: "console", nmea_sentences: 0, gps: true, console: false };
    switch (k) {
      case "none": return { usb: usb0, nl: nl0, acm: off, gps: nofix };
      case "espnetlink_fresh":
      case "espnetlink_nosim": {
        const hold = state.apDefaultPassword === true;
        const d = k === "espnetlink_nosim" ? { ...health, lte_connected: false, attached: false, rssi_dbm: 0, operator: "", network_type: "", ip: "", sim: "missing", stage: "not_started" } : health;
        return { usb: { ...usb0, device_present: true, eth_connected: true, driver: "cdc_ncm", ip: "192.168.7.2", attaches: 1, vid: "303a", pid: "4007", device: { vid: "303a", pid: "4007", class: "cdc_ncm", product: "ESPNetLink" } },
          nl: { ...nl0, ...fw, pair_blocked_factory_pw: hold, last_error: hold ? "the access point still has the factory password: set a new one (8 to 63 characters)" : "",
            usb: { attached: true, pair_state: hold ? "hold" : "read_key", cuts: 0, vbus_cycles: 0, errors: 0 }, dongle: d },
          acm: off, gps: nofix };
      }
      case "espnetlink": return { usb: { ...usb0, device_present: true, eth_connected: true, driver: "rndis", ip: "192.168.7.2", attaches: 1, vid: "303a", pid: "4007", device: { vid: "303a", pid: "4007", class: "rndis", product: "ESPNetLink" } },
        nl: { ...paired, mode: "usb_rndis", uplink: "espnetlink_usb", on_link: true, host: "192.168.7.1", gps: { valid: true, age_ms: 800, satellites: 9 },
          usb: { attached: true, pair_state: "ncm_up", cuts: 0, vbus_cycles: 0, errors: 0 },
          dongle: { ...health, rssi_dbm: -59, gps_fix: true }, polls: 42, link_ups: 1 },
        acm: off, gps: fix };
      /* 2026-10-13: the usb_rndis default on a fresh WiCAN (no hold, the dongle on
         the wire at once), the same with no fix, a PIN-locked SIM, the GPS nudge */
      case "espnetlink_fresh_usb":
      case "espnetlink_usb_nofix":
      case "espnetlink_pin":
      case "espnetlink_usb_nolte":
      case "espnetlink_nudge": {
        const usbUp = { ...usb0, device_present: true, eth_connected: true, driver: "rndis", ip: "192.168.7.2", attaches: 1, vid: "303a", pid: "4007", device: { vid: "303a", pid: "4007", class: "rndis", product: "ESPNetLink" } };
        const base = { ...nl0, ...fw, dongle_api: 9, mode: "usb_rndis", paired: false, uplink: "espnetlink_usb", on_link: true, host: "192.168.7.1",
          usb: { attached: true, pair_state: "ncm_up", cuts: 0, vbus_cycles: 0, errors: 0 }, polls: 12, link_ups: 1 };
        const d = k === "espnetlink_pin" ? { ...health, lte_connected: false, attached: false, rssi_dbm: 0, operator: "", network_type: "", ip: "", sim: "pin", stage: "sim_pin" }
          /* 2026-10-28: a SIM the dongle cannot attach with on its default APN (the Simbase
             case): registered nowhere, the radio sees the cell, no internet */
          : k === "espnetlink_usb_nolte" ? { ...health, lte_connected: false, attached: false, rssi_dbm: -71, operator: "", network_type: "", ip: "", sim: "ready", stage: "connecting" }
          : { ...health, operator: "Telstra", network_type: "LTE" };
        const hint = { no_fix_s: k === "espnetlink_nudge" ? 760 : 0 };
        return { usb: usbUp, nl: { ...base, dongle: d, gps_hint: hint }, acm: off, gps: nofix };
      }
      case "espnetlink_home": return { usb: { ...usb0, device_present: true, attaches: 1 }, nl: paired, acm: off, gps: nofix };
      /* dongle api 9 (2026-10-12): usb_mode=console, the CDC console alone on the
         cable, no USB Ethernet: paired earlier, the WiCAN on its home WiFi, the
         console bound and readable */
      case "espnetlink_console": return { usb: { ...usb0, device_present: true, attaches: 1, device: { vid: "303a", pid: "4007", class: "cdc", product: "ESPNetLink" } },
        nl: { ...paired, dongle_api: 9, usb: { attached: false, dongle_console: true, pair_state: "idle", cuts: 0, vbus_cycles: 0, errors: 0 } },
        acm: { connected: true, reading: true, mode: "console", nmea_sentences: 0, gps: true, console: true }, gps: nofix };
      case "eth": return { usb: { ...usb0, device_present: true, eth_connected: true, driver: "asix", ip: "10.42.2.37", attaches: 1, vid: "0b95", pid: "772b", device: { vid: "0b95", pid: "772b", class: "vendor", product: "AX88772B" } },
        nl: nl0, acm: off, gps: nofix };
      case "eth_nolink": return { usb: { ...usb0, device_present: true, driver: "asix", attaches: 1, device: { vid: "0b95", pid: "772b", class: "vendor", product: "AX88772B" } }, nl: nl0, acm: off, gps: nofix };
      case "gps": return { usb: { ...usb0, device_present: true, attaches: 1, device: ublox }, nl: nl0, acm: { connected: true, reading: true, mode: "nmea", nmea_sentences: 412, gps: true, console: false }, gps: fix };
      /* the receiver read by default (issue #978), no fix yet */
      case "gps_car": return { usb: { ...usb0, device_present: true, attaches: 1, device: ublox }, nl: nl0, acm: { connected: true, reading: true, mode: "nmea", nmea_sentences: 412, gps: true, console: false }, gps: carFix };
      case "car": return { usb: usb0, nl: nl0, acm: off, gps: carFix };
      case "gps_nofix": return { usb: { ...usb0, device_present: true, attaches: 1, device: ublox }, nl: nl0, acm: { connected: true, reading: true, mode: "nmea", nmea_sentences: 23, gps: true, console: false }, gps: nofix };
      /* the receiver bound but ignored: the USB GPS receiver switch is off */
      case "gps_off": return { usb: { ...usb0, device_present: true, attaches: 1, device: ublox }, nl: nl0, acm: { connected: true, reading: false, mode: "console", nmea_sentences: 0, gps: false, console: false }, gps: nofix };
      case "unknown": return { usb: { ...usb0, device_present: true, attaches: 1, device: { vid: "0781", pid: "5581", class: "mass_storage", product: "SanDisk Ultra" } }, nl: nl0, acm: off, gps: nofix };
    }
    return null;
  };
  /* the SD slot (2026-10-25): __mockPreset.sd names the scene: "mounted" (the
     default, the 16 GB bench card), "exfat" (the 64 GB factory card WiCAN cannot
     read), "exfat_failfmt" (the same, the format fails), "blank", "unknown",
     "failed" (a card that does not answer), "absent"; a format through
     POST /api/sdcard/format takes __mockPreset.sdFormatMs (default 1500) and
     then the card is mounted and empty. */
  const SD_CARDS = {
    big: { name: "SD64G", type: "SDHC/SDXC", capacity_bytes: 63864569856, sector_size: 512, speed_khz: 40000, serial: "6b2f91a4" },
    bench: { name: "SC16G", type: "SDHC/SDXC", capacity_bytes: 15931539456, sector_size: 512, speed_khz: 40000, serial: "0d47c1e2" },
  };
  const SD_SCENES = {
    mounted: { state: "mounted", reason: "", card: SD_CARDS.bench },
    exfat: { state: "unreadable", reason: "exfat", card: SD_CARDS.big },
    exfat_failfmt: { state: "unreadable", reason: "exfat", card: SD_CARDS.big, failfmt: true },
    blank: { state: "unreadable", reason: "blank", card: SD_CARDS.bench },
    unknown: { state: "unreadable", reason: "unknown", card: SD_CARDS.bench },
    failed: { state: "failed", reason: "ESP_ERR_TIMEOUT", card: null },
    absent: { state: "absent", reason: "", card: null },
  };
  const sdScene = SD_SCENES[(window.__mockPreset || {}).sd || "mounted"] || SD_SCENES.mounted;
  const state = {
    scan: { status: "idle", found: 0 },
    sd: { state: sdScene.state, reason: sdScene.reason, card: sdScene.card ? { ...sdScene.card } : null, failfmt: !!sdScene.failfmt,
          format: { state: "idle", error: "", took_ms: 0, age_s: 0, cluster_kb: sdScene.card && sdScene.card.capacity_bytes > 32 * 1024 * 1024 * 1024 ? 32 : 16, phrase: "format sdcard" },
          fs: null, formatted: false },
    sdPosts: [],
    sdFormatMs: typeof (window.__mockPreset || {}).sdFormatMs === "number" ? window.__mockPreset.sdFormatMs : 1500,
    /* Quick Setup (2026-10-01): a probe presets window.__mockPreset before
       the page boots (fresh device = factory AP password); the vehicle
       identity file, the broker bit and HA's registration are toggles */
    apDefaultPassword: (window.__mockPreset || {}).apDefaultPassword === true,
    staConnected: (window.__mockPreset || {}).staConnected !== false,
    mqttConnected: (window.__mockPreset || {}).mqttConnected !== false,   /* the broker bit (2026-11-03) */
    webhookUrl: undefined,            /* undefined = the ha_webhooks setting */
    vehicle: (window.__mockPreset || {}).vehicle || null,   /* null = no vehicle.json yet */
    /* the vehicle STORE (second pass): entries keyed by VIN or fp:<hash> */
    vehicles: (window.__mockPreset || {}).vehicles || { current: "", vehicles: [] },
    /* the battery the wizard's Battery and sleep step watches: a probe moves it (14.3 = charging, 12.8 = resting) */
    batteryV: typeof (window.__mockPreset || {}).batteryV === "number" ? window.__mockPreset.batteryV : 12.52,
    /* the sleep countdown (2026-10-06): null = nothing counts, whatever batteryV says (the mock's
       ladder does not run by itself); a probe sets {cause: "delay" | "critical", in_s: N} and the
       mock counts it down from the first read, then stops answering like a device that went to
       sleep (state.asleep; set it back to false to "wake" it) */
    sleepPending: (window.__mockPreset || {}).sleepPending || null,
    /* store and forward (2026-11-06): what /api/logger's export{} block and
       files count say, and a log read in progress (logReadS seconds of the
       sleep extension left: /api/sleep activity_s) */
    loggerExport: (window.__mockPreset || {}).loggerExport || null,
    loggerFiles: (window.__mockPreset || {}).loggerFiles || 0,
    logReadUntil: typeof (window.__mockPreset || {}).logReadS === "number" ? Date.now() + 1000 * window.__mockPreset.logReadS : 0,
    asleep: false,
    /* the USB connector as Quick Setup's USB step sees it (2026-10-07): a preset or
       __mockState.usb names the scene, usbScene() below spells it out; null = the
       routes' own answers (the USB page probe's) */
    usb: (window.__mockPreset || {}).usb || null,
    /* the Quick Setup reconnect screen (2026-10-06): `offline` = this page's
       own origin is out of reach (the phone left the access point);
       `linkAnswers` = WiCAN answers at the mDNS link (the phone has arrived
       on the home WiFi and WiCAN joined it) */
    offline: false,
    linkAnswers: false,
    /* the app tokens of the admin password (2026-11-29, GitHub issue #1106):
       appTokens = what GET /api/auth/tokens lists (a probe presets
       __mockPreset.appTokens; null = a firmware without the routes, 404),
       appTokenLists counts the reads, appTokenDeletes keeps the query of
       every DELETE /api/auth/token as it was sent (the name's encoding), and
       appTokenRefuse = {status, error} answers the DELETEs with that (403:
       the browser is signed in with a token, not with the password) */
    appTokens: (window.__mockPreset || {}).appTokens !== undefined ? window.__mockPreset.appTokens : [],
    appTokenLists: 0,
    appTokenDeletes: [],
    appTokenRefuse: null,
    /* the security log (2026-12-04): securityLog = the records that
       GET /api/security/log gives, newest first (a probe presets
       __mockPreset.securityLog; null = a firmware without the route, 404),
       securityLogReads keeps the query of every read as it was sent */
    securityLog: (window.__mockPreset || {}).securityLog !== undefined ? window.__mockPreset.securityLog : [
      { seq: 7, class: "data", event: "data_read", via: "http", who: "192.168.80.2", detail: "dl_1796371200.db", time: 1796375100, iso: "2026-12-04T09:05:00Z", boot: 2, uptime_s: 522, count: 1, span_s: 0 },
      { seq: 6, class: "data", event: "data_read", via: "http", who: "192.168.80.30", detail: "export", time: 1796375000, iso: "2026-12-04T09:03:20Z", boot: 2, uptime_s: 422, count: 37, span_s: 74 },
      { seq: 5, class: "access", event: "login", via: "http", who: "192.168.80.2", detail: "", time: 1796374990, iso: "2026-12-04T09:03:10Z", boot: 2, uptime_s: 412, count: 1, span_s: 0 },
      { seq: 4, class: "access", event: "login_failed", via: "http", who: "192.168.80.2", detail: "", time: 1796374950, iso: "2026-12-04T09:02:30Z", boot: 2, uptime_s: 372, count: 2, span_s: 9 },
      { seq: 3, class: "change", event: "settings", via: "http", who: "192.168.80.2", detail: "wifi_manager", time: 1796371200, iso: "2026-12-04T08:00:00Z", boot: 1, uptime_s: 95, count: 1, span_s: 0 },
      { seq: 2, class: "change", event: "password", via: "http", who: "192.168.80.2", detail: "set", time: 0, iso: "", boot: 1, uptime_s: 61, count: 1, span_s: 0 },
      { seq: 1, class: "change", event: "factory_reset", via: "button", who: "", detail: "", time: 0, iso: "", boot: 1, uptime_s: 3, count: 1, span_s: 0 }],
    securityLogReads: [],
    /* the address the mock's own browser has in the log (a probe presets __mockPreset.securityLogYou) */
    securityLogYou: (window.__mockPreset || {}).securityLogYou !== undefined ? window.__mockPreset.securityLogYou : "192.168.80.2",
    /* the admin password (2026-12-04): what the device knows. A probe presets
       __mockPreset.auth = {required, password, session, mandatory}:
       `required` is the setting "Require a password", `password` the one
       stored (null = none), `session` whether this browser has logged in,
       `mandatory` a firmware that makes the password mandatory (a stored one
       is asked for whatever the switch says and cannot be removed; while
       none is stored only the first password can be set). The page reloads itself
       after a login and a logout, so `session` is kept in sessionStorage and
       outlives the reload as the device's cookie would. null = a firmware
       without the routes (404). authPosts keeps every POST to /api/auth/*
       (path and body), authGated counts the requests refused with 401. */
    auth: (() => {
      const p = (window.__mockPreset || {}).auth;
      if (p === null) return null;
      const a = Object.assign({ required: false, password: null, session: false, fails: 0, mandatory: false }, p || {});
      try { const kept = sessionStorage.getItem("mockAuth"); if (kept) Object.assign(a, JSON.parse(kept)); } catch { /* no storage */ }
      return a;
    })(),
    authPosts: [],
    authGated: 0,
    /* HTTPS (2026-12-05): what GET /api/auth/state says about the second
       server. A probe presets __mockPreset.https with the members it wants
       otherwise ({enabled, running, port, secure, plain_http, fingerprint,
       not_after}); null = a firmware without it (no `https` in the answer).
       `sent_on: true` is a unit that sends a request in clear on to https
       (the setting "Plain http from the home network"): a fetch then fails,
       as it does in a browser (a page in clear may not follow to another
       scheme), and one that asks not to follow gets the opaque redirect.
       sentOnAsks counts the requests such a unit was asked, manualAsks the
       requests that asked not to follow (whatever the unit is). */
    https: (() => {
      const p = (window.__mockPreset || {}).https;
      if (p === null) return null;
      return Object.assign({ enabled: true, running: true, port: 443, secure: false, plain_http: "serve",
        fingerprint: "3A:7F:0C:91:E4:5B:D2:68:1F:A0:47:C3:9E:25:B6:0D:F8:72:4A:E1:5C:93:0B:D7:6E:14:A9:CF:38:82:5D:F0",
        not_after: "2049-12-31", sent_on: false }, p || {});
    })(),
    sentOnAsks: 0,
    manualAsks: 0,
    /* the factory default mode's setup window (2026-12-04): a probe presets
       __mockPreset.setup = {phase, left_s, admin_set, error} for a device
       that is not set up (absent = a device in normal use). While it is
       there the mock answers as the window does: the state says `setup`,
       /api/setup/* works, every other route is 403. The probe stands in for
       the button: it sets setup.phase = "stored" (the press), or
       __mockState.offline (the restart). setupPosts keeps every body sent to
       POST /api/setup/passwords, setupGated counts the 403s, setupReads the
       reads of the state. */
    setup: (() => {
      const p = (window.__mockPreset || {}).setup;
      return p ? Object.assign({ phase: "open", left_s: 180, admin_set: false, error: "" }, p) : null;
    })(),
    setupPosts: [],
    setupGated: 0,
    setupReads: 0,
    /* the connection test (2026-10-06, POST/GET /api/wifi/try): tryResult =
       connected | password | not_found | refused | no_ip | timeout, the
       answer after tryDelayMs; tryMode "ap" refuses the POST (no station
       interface); trial = the running/last trial, tryPosts counts starts */
    tryResult: (window.__mockPreset || {}).tryResult || "connected",
    tryDelayMs: typeof (window.__mockPreset || {}).tryDelayMs === "number" ? window.__mockPreset.tryDelayMs : 1500,
    tryMode: (window.__mockPreset || {}).tryMode || "apsta",
    trial: null,
    tryPosts: 0,
    imu: { live: false, state: "none", progress: 0, moving: false, failed: false, starts: 0, bend: false, time: 0,
           ...((window.__mockPreset || {}).imu || {}) },
    holds: 0,                 /* POST /api/sleep/hold presses this boot (three allowed) */
    holdUntil: 0,
    keepAwake: null,          /* a client's keep-awake lease: { until: ms, by } (2026-12-01) */
    /* the CAN link and autopid's bus guard (2026-10-03): null = a healthy 500k bus, nothing parked */
    canLink: (window.__mockPreset || {}).can || null,
    busGuard: (window.__mockPreset || {}).busGuard || null,
    /* rows not sent because their own init sets a protocol this bus cannot take (2026-10-05): {reason, ms} */
    busRefused: (window.__mockPreset || {}).busRefused || null,
    /* trouble codes (2026-10-03): null = DTC off, no scan yet; "obd" = an
       OBD-II car with codes; "wwh" = an ISO 27145 vehicle, two ECUs */
    dtc: (window.__mockPreset || {}).dtc || null,
    dtcReport: null,                  /* set by a clear */
    /* the car a detection finds: "wwh" = an ISO 27145 van on 29-bit ids */
    detect: (window.__mockPreset || {}).detect || "obd2",
    /* the UDS Tool's live path + exclusive switch (GET/POST /api/uds) */
    uds: { backend_setting: "auto", backend_active: "isotp", provider: "esp_isotp", can_running: true,
           exclusive: true, exclusive_default: true, holding: false, autopid_paused: false, session_active: false,
           exclusive_idle_ms: 10000, max_request: 64, max_response: 4096, last: null },
    j2534Exclusive: true,
    /* this boot's restart record (probes swap it: power_wake / periodic_wake / panic …) */
    lastRestart: { reason: "software", planned: true, planned_reason: "config_apply", source: "config_server" },
    dirs: new Set(),            /* folders created through /api/fs/mkdir */
    loggerRunning: false,       /* true -> /api/logger reports the active file (write-locked) */
    clockUnset: !!(window.__mockPreset || {}).clockUnset,   /* a boot without a clock: /api/rtc valid false */
    sdMounted: sdScene.state === "mounted",   /* false -> /api/status says no card, /sd listings fail */
    autopidCfg: (window.__mockPreset || {}).autopidCfg || {
      version: 1,
      groups: [{ name: "default", enabled_default: true, period_ms: 1000 }],
      pids: [
        { name: "RPM", cmd: "010C1", group: "default", period_ms: 1000, type: "std", parameters: [{ name: "RPM", expression: "(B2*256+B3)/4", unit: "rpm", min: 0, max: 8000 }] },
        { name: "Speed", cmd: "010D1", group: "default", period_ms: 1000, type: "std", parameters: [{ name: "Speed", expression: "B2", unit: "km/h", class: "speed", min: 0, max: 255 }] },
        { name: "Coolant", cmd: "01051", group: "default", period_ms: 5000, type: "std", parameters: [{ name: "Coolant", expression: "B2-40", unit: "°C", class: "temperature", min: -40, max: 215 }] },
        { name: "OilTemp", cmd: "2101AF1", group: "default", period_ms: 2000, type: "custom", parameters: [{ name: "OilTemp", expression: "B4-40", unit: "°C" }] },
      ],
      /* the shape a device stores (2026-11-23): until then this filter was a flat row with its ID as text under `id`,
         a shape the firmware refuses, and the mock took it on a PUT, so no probe saw what a filter without an ID does */
      filters: [{ frame_id: 0x18DAF110, monitor_ms: 1000, parameters: [{ name: "SOC_BMS", expression: "B5/2", unit: "%" }] }],
    },
    dash: { RPM: 843, Speed: 0, Coolant: 88, SOC_BMS: 71.5 },
    polls: 1200, groupOn: true,
    files: { "/data/scripts/hello.be": "# hello.be\nlog('hello from the mock')\n" },   /* /api/fs upload/download/delete of small text files (dashboard layout, scripts) */
    scriptBusy: false, runs: 0, checks: 0, stops: 0,   /* the Scripts page */
    /* the ECU flash lock (2026-11-30): what GET /api/scripts/status?brief=1 says. null: a device
       without the route (404). releaseKept: the record could not be erased, the lock opens for this start */
    flashLock: { lock: "idle", commit: "", running: false }, flashStatusReads: 0, flashReleases: [], flashReleaseKept: false,
    gateCalls: 0, loggerFile: "",   /* the dashboard history pauses the gate to read the active file */
    logEpoch: Math.floor(Date.now() / 1000) - 7200,   /* the fresh log files' epoch, fixed at load */
    /* the configuration backup (issue #979, 2026-10-11): /api/backup/*. A probe
       presets the key state, the card, the copies and the foreign card through
       __mockPreset.backup; staged = the backup under preview (file or copy) */
    backup: Object.assign({
      keyDownloaded: false, keyDownloadedAt: "", keyCreated: "2026-10-11T09:14:00Z",
      sd: sdScene.state === "mounted", sdDeviceId: null, copies: true, copiesRefreshed: "2026-10-11T09:14:00Z",
      inspectAs: "plain_this",   /* what an uploaded file reads as: plain_this | enc_other | redacted | newer | v1 */
      held: false, heldSince: "2026-10-15T08:00:00Z",   /* the copies hold everything from before a factory reset (issue #987) */
      leftOut: null,   /* [{name, why}] the databases part leaves out (issue #989): the status, the file, the preview */
    }, (window.__mockPreset || {}).backup || {}),
    backupStaged: null, backupRestores: [], backupRefreshes: 0, backupUnlocks: 0,
  };

  const STD_ROWS = [
    ["0104", "Engine Load", "B3*100/255", "%"], ["0105", "Coolant Temp", "B3-40", "°C"],
    ["010B", "Intake MAP", "B3", "kPa"], ["010C", "Engine RPM", "(B3*256+B4)/4", "rpm"],
    ["010D", "Vehicle Speed", "B3", "km/h"], ["010F", "Intake Air Temp", "B3-40", "°C"],
    ["0111", "Throttle", "B3*100/255", "%"], ["012F", "Fuel Level", "B3*100/255", "%"],
  ].map(([pid, name, expr, unit]) => ({
    pid: parseInt(pid.slice(2), 16), cmd: pid + "1", name,
    parameters: [{ name: name.replaceAll(" ", "_"), expression: expr, unit, class: "" }],
  }));

  /* an ISO 27145 vehicle's scan rows: service 22, the data one byte
     further in, each row addressed to the ECU that owns the value */
  const WWH_ROWS = [
    ["22F404", "CalcEngineLoad", "B3*0.3921568692", "%", "ATSH18DA00F1"],
    ["22F405", "EngineCoolantTemp", "B3-40", "degC", "ATSH18DA00F1"],
    ["22F40C", "EngineRPM", "[B3:B4]*0.25", "rpm", "ATSH18DA00F1"],
    ["22F40D", "VehicleSpeed", "B3", "km/h", "ATSH18DA00F1"],
    ["22F43C", "CatTempBank1Sens1", "[B3:B4]*0.1-40", "degC", "ATSH18DA3DF1"],
  ].map(([cmd, name, expr, unit, init]) => ({
    pid: parseInt(cmd.slice(4), 16), cmd, name, init,
    parameters: [{ name, expression: expr, unit, class: "" }],
  }));
  const WWH_VIN = "1WCANWWH0TRUCK001";
  /* a J1939 truck's rows (TASK_j1939_wwh.md phase 5): one row per SPN of the
     built-in table, PGN:<hex> commands, little-endian expressions */
  const J1939_ROWS = [
    ["F004", 190, "EngineSpeed", "(B3+B4*256)*0.125", "rpm", "none", 0, 8031.875],
    ["F004", 513, "ActualEnginePercentTorque", "B2-125", "%", "none", -125, 125],
    ["F003", 91, "AccelPedalPosition1", "B1*0.4", "%", "none", 0, 100],
    ["FEF1", 84, "WheelBasedVehicleSpeed", "(B1+B2*256)*0.00390625", "km/h", "speed", 0, 250.99609375],
    ["FEEE", 110, "EngineCoolantTemperature", "B0-40", "degC", "temperature", -40, 210],
    ["FEEF", 100, "EngineOilPressure", "B3*4", "kPa", "pressure", 0, 1000],
    ["FEE5", 247, "EngineTotalHours", "(B0+B1*256+B2*65536+B3*16777216)*0.05", "hours", "duration", 0, 210554060.75],
  ].map(([pgn, spn, name, expression, unit, cls, min, max]) => ({
    pgn, spn, cmd: "PGN:" + pgn, name, parameters: [{ name, expression, unit, class: cls, min, max }],
  }));
  const J1939_VIN = "1WCANJ1939TRUCK01";
  const j1939Listening = () => (window.__mockPreset || {}).j1939Listening === true;
  /* phase 6: `mode active`, the address claimed (the listener is up then) */
  const j1939Active = () => (window.__mockPreset || {}).j1939Active === true;
  const scanRows = () => (state.detect === "wwh" ? WWH_ROWS : state.detect === "j1939" ? J1939_ROWS : STD_ROWS);
  const scanCar = () => (state.detect === "wwh"
    ? { key: WWH_VIN, protocol: "7", dialect: "uds", fingerprint: "2429aa55", ecus: "18DAF13D:80000001,18DAF100:981B8003", j1939: false }
    : state.detect === "j1939"
    /* a J1939-only truck: no chip protocol; the VIN comes from the listener (BAM), the
       sample path without it knows the controllers alone */
    ? { key: j1939Listening() ? J1939_VIN : "fp:9be17165", vin: j1939Listening() ? J1939_VIN : "", protocol: "", dialect: "j1939", fingerprint: "9be17165", ecus: "0:0,B:0", j1939: true }
    /* a car that answers nothing standard (a Nissan Leaf, 2026-10-26): no VIN, no 0100; the
       profile's own request confirms it, its responders are the ECU set it is keyed by */
    : state.detect === "profileonly"
    ? { key: "fp:3b91c204", vin: "", protocol: "6", dialect: "obd2", fingerprint: "3b91c204", ecus: "7BB:00000000", j1939: false }
    : { key: "1WCAN0FW0P0000001", protocol: "6", dialect: "obd2", fingerprint: "9a3f17c2", ecus: "7E8:183F8003", j1939: false });

  /* GET /api/autopid/dtc, the shape of 2026-10-03: `path`, and a report
     with `sources` (the lamp per ECU) and `items` (who reported what) */
  const DTC_EMPTY = { valid: false, ts: 0, mil: false, mil_count: 0, ecus: 0, protocol: "obd",
                      stored: [], pending: [], permanent: [], new: [], sources: [], items: [] };
  const DTC_REPORTS = {
    obd: { valid: true, ts: 1790960000, mil: true, mil_count: 2, ecus: 1, protocol: "obd",
           stored: ["P0300", "P0420"], pending: ["P0171"], permanent: [], new: [],
           sources: [{ ecu: "7E8", mil: true, count: 2 }],
           items: [{ code: "P0300", kind: "stored", ecu: "7E8" }, { code: "P0420", kind: "stored", ecu: "7E8" },
                   { code: "P0171", kind: "pending", ecu: "7E8" }],
           desc: { P0300: "Random/Multiple Cylinder Misfire Detected", P0420: "Catalyst System Efficiency Below Threshold" } },
    wwh: { valid: true, ts: 1790960000, mil: true, mil_count: 2, ecus: 2, protocol: "wwh",
           stored: ["P0420", "P20EE"], pending: ["P2463-1F"], permanent: ["P0420"], new: [],
           sources: [{ ecu: "18DAF100", mil: true, count: 1 }, { ecu: "18DAF13D", mil: true, count: 1 }],
           items: [{ code: "P0420", kind: "stored", ecu: "18DAF100", status: 8, severity: 2 },
                   { code: "P20EE", kind: "stored", ecu: "18DAF13D", status: 12, severity: 2 },
                   { code: "P2463-1F", kind: "pending", ecu: "18DAF100", status: 4, severity: 4 },
                   { code: "P0420", kind: "permanent", ecu: "18DAF100", status: 8 }],
           desc: { P0420: "Catalyst System Efficiency Below Threshold" } },
    /* a J1939 truck (phase 5): the DM1 of two controllers, heard, not asked */
    j1939: { valid: true, ts: 1790960000, mil: true, mil_count: 3, ecus: 2, protocol: "j1939", j1939: true,
             lamps: { mil: true, rsl: false, awl: true, pl: false },
             stored: ["SPN110-0", "SPN3226-4", "SPN520192-31"], pending: [], permanent: [], new: [],
             sources: [{ sa: 0, lamps: { mil: true, rsl: false, awl: true, pl: false }, mil: true, count: 2 },
                       { sa: 11, lamps: { mil: false, rsl: false, awl: false, pl: false }, mil: false, count: 1 }],
             items: [{ code: "SPN110-0", kind: "stored", sa: 0, oc: 5 }, { code: "SPN3226-4", kind: "stored", sa: 0, oc: 1 },
                     { code: "SPN520192-31", kind: "stored", sa: 11 }],
             desc: {} },
  };
  /* phase 6, active mode: the previously active codes (DM2, asked for at the
     scan) join the report as pending items */
  const j1939ActiveReport = () => Object.assign(JSON.parse(JSON.stringify(DTC_REPORTS.j1939)), {
    pending: ["SPN100-1"],
    items: DTC_REPORTS.j1939.items.concat([{ code: "SPN100-1", kind: "pending", sa: 0, oc: 2 }]) });
  const dtcDoc = () => ({ enabled: !!state.dtc, allow_clear: !!state.dtc, scanning: false,
                          path: state.dtc === "wwh" ? "wwh" : state.dtc === "j1939" ? "j1939" : "obd",
                          report: state.dtcReport || (state.dtc === "j1939" && j1939Active() ? j1939ActiveReport()
                                                      : state.dtc ? DTC_REPORTS[state.dtc] : DTC_EMPTY) });
  /* GET /api/j1939: the listener (phase 4), off on a new device; `mode`,
     `claim` and `tx` since active mode (phase 6) */
  const j1939Claim = () => (j1939Active()
    ? { state: "claimed", address: 249, preferred: 249, tx_ready: true, name: "3C651A0000810080", claims_sent: 1, contests: 0, won: 0, lost: 0, held: 0, requests_answered: 0, cannot: 0 }
    : { state: "idle", address: 254, preferred: 249, tx_ready: j1939Listening(), name: "3C651A0000810080", claims_sent: 0, contests: 0, won: 0, lost: 0, held: 0, requests_answered: 0, cannot: 0 });
  const j1939Tx = () => ({ frames: j1939Active() ? 7 : 0, failed: 0, requests: j1939Active() ? 4 : 0, acks: 0, nacks: 0, nacks_sent: 0, tp_to_me: j1939Active() ? 1 : 0, tp_cts: j1939Active() ? 1 : 0, tp_eoma: j1939Active() ? 1 : 0, tp_aborts: 0, tp_reply_lost: 0 });
  const j1939Doc = () => (j1939Listening() || j1939Active()
    ? { enabled: true, state: "listening", bus: "j1939", mode: j1939Active() ? "active" : "listen", claim: j1939Claim(), tx: j1939Tx(), vin: J1939_VIN, can: { running: true, baud_kbps: 250, link: "verified", listen_only: !j1939Active() },
        stats: { rx_frames: 3545, rx_data: 3473, rx_tp_cm: 16, rx_tp_dt: 48, rx_diag: 0, rx_foreign: 0, queue_drops: 0, messages: 3489, not_kept: 0, evicted: 0, long_evicted: 0, entries: 19, entries_max: 384, sources: 2, tp_open: 0, tp_max: 8 },
        tp: { started: 16, completed: 16, seq_errors: 0, timeouts: 0, aborted: 0, replaced: 0, open: 0, no_session: 0, orphan_dt: 0, bad_cm: 0 } }
    : { enabled: false, state: "off", bus: "unknown", mode: "listen", claim: j1939Claim(), tx: j1939Tx(), vin: null, can: { running: false, baud_kbps: 500, link: "stopped", listen_only: true },
        stats: { rx_frames: 0, rx_data: 0, rx_tp_cm: 0, rx_tp_dt: 0, rx_diag: 0, rx_foreign: 0, queue_drops: 0, messages: 0, not_kept: 0, evicted: 0, long_evicted: 0, entries: 0, entries_max: 384, sources: 0, tp_open: 0, tp_max: 8 },
        tp: { started: 0, completed: 0, seq_errors: 0, timeouts: 0, aborted: 0, replaced: 0, open: 0, no_session: 0, orphan_dt: 0, bad_cm: 0 } });

  /* the Bluetooth pairing window (2026-12-05), for /api/ble and /api/ble/pairing: how long an opening lasts,
     and the state (read once from __mockBle.pairing; a probe empties __mockState.blePairingNow to set another) */
  const bleWindow = (b, g) => g.window_s !== undefined ? g.window_s
    : (b.bonding === false ? 0 : (b.pairing_window_min === undefined ? 5 : Number(b.pairing_window_min) || 0) * 60);
  const blePairing = (b, g) => { if (!state.blePairingNow) { const f = g.pairing || {};
      state.blePairingNow = { open: !!f.open, until: f.left_s ? Date.now() + f.left_s * 1000 : 0 }; }
    return state.blePairingNow; };
  /* the `https` member of the auth state: absent on a firmware without it */
  const httpsDoc = () => { if (!state.https) return {};
    const { sent_on, ...doc } = state.https; return { https: doc }; };
  const J = (o, status = 200) => ({
    ok: status < 300, status,
    headers: { get: (k) => (k.toLowerCase() === "content-type" ? "application/json" : null) },
    json: async () => JSON.parse(JSON.stringify(o)), text: async () => JSON.stringify(o),
  });
  const T = (s, status = 200) => ({
    ok: status < 300, status,
    headers: { get: (k) => (k.toLowerCase() === "content-type" ? "text/plain" : null) },
    json: async () => { throw new Error("not json"); }, text: async () => s,
  });

  const settingsList = () => ({
    components: Object.keys(S).sort().map((n) => ({ name: n, version: 1, degraded: false, pending_reboot: !!S[n].pending })),
  });

  /* ---- the configuration backup (issue #979): the device's answers over the mock ---- */
  const BK_DEV = "14c19f44e349", BK_OTHER = "68ee8f5a653d", BK_FW = "v6.0.0-preview";
  const bkParts = () => ({
    settings: { groups: Object.keys(S).length, bytes: 7100 },
    vehicles: { cars: 2, pids: (state.autopidCfg.pids || []).length, filters: (state.autopidCfg.filters || []).length, bytes: 9400 },
    databases: Object.assign({ dtc_db: 1, dbc: 1, bytes: 184000 }, state.backup.leftOut ? { left_out: state.backup.leftOut } : {}),
    scripts: { count: Object.keys(state.files).filter((p) => p.startsWith("/data/scripts/")).length, bytes: 2900 },
    dashboard: { present: true, bytes: 900 },   /* the mock device has a layout saved */
    certs: { sets: 1, bytes: 2100 },
  });
  const bkCopy = (present, id) => present
    ? { present: true, refreshed: state.backup.copiesRefreshed, bytes: 206400, parts: 6, fw_version: BK_FW, device_id: id,
        held: !!state.backup.held, held_since: state.backup.held ? state.backup.heldSince : "" }
    : { present: false, refreshed: "", bytes: 0, parts: 0, fw_version: "", held: false, held_since: "" };
  const bkStatus = () => {
    const b = state.backup;
    const sd = b.sd ? Object.assign({ card: true, free_bytes: 31240000000 }, bkCopy(b.copies || !!b.sdDeviceId, b.sdDeviceId || BK_DEV)) : { card: false, present: false };
    return {
      device_id: BK_DEV, fw_version: BK_FW, auto_copy: !!(S.config_backup && S.config_backup.values.auto_copy !== false),
      key: { created: b.keyCreated, downloaded: !!b.keyDownloaded, downloaded_at: b.keyDownloadedAt || "" },
      parts: bkParts(),
      excluded: ["logs on the SD card", "the restart history and the fault log", "the web UI extras cache (downloaded again when a page needs it)", "the firmware itself"],
      copies: { auto: !!(S.config_backup && S.config_backup.values.auto_copy !== false), internal: bkCopy(b.copies, BK_DEV), sd },
      staged: !!state.backupStaged,
    };
  };
  /* what a staged backup reads as; a file never carries the certificates part */
  const bkManifest = (kind, source, name) => {
    const p = bkParts();
    const fileParts = { settings: p.settings, vehicles: p.vehicles, databases: p.databases, scripts: p.scripts, dashboard: p.dashboard };
    const base = Object.assign({ source, name, created: "2026-10-11T09:14:00Z", device_id: BK_DEV, fw_version: BK_FW, version: 2, encrypted: false, redacted: false, locked: false, refused: false, other_device: false, warnings: [], parts: fileParts, errors: {} },
      state.backup.leftOut ? { left_out: { databases: state.backup.leftOut } } : {});
    if (kind === "enc_other") return Object.assign(base, { name: name || "wican-" + BK_OTHER + "-2026-10-04-encrypted.json", created: "2026-10-04T18:02:00Z", device_id: BK_OTHER, encrypted: true, locked: true, other_device: true, warnings: ["key_missing"], parts: {} });
    if (kind === "enc_other_open") return Object.assign(base, { name: name || "wican-" + BK_OTHER + "-2026-10-04-encrypted.json", created: "2026-10-04T18:02:00Z", device_id: BK_OTHER, encrypted: true, other_device: true, warnings: ["other_device"] });
    if (kind === "redacted") return Object.assign(base, { redacted: true, warnings: ["redacted"] });
    if (kind === "newer") return Object.assign(base, { fw_version: "v6.02p", version: 3, refused: true, warnings: ["newer"], parts: {} });
    if (kind === "v1") return Object.assign(base, { version: 1, parts: { settings: p.settings } });
    if (kind === "local_internal") return Object.assign(base, { name: "The copy on the internal flash", encrypted: true, parts: p });
    if (kind === "local_sd_other") return Object.assign(base, { name: "The copy on the SD card", created: "2026-10-04T18:02:00Z", device_id: BK_OTHER, encrypted: true, other_device: true, locked: !state.backupUnlocks, warnings: state.backupUnlocks ? ["other_device"] : ["key_missing"], parts: state.backupUnlocks ? p : {} });
    return base;
  };

  /* ---- firmware updates from the manifest (2026-10-18): /api/fw_update ----
     __mockPreset.fw picks the scene; an install animates a job (checking,
     downloading, verifying, rebooting) over about four seconds */
  const FW_INSTALLED = "6.1.0-alfa.1";
  const fwScene = () => (window.__mockPreset || {}).fw || "available";
  /* notes_url (2026-11-02): the page fetches the notes itself; the shim serves any
     notes path under the release server's tree (the dispatcher below) */
  const fwRelease = (version, date, summary, extra) => Object.assign({ version, date, summary,
    notes_url: "https://raw.githubusercontent.com/meatpiHQ/meatpi-devices/main/wican_pro/firmware/notes/" + version + ".md", size: 3791216 }, extra || {});
  state.fwJob = null; state.fwLast = null; state.fwChecks = 0; state.fwInstalls = []; state.fwAborts = 0;
  /* the probe reads what the page posted */
  window.__mockFw = () => ({ job: state.fwJob, checks: state.fwChecks, installs: state.fwInstalls, aborts: state.fwAborts });
  /* targets.dongle (2026-10-19): the relay's view of the ESPNetLink per scene */
  const DONGLE_FW = "v1.22-61-gcc81591";
  const fwDongle = (sc) => {
    if (sc === "dongle_absent") return { present: false, verdict: "not_present" };
    const d = { present: true, verdict: "up_to_date", reachable: sc !== "dongle_unreachable", transport: sc === "dongle_wifi" ? "wifi" : "usb",
      installed: { fw_version: DONGLE_FW, device_id: "206ef1894aa5", api_level: 9, release_known: false, dev_build: true },
      last_check: { ok: true, error: "" }, latest: null, available: false, installable: false, reason: "up_to_date", target_version: "",
      cellular_needed: sc === "cellular", last_result: state.fwDongleLast };
    if (sc === "dongle_unreachable") d.verdict = "unreachable";
    else if (sc === "dongle_usb_flash") { d.verdict = "needs_usb_flash"; d.installed.api_level = 6; d.latest = { version: "1.23.0-alfa.1", date: "2026-10-24", summary: "Updatable through a connected WiCAN PRO.", notes_url: "https://raw.githubusercontent.com/meatpiHQ/meatpi-devices/main/espnetlink/firmware/notes/1.23.0-alfa.1.md", size: 1912400 }; }
    else if (sc === "dongle_available" || sc === "dongle_wifi" || sc === "dongle_job" || sc === "cellular" || sc === "dongle_failed") {
      d.verdict = "update_available"; d.available = true; d.installable = true; d.reason = ""; d.target_version = "1.23.0-alfa.1";
      d.latest = { version: "1.23.0-alfa.1", date: "2026-10-24", summary: "First build with the version file; updatable through a connected WiCAN PRO.", notes_url: "https://raw.githubusercontent.com/meatpiHQ/meatpi-devices/main/espnetlink/firmware/notes/1.23.0-alfa.1.md", size: 1912400 };
      if (sc === "dongle_failed" && !state.fwDongleLast) d.last_result = state.fwDongleLast = { id: 8, from: DONGLE_FW, to: "1.23.0-alfa.1", state: "failed", error: "timeout_reboot", detail: "the dongle did not come back on the USB link", time: 1784400200, push_s: 24 };
    }
    return d;
  };
  state.fwDongleLast = null;
  const fwStatus = () => {
    const sc = fwScene();
    const base = { enabled: true, channel: sc === "step" ? "beta" : "alfa",
      cellular: { policy: "wifi_only", uplink: sc === "cellular" ? "espnetlink" : "wifi", is_cellular: sc === "cellular" },
      last_check: sc === "no_manifest" ? null : { time: 1784400000, ok: true, error: "", etag_hit: false, age_s: 7200 + state.fwChecks * 0, next_in_s: 79200, count: 3 + state.fwChecks },
      targets: { self: { installed: FW_INSTALLED, build: "v6.1.0p-alfa.1-3-gabc1234-dirty", release_known: sc !== "no_manifest", dev_build: false, installed_yanked: sc === "yanked",
        latest: null, available: false, installable: false, reason: "up_to_date", target: null,
        layout: { flashed_md5: "35c16cb5677477a27c662bd912582329", build_md5: "35c16cb5677477a27c662bd912582329" } },
        dongle: fwDongle(sc) },
      job: state.fwJob, last_result: state.fwLast,
      rollback: { pending_verify: false, running: "ota_0", previous: "ota_1", ota_state: "valid", bootloader_rollback: true, bootloader_version: 2 } };
    const self = base.targets.self;
    const offer = (ver, verdict, extra) => { self.latest = fwRelease(ver, "2026-10-24", "The device checks for and installs its own updates."); self.available = true; self.installable = verdict !== "serial" && verdict !== "unknown";
      self.reason = self.installable ? "" : (verdict === "serial" ? "layout_serial" : "layout_unknown"); self.target = Object.assign({ version: ver, step: false, verdict, wipes: [], layout_md5: "35c16cb5677477a27c662bd912582329" }, extra || {}); };
    if (sc === "up_to_date") { self.latest = fwRelease(FW_INSTALLED, "2026-10-20", "Sixth alfa of the v6 firmware."); }
    else if (sc === "available" || sc === "job" || sc === "cellular") offer("6.1.0-alfa.2", "none");
    else if (sc === "step") offer("6.1.0-beta.1", "none", { step: true });
    else if (sc === "wipe") offer("6.2.0-alfa.1", "wipe", { wipes: ["settings", "storage"], layout_md5: "0123456789abcdef0123456789abcdef" });
    else if (sc === "serial") offer("7.0.0-alfa.1", "serial");
    else if (sc === "rolled_back") { offer("6.1.0-alfa.2", "none"); if (!state.fwLast) state.fwLast = { id: 6, target: "self", from: FW_INSTALLED, to: "6.1.0-alfa.2", state: "rolled_back", by: "app", error: "", time: 1784400100 }; }
    else if (sc === "yanked") { self.yank_reason = "boot loop on units with a card inserted"; offer("6.1.0-alfa.0", "none"); }
    else if (sc === "no_manifest") { self.reason = "no_manifest"; }
    /* the stored release list address is plain http (2026-12-04): kept, not
       used; every check ends not_https and the reason says the same */
    else if (sc === "not_https") { self.reason = "not_https"; base.last_check = { time: 1784400000, ok: false, error: "not_https", etag_hit: false, age_s: 60, next_in_s: 1740, count: 1 }; }
    /* the update server's certificate was refused (2026-12-08: the dates
       are checked and the check says which "no" it was): the scene's name
       is the word, `cert_expired`, `cert_future`, `cert_name`,
       `cert_untrusted` or `cert` */
    else if (/^cert(_|$)/.test(sc)) { self.latest = fwRelease(FW_INSTALLED, "2026-10-20", "Sixth alfa of the v6 firmware.");
      base.last_check = { time: 1784400000, ok: false, error: sc, etag_hit: false, age_s: 60, next_in_s: 1740, count: 4 }; }
    /* a download refused for its signature (2026-12-04): the job ends failed
       with the code bad_signature and the session's sentence as its detail */
    else if (sc === "bad_signature") { offer("6.1.0-alfa.2", "none"); if (!state.fwJob) state.fwJob = { id: 9, active: false, target: "self", version: "6.1.0-alfa.2", state: "failed", received: 4440064, total: 4440064, pct: 100, attempt: 1, error: "bad_signature", detail: "this firmware's signature is not valid", elapsed_s: 41 }; }
    base.job = state.fwJob;          /* the scene may have set them above */
    base.last_result = state.fwLast;
    return base;
  };
  const fwStartDongleJob = (version) => {
    const total = 1912400;
    state.fwJob = { id: 8, active: true, target: "dongle", version, state: "checking", received: 0, total, pct: 0, attempt: 1, error: "", detail: "", elapsed_s: 0, transport: fwScene() === "dongle_wifi" ? "wifi" : "usb", backup: { sd: false } };
    /* paced for the card's 2 s poll: downloading at the 2 s poll, pushing at
       the 4 s poll, verified at the 8 s poll */
    const steps = [[500, () => { state.fwJob.state = "downloading"; state.fwJob.received = Math.floor(total * 0.5); state.fwJob.pct = 50; }],
      [2500, () => { state.fwJob.state = "pushing"; state.fwJob.received = Math.floor(total * 0.3); state.fwJob.pct = 30; }],
      [5500, () => { state.fwJob.state = "rebooting"; state.fwJob.received = total; state.fwJob.pct = 100; }],
      [6500, () => { state.fwJob.state = "pending_verify"; }],
      [7500, () => { state.fwJob.state = "verified"; state.fwJob.active = false; state.fwDongleLast = { id: 8, from: DONGLE_FW, to: version, state: "verified", error: "", detail: "", time: 1784400300, push_s: 21 }; }]];
    steps.forEach(([ms, fn]) => setTimeout(() => { if (state.fwJob && (state.fwJob.active || ms === 7500)) fn(); }, ms));
  };
  const fwStartJob = (version) => {
    const total = 3791216;
    state.fwJob = { id: 7, active: true, target: "self", version, state: "checking", received: 0, total, pct: 0, attempt: 1, error: "", detail: "", elapsed_s: 0, backup: { sd: fwScene() === "wipe" } };
    const steps = [[600, () => { state.fwJob.state = "downloading"; }], [1400, () => { state.fwJob.received = Math.floor(total * 0.4); state.fwJob.pct = 40; }],
      [2200, () => { state.fwJob.received = total; state.fwJob.pct = 100; state.fwJob.state = "verifying"; }], [3000, () => { state.fwJob.state = "rebooting"; }]];
    steps.forEach(([ms, fn]) => setTimeout(() => { if (state.fwJob && state.fwJob.active) fn(); }, ms));
  };
  const FW_NOTES = "# WiCAN PRO 6.1.0-alfa.2\n\n## Before you update\nUnits on this layout update in place.\n\n## New features\n- The device checks for and installs its own updates.\n- **Release notes** open here, fetched through the device.\n\n## Bug fixes\n- A `sha256` check before anything is activated (#973).\n\nMore at [meatpi-devices](https://github.com/meatpiHQ/meatpi-devices).\n";

  /* the SD slot (2026-10-25): GET /api/sdcard, the `sd` summary on /api/status,
     and the format that POST /api/sdcard/format starts (external_storage/HTTP_API.md) */
  const sdDoc = () => {
    const s = state.sd;
    const o = { present: s.state !== "absent", mounted: s.state === "mounted", state: s.state, reason: s.reason, card: s.card ? { ...s.card } : null, format: { ...s.format } };
    if (s.state === "mounted") o.fs = s.fs || { total: 15923707904, used: 327680 };
    return o;
  };
  const sdSummary = () => (state.sd.state === "absent" ? undefined
    : { state: state.sd.state, reason: state.sd.reason, name: state.sd.card ? state.sd.card.name : "", capacity_bytes: state.sd.card ? state.sd.card.capacity_bytes : 0, serial: state.sd.card ? state.sd.card.serial : "" });
  const sdStartFormat = () => {
    const s = state.sd, t0 = Date.now();
    s.state = "formatting"; s.format = { ...s.format, state: "running", error: "", took_ms: 0, age_s: 0 };
    setTimeout(() => {
      if (s.failfmt) { s.state = "unreadable"; s.reason = "unknown"; s.format = { ...s.format, state: "failed", error: "write error at sector 2048 (ESP_ERR_INVALID_RESPONSE)", took_ms: Date.now() - t0 }; return; }
      s.state = "mounted"; s.reason = ""; s.formatted = true;
      s.fs = { total: Math.round(s.card.capacity_bytes * 0.9979), used: 65536 };
      s.format = { ...s.format, state: "done", error: "", took_ms: Date.now() - t0 };
      state.sdMounted = true; state.backup.sd = true;
    }, state.sdFormatMs);
  };
  window.__mockSd = () => ({ sd: state.sd, posts: state.sdPosts });
  /* the current vehicle summary on the status poll (2026-10-26): the car the live
     tables belong to and whether its setup finished; a probe presets the store
     through __mockPreset.vehicles (a pending current car beside a set-up one
     puts the new-car bar up) */
  const vehicleSummary = () => {
    const cur = state.vehicles.vehicles.find((v) => v.key === state.vehicles.current);
    return cur ? { name: cur.name || ("Car " + String(cur.key).slice(-4)), key: cur.key, vin: cur.vin || "",
      pending: cur.pending_profile === true, cars: state.vehicles.vehicles.length } : undefined;
  };

  /* the image's signature (2026-12-04, item D1): __mockPreset.ota =
     {signing, developer, file}. `signing`: the firmware names a key and
     judges every upload. `developer`: the owner's developer mode (the
     fw_update setting, applied at boot). `file`: what the uploaded file
     carries, "trusted", "none", "unknown_key" or "damaged" (default none).
     Without the preset the mock is a firmware that checks nothing. */
  const otaPreset = () => (window.__mockPreset || {}).ota || {};
  const otaUnsignedOk = () => !otaPreset().signing || otaPreset().developer === true;
  state.otaUploads = [];
  const OTA_WHY = { none: "this firmware is not signed", unknown_key: "this firmware is not signed by MeatPi",
    damaged: "this firmware's signature is not valid" };

  const FIXED = {
    "/api/sdcard": () => J(sdDoc()),
    "/api/fw_update": () => J(fwStatus()),
    "/api/ota/status": () => J({ state: "idle", received: 0, total: 0, error: "", partition: "ota_1", project_name: "", version: "",
      source: "upload", signing: otaPreset().signing === true, unsigned_ok: otaUnsignedOk(),
      signature: otaPreset().signing ? (state.otaUploads.length ? state.otaUploads[state.otaUploads.length - 1] : "unchecked") : "" }),
    "/api/ota/upload": (full, method) => {
      if (method !== "POST") return J({ error: "method" }, 405);
      const file = otaPreset().file || "none";
      state.otaUploads.push(otaPreset().signing ? file : "");
      if (otaPreset().signing && file !== "trusted" && !otaUnsignedOk()) return J({ error: OTA_WHY[file], signature: file }, 403);
      return J({ ok: true, received: 4435968, partition: "ota_1", reboot: true });
    },
    "/api/status": () => J({
      usb: (window.__mockPreset || {}).usbStatus || undefined,
      sd: sdSummary(),
      vehicle: vehicleSummary(),
      bits: { awake: true, sleep: !!(state.sleepPending && state.sleepPending.cause === "request"), sta_connected: state.staConnected !== false, mqtt_connected: state.mqttConnected !== false, ble_connected: false, sdcard_mounted: state.sdMounted !== false, ble_enabled: false, sta_enabled: true, ap_enabled: true, autopid_enabled: true, home_mode: false, drive_mode: false, smartconnect: false, sta_ap_overlap: false, time_synced: true, vpn_enabled: true, wake_voltage_ok: !state.shortWake && !(state.sleepPending && state.sleepPending.cause !== "request"), eth_connected: false, autopid_idle: false, motion: false, sta_suspended: false, ap_suspended: false, ble_suspended: false },
      network_connected: true, uptime: "02:14:09", version: "v6.0.0-preview", partition: "ota_0",
      boot_count: 42, unexpected_resets: 1, device_id: "14c19f44e349",
      memory: { internal: { total: 274580, free: 71103, min_free: 63587, largest_block: 45056 }, psram: { total: 8272000, free: 7734508, min_free: 7524288 } }, /* no largest_block for PSRAM in the polled status (2026-10-03) */
      temp_c: 38.4,
      health: { log_errors: 0, log_warnings: 7, log_muted: 0,
        flash: { writes: 0, write_bytes: 0, erases: 0, erase_bytes: 0 },
        caps: { settings: { used: 34, cap: 40 }, cmdline: { used: 34, cap: 48 }, bridge_ep: { used: 14, cap: 24 } },
        faults: (S.__faults || (window.__mockPreset || {}).faults || [0]).length },
    }),
    /* __mockPreset.faults (2026-11-12): a probe's own fault list, for the
       System Monitor card and its info bubbles */
    "/api/faults": () => J({ faults: S.__faults || (S.__faults = (window.__mockPreset || {}).faults || [
      { code: "registry_headroom", detail: "bridge_tr at 3/4", count: 1,
        first_time: 1784400000, last_time: 1784400000 }]) }),
    /* the apps that hold an app token (2026-11-29, issue #1106): never a secret */
    "/api/auth/tokens": () => {
      state.appTokenLists++;
      if (state.appTokens === null) return J({ error: "mock: no such route" }, 404);
      return J({ auth_enabled: !!(S.http_server_manager && S.http_server_manager.values.auth_enabled), cap: 8, tokens: state.appTokens });
    },
    /* the security log (2026-12-04): read only, as security_log_http.c
       answers: the three classes newest first (data since 2026-12-05),
       ?class= one of them, ?limit= the newest N, the counts always of
       everything the device holds */
    "/api/security/log": (full, method) => {
      if (state.securityLog === null) return J({ error: "mock: no such route" }, 404);
      if (method !== "GET") return J({ error: "method not allowed" }, 405);
      const query = (full || "").split("?")[1] || "", q = new URLSearchParams(query);
      state.securityLogReads.push(query);
      const cls = q.get("class"), lim = parseInt(q.get("limit") || "0", 10);
      if (cls !== null && cls !== "access" && cls !== "change" && cls !== "data") return J({ error: "class is access, change or data" }, 400);
      const all = state.securityLog;
      let ev = cls ? all.filter((e) => e.class === cls) : all.slice();
      if (lim > 0) ev = ev.slice(0, lim);
      return J({ capacity: 128, clock_set: true, now: Math.floor(Date.now() / 1000), uptime_s: 3600,
        boot: all.reduce((m, e) => Math.max(m, e.boot), 1), next_seq: all.reduce((m, e) => Math.max(m, e.seq), 0) + 1,
        dropped: 0, write_fails: 0, bad_records: 0, loaded: true,
        /* who asks, as a record of his would name him (2026-12-05); null = a firmware that does not say it */
        ...(state.securityLogYou === null ? {} : { you: state.securityLogYou }),
        counts: { access: all.filter((e) => e.class === "access").length, change: all.filter((e) => e.class === "change").length,
          data: all.filter((e) => e.class === "data").length }, events: ev });
    },
    "/api/wifi/try": (path, method, body) => {
      if (method === "POST") {
        const b = body || {};   /* handle() parsed it already */
        if (!b.ssid || b.ssid.length > 32 || (b.password && (b.password.length < 8 || b.password.length > 63))) return J({ error: "need ssid (1..32) and password (8..63)" }, 400);
        if (state.tryMode === "ap") return J({ error: "the station is off: the test needs Access point + Station" }, 409);
        if (state.trial && state.trial.state === "running" && Date.now() < state.trial.t0 + state.tryDelayMs) return J({ error: "a test is already running" }, 409);
        state.tryPosts++;
        /* `channel` (2026-10-08): the scan row's, 0 for a name typed by hand; the probe reads it back */
        state.trial = { state: "running", ssid: b.ssid, password: b.password || "", channel: b.channel || 0, t0: Date.now(), result: state.tryResult };
        return J({ state: "running", ssid: b.ssid, result: "none", reason: 0, took_ms: 0, age_s: 0 }, 202);
      }
      const t = state.trial;
      if (!t) return J({ state: "idle", ssid: "", result: "none", reason: 0, took_ms: 0, age_s: 0 });
      if (Date.now() < t.t0 + state.tryDelayMs) return J({ state: "running", ssid: t.ssid, result: "none", reason: 0, took_ms: 0, age_s: 0 });
      const reasons = { password: 204, not_found: 201, refused: 203, no_ip: 0, timeout: 0, connected: 0 };
      const o = { state: "done", ssid: t.ssid, result: t.result, reason: reasons[t.result] || 0, took_ms: t.result === "connected" ? 4200 : t.result === "timeout" ? 20000 : 6100, age_s: Math.floor((Date.now() - t.t0 - state.tryDelayMs) / 1000) };
      if (t.result === "connected") { o.ip = "10.42.0.62"; o.rssi = -58; o.channel = 6; }
      if (t.result === "no_ip") { o.channel = 6; o.took_ms = 10000; }
      return J(o);
    },
    "/api/wifi/status": () => J({ enabled: true, sta_connected: state.staConnected !== false, ssid: state.staConnected !== false ? "HomeWiFi" : "", ip: state.staConnected !== false ? "10.42.0.62" : "", ap_started: true, ap_default_password: state.apDefaultPassword === true, clients: 0, ap_ip: "192.168.0.10", dns: ["10.42.0.1", "1.1.1.1"],
      sta_attempt: { ssid: "HomeWiFi", reason: 204, fail_count: 3, deprioritised: true } }),
    /* the ABRP coverage of the live snapshot (2026-10-13): which Iternio fields the
       parameter names provide, which planning fields are missing and the name that
       would fill each; the rate guard's constants */
    "/api/destinations/abrp": () => J({ present: ["elevation", "heading", "lat", "lon", "speed", "utc"],
      missing: [{ field: "soc", parameter: "SOC" }, { field: "power", parameter: "HV_W" }, { field: "is_charging", parameter: "CHARGING" },
        { field: "is_dcfc", parameter: "CHARGING_DC" }, { field: "is_parked", parameter: "PARK_BRAKE" }], period_floor_s: 5, request_gap_ms: 2500 }),
    /* `ssid`, `networks`, `on_network`, `skipped_network` since 2026-11-08 (Active on): the mock's station is on HomeWiFi */
    /* `car_online`, `only_car_online`, `only_on_change`, `skipped_car_silent`, `skipped_unchanged` since 2026-12-14
       (when to send): the mock's car answers unless a probe presets carOnline false */
    "/api/destinations": () => J({ enabled: S.data_destinations.values.enabled !== false, running: true, network: true, mqtt: true, car_online: (window.__mockPreset || {}).carOnline !== false, ssid: "HomeWiFi", abrp_pacer: { gap_ms: 2500, waits: 12, waited_ms: 7400, last_request_age_s: 3 },
      destinations: (S.data_destinations.values.destinations || []).map((d, i) => ({ name: d.name, type: d.type, enabled: d.enabled !== false, url: d.url, period_s: d.period_s, auth: d.auth,
        networks: d.networks || "", on_network: !d.networks || String(d.networks).split(",").map((s) => s.trim()).includes("HomeWiFi"),
        skipped_network: (!d.networks || String(d.networks).split(",").map((s) => s.trim()).includes("HomeWiFi")) ? 0 : 9,
        only_car_online: !!d.only_car_online, only_on_change: !!d.only_on_change, skipped_car_silent: d.only_car_online ? 268 : 0, skipped_unchanged: d.only_on_change ? 41 : 0, keep_open: !!d.keep_open,
        has_token: i === 1, has_api_key: false, cert_set: d.cert_set, success: i === 0 ? 412 : 0, fail: i === 1 ? 3 : 0, skipped_offline: 0, consecutive_failures: i === 1 ? 3 : 0,
        backoff_s: i === 1 ? 10 : 0, next_in_s: 4, last_status: i === 1 ? 503 : (i === 0 ? 0 : 0), last_error: i === 1 ? "http=503" : "", last_error_time: i === 1 ? new Date().toISOString() : "",
        last_ok_time: i === 0 ? new Date().toISOString() : "", full_sent: i === 1 })) }),
    "/api/webhook": () => J({ url: state.webhookUrl !== undefined ? state.webhookUrl : S.ha_webhooks.values.url, enabled: true, interval: 15, manual_override: false, data_mode: "changed", gzip: false, keep_open: S.ha_webhooks.values.keep_open !== false, connection: { open: true, opened: 2, reused: 510, resent: 1 },
      /* Active on (2026-11-08): the station is on HomeWiFi */
      networks: S.ha_webhooks.values.networks || "", on_network: !S.ha_webhooks.values.networks || String(S.ha_webhooks.values.networks).split(",").map((s) => s.trim()).includes("HomeWiFi"),
      status: "ok", last_post: new Date().toISOString(), retries: 0, success_count: 512, fail_count: 3, last_error: "", last_error_time: "",
      /* why the last push's addresses failed (2026-11-22): none here; a probe presets a failing unit through
         __mockPreset.webhook, which lies over the whole answer (so it can drop `failures` too, an older unit) */
      failures: [], ...((window.__mockPreset || {}).webhook || {}) }),
    /* `network` + `paused` since 2026-10-11 (issue #976); a probe presets the state through __mockPreset.vpn */
    "/api/vpn": () => J({ state: "connected", type: "wireguard", endpoint: "vpn.example.com:51820", network: "HomeWiFi", paused: false, routes: ["10.66.0.0/24"], ts_ip: "", ts_peers: 0, derp: false, reason: "", connects: 1, failures: 0, uptime_s: 8040, ...((window.__mockPreset || {}).vpn || {}) }),
    "/api/usb": () => J(usbScene() ? usbScene().usb : { enabled: true, device_present: true, host_active: true, eth_connected: true, driver: "cdc_ncm", ip: "192.168.7.2", attaches: 1 }),
    /* espnetlink_link: paired steady state by default; state.espnlBlocked
       flips to the fresh-device hold (factory AP password, 2026-09-07);
       state.espnlUnsupported to the stale-dongle-firmware case (bench
       2026-09-08: a July build, api 6, 404 on the WiFi-modem routes) */
    "/api/espnetlink": () => J(usbScene() ? usbScene().nl : state.espnlUnsupported
      ? { enabled: true, mode: "usb_rndis", auto_pair: true, paired: false, ssid: "", device_id: "206ef1894a5d", uplink: "espnetlink_usb", on_link: true, host: "192.168.7.1",
          pair_blocked_factory_pw: false, last_error: "the dongle firmware cannot select the USB class (no usb_dev_ethernet settings): it stays on CDC-NCM. Update the dongle firmware",
          dongle_fw: "v1.22-41-gf0e8804-dirty", dongle_api: 6, dongle_api_min: 7, health_unsupported: true,
          usb: { attached: true, pair_state: "unsupported", cuts: 0, vbus_cycles: 0, errors: 1 }, gps: { valid: true, age_ms: 900, satellites: 13 }, dongle: { valid: false }, polls: 30, failures: 0, link_ups: 1 }
      : state.espnlBlocked
      ? { enabled: true, mode: "wifi_modem", auto_pair: true, paired: false, ssid: "", device_id: "206ef1894a5d", uplink: "none", on_link: false, host: "",
          pair_blocked_factory_pw: true, last_error: "the access point still has the factory password: set a new one (8 to 63 characters)",
          dongle_fw: "v1.22-41-gf2f6aa2", dongle_api: 7, dongle_api_min: 7, health_unsupported: false,
          usb: { attached: true, pair_state: "hold", cuts: 0, vbus_cycles: 0, errors: 0 }, gps: { valid: false, age_ms: 0 }, dongle: { valid: false }, polls: 0, failures: 0, link_ups: 0 }
      : { enabled: true, mode: "wifi_modem", auto_pair: true, paired: true, ssid: "ESPNetLink_894A5D", device_id: "206ef1894a5d", uplink: "espnetlink", on_link: true, host: "192.168.80.1",
          pair_blocked_factory_pw: false, last_error: "",
          dongle_fw: "v1.22-41-gf2f6aa2", dongle_api: 7, dongle_api_min: 7, health_unsupported: false,
          usb: { attached: false, pair_state: "idle", cuts: 0, vbus_cycles: 0, errors: 0 }, gps: { valid: true, age_ms: 1200, satellites: 7 },
          dongle: { valid: true, lte_connected: true, rssi_dbm: -59, operator: "ALDI Mobile", network_type: "eMTC", gps_fix: true, usb_data: false }, polls: 42, failures: 0, link_ups: 1 }),
    "/api/usb/acm": () => J(usbScene() ? usbScene().acm : { connected: true, reading: true, mode: "console", nmea_sentences: 0, gps: true, console: true }),
    "/api/gps": () => J(usbScene() ? usbScene().gps : { valid: true, latitude: -25.344400, longitude: 131.036900, accuracy: 6, altitude: 88.8, speed: 1.0, heading: 270.5, satellites: 7, age_ms: 1200 }),
    "/api/battery": () => J({ voltage: state.batteryV }),
    /* the native CAN bus (state.canEnabled=false: a fresh device, bus off) */
    /* 2026-10-03: the node listens before it talks; state.canLink (a probe's
       window.__mockPreset.can, or set later) overrides the link fields */
    "/api/can": () => J({ enabled: state.canEnabled !== false, running: state.canEnabled !== false, silent: false, baud_auto: false, baud_kbps: 500, baud_detected: 500, state: state.canEnabled === false ? "stopped" : "running", listen_only: state.canEnabled === false, verified: state.canEnabled !== false, tx: 1543, rx: 89231, tx_errors: 0, rx_errors: 0, arb_lost: 0, bus_errors: state.busErrors || 0, rx_missed: 0, dispatch_drops: 0, rx_bad: 0, rx_deaf: 0, tx_refused: 0, link_switches: 0, link_demotions: 0, bus_off: 0, recoveries: 0,
      err: { stuff: 0, form: 0, bit: 0, ack: 0, other: 0 }, probe: { result: "none", baud_kbps: 0, frames: 0, age_ms: 0 },
      subscribers: [{ idx: 0, name: "bridge", drops: 0 }, { idx: 1, name: "logger", drops: 0 }], subscribers_max: 16, ...(state.canLink || {}) }),
    /* the OBD chip and the CAN self-test (issue #1023, 2026-10-28): the
       System > Maintenance cards from web/diag.js. A probe sets
       window.__mockPreset.diag = {down:true} for a chip that did not come up,
       {chip22:true} for a chip left on V2.3.22 (the update offer),
       {damaged:true} for a chip whose stored identity is damaged (issue
       #1023, 2026-11-12: fw.chip reads the device's words, fw.damaged true),
       {updating:true} for an update in progress; the wire tools and the
       self-test answer from state.diagProbe / state.diagSelftest, set by
       their POSTs. fw.chip keeps the chip's own words (MIC3624 V2.3.24):
       the page names the version alone (Ali, 2026-11-01) */
    "/api/obd_chip": () => { const d = (window.__mockPreset && window.__mockPreset.diag) || {}; const down = !!d.down;
      /* the update job (2026-11-08, the Quick Setup prompt): a POST starts a
         stream of 3557 records over diag.updateMs (3000 by default), then the
         chip is away for a second (its fresh bring-up) and reads the packaged
         version; diag.updateFail = "ESP_ERR_TIMEOUT" ends the stream at record
         1248 with that error and the chip stays on V2.3.22. Since
         2026-11-21 `fw.power_on` (this start began with the power coming
         on: true unless diag.noPowerOn), and the update route refuses with
         409 + power_cycle in any other start */
      const job = state.diagJob; const el = job ? Date.now() - job.t0 : -1; const ms = typeof d.updateMs === "number" ? d.updateMs : 3000;
      const streaming = !!job && el < ms; const restarting = !!job && !d.updateFail && el >= ms && el < ms + 1000; const lifted = !!job && !d.updateFail && el >= ms;
      const chip22 = !!d.chip22 && !lifted;
      return J({ ready: !down && !restarting, claim: streaming ? "exclusive" : "none", client_idle_ms: 4294967295, baud: down ? 0 : 2000000,
        eeprom_guard: { rewrites: 0, blocked: 0, protocol_saves: 0, memory_off: 1, app_resets: 0, hidden_bytes: 0, pp_restores: 0, memory_refused: 0, requests_held: 0, switch_owed: false, protocol_kept: 0, stored_protocol: "6" },
        uart: { rx_bytes: 18, rx_chunks: 1, rx_max_chunk: 18, rx_overflows: 0, rx_buffered: down ? 34 : 0, tx_bytes: 212 },
        fw: { builtin: "V2.3.24", current: "V2.3.22, V2.3.24", chip: down ? "" : d.damaged ? "ERR (stored identity damaged)" : (chip22 ? "MIC3624 V2.3.22" : "MIC3624 V2.3.24"),
          outdated: !down && chip22 && !d.damaged, damaged: !down && !!d.damaged, power_on: !d.noPowerOn,
          /* a chip that is down never answered the start-up's version
             question: nothing written, `no_answer` (2026-11-21) */
          update: down ? { running: false, lines: 0, total: 3557, source: "builtin V2.3.24", done: true, last: "ESP_ERR_TIMEOUT", no_answer: true }
                : streaming ? { running: true, lines: Math.round(3557 * el / ms), total: 3557, source: "builtin V2.3.24", done: false, last: "" }
                : (job && d.updateFail) ? { running: false, lines: 1248, total: 3557, source: "builtin V2.3.24", done: true, last: d.updateFail }
                : d.updating ? { running: true, lines: 1500, total: 3557, source: "builtin V2.3.24", done: false, last: "" }
                             : { running: false, lines: 3557, total: 3557, source: "builtin V2.3.24", done: true, last: "ESP_OK" } },
        bringup: { wire: down ? [{ baud: 2000000, bytes: 0, prompt: false, hex: "" }, { baud: 115200, bytes: 2, prompt: false, hex: "FC 00" }] : [] },
        reset: { pulses: down ? 1 : 0, refused: 0, wake_ms: down ? 1000 : 302, wake_ready: !down, wake_pulsed: down },
        subscribers: [{ idx: 0, name: "bridge", dropped: 0, queued: 0, depth: 64 }] }); },
    "/api/obd_chip/probe": () => J(state.diagProbe || { running: false, done: false, kind: "probe", baud: 0, seconds: 0, err: "", auto: { edges: 0, measured: 0, detected: 0 }, lines: [], raw: { baud: 0, total: 0, prompt: false, text: "", hex: "" } }),
    "/api/obd_chip/report": () => { const d = (window.__mockPreset && window.__mockPreset.diag) || {}; if (d.down) return J({ error: "the chip is not up or an update runs" }, 409);
      return J({ items: [
        { cmd: "ATI", what: "chip", err: "", resp: "ELM327 v2.3" }, { cmd: "AT@1", what: "device description", err: "", resp: "OBDII to RS232 Interpreter" },
        { cmd: "AT@2", what: "device identifier", err: "", resp: "?" }, { cmd: "VTVERS", what: "firmware", err: "", resp: "MIC3624 V2.3.24" },
        { cmd: "ATRV", what: "voltage at the chip", err: "", resp: "13.4V" }, { cmd: "ATDPN", what: "protocol number", err: "", resp: "A6" },
        { cmd: "ATDP", what: "protocol", err: "", resp: "AUTO, ISO 15765-4 (CAN 11/500)" }, { cmd: "ATCS", what: "CAN status counts", err: "", resp: "T:00 R:00 F:00" },
        { cmd: "ATPPS", what: "programmable parameters (EEPROM)", err: "", resp: "00:FF F  01:FF F  02:FF F  03:32 F\n04:01 F  05:FF F  06:F1 F  07:09 F\n0C:68 F  0D:0D F  0E:7A N  0F:95 N\n10:0D F  11:00 F  12:FF F  13:32 F" },
        { cmd: "STSLCS", what: "sleep and wake configuration", err: "", resp: "CTRL MODE: NATIVE\nPWR_CTRL: LOW (3.3V)\nUART_SLEEP: OFF, 1200 s\nUART_WAKE: ON, 0-30000 us\nEXT_INPUT: LOW\nEXT_SLEEP: OFF, LOW FOR 3000 ms\nEXT_WAKE: OFF, HIGH FOR 2000 ms\nVL_SLEEP: OFF, <13.20V FOR 150 s\nVL_WAKE: OFF, >13.50V FOR 1 s\nVCHG_WAKE: OFF, 0.20V IN 1000 ms" },
        { cmd: "VTPPSWS", what: "power pin switch", err: "", resp: "10" } ] }); },
    "/api/can/selftest": () => J(state.diagSelftest || { running: false, done: false, pass: false, verdict: "", refusal: "", bus: { baud_kbps: 0, live: false }, esp_heard: false, reply: "none", rpm: -1, took_ms: 0, steps: [], lines: [] }),
    "/api/bridges": () => J({ bridges: ((S.bridge_manager && S.bridge_manager.values.bridges) || []).map((b) => ({ ...b, up: b.enabled !== false, stats: { a2b_chunks: 0, b2a_chunks: 0, a2b_bytes: 0, b2a_bytes: 0, send_errors: 0, codec_errors: 0 } })) }),
    /* 2026-10-16: `bridge` = the enabled bridge on the server / channel, null when nothing uses it */
    /* GET /api/ble (2026-12-04, item A7): whether the stored passkey is the factory one (the settings serve it as
       null) and the pairing guard. A probe sets window.__mockBle = { pair_failed, pair_wait_s }.
       The pairing window (2026-12-05): closed until POST /api/ble/pairing {"open":true}, then open for the stored
       pairing_window_min (0, or bonding off: open with no end). A probe sets __mockBle.pairing = { open, left_s }
       for the state as found, __mockBle.window_s for another length, __mockBle.no_window for a firmware
       without the window; __mockState.blePairing lists the POSTs */
    "/api/ble": () => { const b = (S.ble_manager && S.ble_manager.values) || {}; const g = window.__mockBle || {};
      const p = blePairing(b, g); const left = p.open && p.until ? Math.max(0, Math.round((p.until - Date.now()) / 1000)) : 0;
      const open = p.open && (!p.until || left > 0);
      return J({ enabled: !!b.enabled, connected: false, secured: false, pairing_enabled: g.no_window ? true : open,
        ...(g.no_window ? {} : { pairing_left_s: left, pairing_window_s: bleWindow(b, g) }), max_payload: 20,
        passkey_factory: b.passkey === undefined || b.passkey === 123456, pair_failed: g.pair_failed || 0, pair_wait_s: g.pair_wait_s || 0 }); },
    "/api/ble/pairing": (full, method, body) => { if (method !== "POST") return J({ error: "POST only" }, 405);
      const b = (S.ble_manager && S.ble_manager.values) || {}; const g = window.__mockBle || {};
      let o = {}; try { o = typeof body === "string" ? JSON.parse(body) : (body || {}); } catch (_) { o = {}; }
      if (typeof o.open !== "boolean") return J({ error: "open: true or false" }, 400);
      state.blePairing = [...(state.blePairing || []), o.open];
      if (o.open && !b.enabled) return J({ error: "Bluetooth is off" }, 409);
      const win = bleWindow(b, g);
      state.blePairingNow = o.open ? { open: true, until: win ? Date.now() + win * 1000 : 0 } : { open: false, until: 0 };
      return J({ ok: true, pairing_enabled: o.open, pairing_left_s: o.open ? win : 0 }); },
    "/api/ble/pairing/reset": (full, method) => { if (method !== "POST") return J({ error: "POST only" }, 405);
      const g = window.__mockBle || {}; const n = g.pair_failed || 0;
      window.__mockBle = { ...g, pair_failed: 0, pair_wait_s: 0 }; state.blePairResets = (state.blePairResets || 0) + 1; return J({ ok: true, forgotten: n }); },
    "/api/sockets": () => { const br = (S.bridge_manager && S.bridge_manager.values.bridges) || []; const on = (n) => { const b = br.find((x) => x.enabled !== false && (x.a === n || x.b === n)); return b ? b.name : null; };
      return J({ servers: ((S.socket_manager && S.socket_manager.values.servers) || []).map((s) => ({ ...s, up: true, bridge: on(s.name), stats: { clients: 0, bytes_in: 0, bytes_out: 0, rx_drops: 0, tx_drops: 0, reconnects: 1, refused: 0,
        /* turned away because they were not on the unit's own access point or USB link while the server's
           allow_lan is off (2026-12-04); a probe sets window.__mockRefusedLan = { <server name>: n } */
        refused_lan: (window.__mockRefusedLan || {})[s.name] || 0 } })) }); },
    "/api/ws": () => { const br = (S.bridge_manager && S.bridge_manager.values.bridges) || []; const on = (n) => { const b = br.find((x) => x.enabled !== false && (x.a === n || x.b === n)); return b ? b.name : null; };
      return J({ channels: ((S.websocket_manager && S.websocket_manager.values.channels) || []).map((c) => ({ ...c, up: c.enabled !== false, bridge: on(c.name), stats: { clients: 0, frames_in: 0, frames_out: 0, bytes_in: 0, bytes_out: 0, rx_drops: 0, tx_drops: 0, refused: 0 } })) }); },
    "/api/autopid": () => { state.polls += state.groupOn ? 4 : 0; const nowUs = Date.now() * 1000; return J({
      /* a probe's own groups with their gates (2026-12-03, probe_groups.mjs) */
      groups: (window.__mockPreset || {}).groupsLive || [{ name: "default", enabled: state.groupOn, period_ms: 1000 }],
      params: Object.entries(state.dash).map(([name, value]) => ({
        name, value: value + (Math.random() - 0.5) * (name === "RPM" ? 40 : 2),
        unit: { RPM: "rpm", Speed: "km/h", Coolant: "°C", SOC_BMS: "%" }[name] || "",
        ts_us: nowUs - (name === "SOC_BMS" ? 45e6 : 800e3),   /* SOC_BMS deliberately stale */
      })).concat([{ name: "gps_speed", unit: "km/h", value: 61.6, ts_us: nowUs - 1.2e6, external: true }]),
      stats: { running: state.groupOn && !state.busGuard, paused_voltage: false, paused_bus: !!state.busGuard, paused_diag: false, polls_ok: state.polls, polls_failed: 2, pids: 4, filters: 1,
        passive_ok: 0, passive_failed: 0, passive_published: 0, passive_requested: 0, passive_refused: 0, j1939_listening: j1939Listening() || j1939Active(), j1939_active: j1939Active(),
        period_floor_ms: 50, sub_floor_pids: 0, now_us: nowUs,
        /* the buses the rows ask on (2026-11-11): state.buses = what a probe wants to see, e.g. a resting bus */
        buses: state.buses || { now: "obd", changes: 0, obd: { ok: state.polls, failed: 0 },
          ms: { ok: 0, failed: 0, parks: 0, parked: false, retry_s: 0 }, sw: { ok: 0, failed: 0, parks: 0, parked: false, retry_s: 0 },
          ch: { ok: 0, failed: 0, parks: 0, parked: false, retry_s: 0 } },
        /* a type init with a word the OBD chip stores: not sent, its PIDs on the car's OBD protocol wait (2026-11-11) */
        held: state.held || HELD_AT_BOOT },
      /* the bus guard (2026-10-03): state.busGuard = a parked poller's reason */
      bus_guard: state.busGuard
        ? { bus: "live", bus_kbps: 250, verdict: "park", parked: true, reason: state.busGuard }
        : state.busRefused
          ? { bus: "live", bus_kbps: 250, verdict: "allow", parked: false, reason: "vehicle bus live at 250 kbit/s",
              refused: 12, refused_reason: state.busRefused.reason, refused_ms: state.busRefused.ms }
          : { bus: "silent", bus_kbps: 0, verdict: "allow", parked: false, reason: "vehicle bus silent", refused: 0 },
    }); },
    /* the registry as the firmware serves it (2026-09-17): keys per event, params_schema + undoable per action, value prefixes */
    "/api/events/sources": () => J([
      { event: "timer.tick", description: "settings-defined periodic timers", keys: [{ key: "timer", type: "string" }] },
      { event: "autopid.param", description: "a parameter changed", keys: [{ key: "param", type: "string" }, { key: "value", type: "number" }, { key: "unit", type: "string" }, { key: "group", type: "string" }] },
      { event: "autopid.pid_failed", description: "a poll failed", keys: [{ key: "pid", type: "string" }, { key: "streak", type: "integer" }] },
      { event: "autopid.dtc", description: "a NEW trouble code appeared", keys: [{ key: "code", type: "string" }, { key: "status", type: "string" }, { key: "mil", type: "boolean" }] },
      { event: "wifi.sta", description: "the STA link came up (connected=true, ssid) or dropped", keys: [{ key: "connected", type: "boolean" }, { key: "ssid", type: "string" }] },
      { event: "imu.bump", description: "Bump/impact detected", keys: [{ key: "axes", type: "integer" }, { key: "g", type: "number" }] },
      { event: "imu.motion", description: "Motion state changed", keys: [{ key: "state", type: "string" }] },
      { event: "battery.threshold", description: "Voltage crossed a watch threshold", keys: [{ key: "edge", type: "string" }, { key: "volts", type: "number" }] },
      { event: "battery.low", description: "the battery stayed under the warning level of Power Saving", keys: [{ key: "volts", type: "number" }, { key: "level", type: "number" }] },
      { event: "battery.protect", description: "the battery protection acted", keys: [{ key: "volts", type: "number" }] },
      { event: "status.bit", description: "A device status bit changed", keys: [{ key: "bit", type: "string" }, { key: "set", type: "boolean" }] },
      { event: "mqtt.rx", description: "an MQTT message arrived", keys: [{ key: "topic", type: "string" }, { key: "payload", type: "string" }] },
      { event: "vpn.state", description: "VPN tunnel state changed; paused while the station is on a network marked Pause VPN", keys: [{ key: "connected", type: "string" }, { key: "paused", type: "string" }, { key: "network", type: "string" }] },
    ]),
    "/api/events/actions": () => J([
      { name: "log.note", params_schema: { type: "object", properties: { message: { type: "string" } } }, undoable: false, asleep: "local" },
      { name: "mqtt.publish", params_schema: { type: "object", properties: { topic: { type: "string" }, payload: { type: "string" }, qos: { type: "integer" }, retain: { type: "boolean" } } }, undoable: false, asleep: "net" },
      { name: "http.post", params_schema: { type: "object", properties: { url: { type: "string" }, body: { type: "string" } } }, undoable: false, asleep: "net" },
      { name: "autopid.group", params_schema: { type: "object", properties: { group: { type: "string" }, enabled: { type: "boolean" }, period_ms: { type: "integer", minimum: 0 } }, required: ["group", "enabled"] }, undoable: true, asleep: "no" },
      { name: "led.indicate", params_schema: { type: "object", properties: { r: { type: "integer" }, g: { type: "integer" }, b: { type: "integer" }, mode: { type: "string", enum: ["solid", "off", "blink_slow", "blink_fast"] } } }, undoable: true },
      { name: "led.clear", params_schema: { type: "object", properties: {} }, undoable: false },
      { name: "script.run", params_schema: { type: "object", properties: { name: { type: "string" } } }, undoable: false, asleep: "car" },
      { name: "obd.request", params_schema: { type: "object", properties: { cmd: { type: "string" } } }, undoable: false, asleep: "car" },
      { name: "can.send", params_schema: { type: "object", properties: { bus: { type: "string", enum: ["obd", "can", "ms", "sw", "ch"] }, id: { type: "string" }, data: { type: "string" }, ext: { type: "boolean" }, wake: { type: "boolean" }, bus_kbps: { type: "number" } }, required: ["bus"] }, undoable: false },
      { name: "autopid.dtc_scan", params_schema: { type: "object", properties: {} }, undoable: false },
      { name: "logger.gate", params_schema: { type: "object", properties: { enabled: { type: "boolean" }, reason: { type: "string" } } }, undoable: false },
    ]),
    /* the status providers and the LED (2026-12-15): window.__mockLed = {ready:{id:bool}, led:{...GET /api/led}} */
    "/api/events/status": () => { const L = window.__mockLed || {}; const r = L.ready || { wifi: true, vpn: false, usb: false, gps_fix: false, radio: false };
      return J([["wifi", "Wi-Fi connected"], ["vpn", "VPN connected"], ["usb", "USB device connected"], ["gps_fix", "GPS position available"], ["radio", "Radio ready"]]
        .map(([id, label]) => ({ id, label, ready: !!r[id] }))); },
    "/api/led": () => { const L = window.__mockLed || {};
      return J(L.led || { priority: "status", mode: "blink_slow", r: 255, g: 100, b: 0, brightness: 100, status: { enabled: true, row: 1, name: "Wi-Fi, no VPN", error_rows: [] } }); },
    "/api/led/try": (full, method, body) => { if (method !== "POST") return J({ error: "POST only" }, 405);
      let o = {}; try { o = typeof body === "string" ? JSON.parse(body) : (body || {}); } catch (_) { o = {}; }
      state.ledTries = [...(state.ledTries || []), o];
      if (!(o.seconds >= 1 && o.seconds <= 10)) return J({ error: "seconds must be 1..10" }, 400);
      return J({ ok: true, seconds: o.seconds }); },
    "/api/events/values": () => J(["autopid.data", "autopid.", "battery.voltage", "time.iso", "time.epoch", "wifi.ssid", "wifi.connected"]),
    "/api/events/rules": () => J(((S.event_manager && S.event_manager.values.rules) || []).map((r, i) => ({ name: r.name, enabled: r.enabled !== false, undo: !!r.undo, active: false, fired: i === 0 ? 3 : 0, last_fired_age_s: i === 0 ? 120 : -1, undo_in_s: -1,
      ...(((window.__mockPreset || {}).rulesRuntime || {})[r.name] || {}) }))),
    "/api/autopid/dtc": () => J(dtcDoc()),
    /* the code databases (a probe's own list: preset `dtcDb`, 2026-12-11) */
    "/api/autopid/dtc/db": () => J((window.__mockPreset || {}).dtcDb || { dbs: [], max: 8, sd: false }),
    /* DBC files + signals for the CAN Monitor's decode panel (state.dbcs / state.dbcSignals) */
    "/api/autopid/dbc": () => J({ dbcs: state.dbcs || [], max: 4 }),
    "/api/autopid/dbc/signals": (full) => { const q = new URLSearchParams((full || "").split("?")[1] || ""); const db = q.get("db");
      const items = (state.dbcSignals || []).filter((s) => !db || s.db === db); return J({ total: items.length, items }); },
    "/api/logger": () => J({ enabled: !!state.loggerRunning, running: !!state.loggerRunning, paused: false, storage_ok: false,
      format: (S.data_logger && S.data_logger.values && S.data_logger.values.format) || "sqlite",
      autopid_log: (S.data_logger && S.data_logger.values && S.data_logger.values.autopid_log) || "off",
      file: state.loggerFile, file_rows: 0, files: state.loggerFiles || 0, queued: 0,
      written: 0, dropped: 0, errors: 0, rotations: 0,
      /* what GET /api/logger/export served (store and forward, 2026-11-06) */
      export: state.loggerExport || { reads: 0, rows: 0, bytes: 0, age_s: -1, cursor: "" },
      can: { enabled: false, file: "", file_rows: 0, files: 0, queued: 0, frames_written: 0, frames_dropped: 0, rotations: 0 },
      salvaged: state.loggerSalvaged || 0, corrupt: state.loggerCorrupt || 0,
      clock: state.clockUnset ? { valid: false, source: "none", steps_this_boot: 0, rotations_by_clock: 0, journal_bytes: 0, journal: "/sd/logs/clock.jsonl" }
        : { valid: true, source: "sntp", steps_this_boot: 2, rotations_by_clock: 2, journal_bytes: 612, journal: "/sd/logs/clock.jsonl" },
      dir: "/sd/logs" }),
    "/api/fs/info": (full) => (/path=\/data/.test(full || "") ? J({ total: 6029312, used: 1060864 })
      /* the bench's 16 GB card as the firmware reports it since 2026-10-11 (issue #982: 3038806016 before, the 32-bit wrap);
         a card just formatted (2026-10-25) reports its own size, nearly empty */
      : !state.sdMounted ? J({ error: "backend unavailable" }, 503) : state.sd.fs ? J(state.sd.fs) : J({ total: 15923707904, used: 327680 })),
    /* the clock's history (2026-10-13): `clock` = who set it and the newest step; __mockPreset.clockUnset = a boot without a clock */
    "/api/rtc": () => state.clockUnset
      ? J({ time: "1970-01-01T00:02:11Z", valid: false, rtc: null, sntp: { enabled: true, server: "pool.ntp.org", last_sync: null },
            clock: { source: "none", generation: 0, steps_this_boot: 0, last_step: null } })
      : J({ time: new Date().toISOString(), valid: true, rtc: null, sntp: { enabled: true, server: "pool.ntp.org", last_sync: null },
            clock: { source: "sntp", generation: 2, steps_this_boot: 2, last_step: { delta_ms: 7200000, source: "sntp", at: "2026-10-13T09:14:02Z" } } }),
    "/api/logs/status": () => J({ dropped: 0, sinks: { ring: true, uart: true } }),
    "/api/logs/ring": () => T("I (1234) main: WiCAN v6 preview mock\nI (1240) wifi_manager: STA got IP 10.42.0.62\nI (2001) autopid: started (3 pids / default group)\nW (9004) event_manager: rule low_batt disabled\n"),
    "/api/status/tasks": () => J({ cores: 2, total_us: 23785179, tasks: [
      { name: "IDLE1", state: "R", core: 1, prio: 0, stack_hw: 776, runtime_us: 21699114 },
      { name: "IDLE0", state: "R", core: 0, prio: 0, stack_hw: 764, runtime_us: 20988014 },
      { name: "httpd", state: "X", core: -1, prio: 5, stack_hw: 5240, runtime_us: 913245 },
      { name: "autopid", state: "B", core: -1, prio: 5, stack_hw: 1508, runtime_us: 407121 },
      { name: "ha_webhook", state: "B", core: -1, prio: 4, stack_hw: 21012, runtime_us: 88012 },
      { name: "wifi", state: "B", core: 0, prio: 23, stack_hw: 1210, runtime_us: 1893201 },
    ] }),
    /* `dates` (2026-12-08): whether the unit judges a server certificate's
       dates right now (its clock is set) and the day this firmware's floor
       is; it follows the clock preset. __mockPreset.certDates replaces it
       (null = a firmware that does not send it) */
    "/api/certs": () => { const cd = (window.__mockPreset || {}).certDates;
      return J({ sets: [{ name: "homeca", ca: true, cert: false, key: false }],
        ...(cd === null ? {} : { dates: cd || { judged: !state.clockUnset, floor: "2026-12-07" } }) }); },
    /* a probe puts a crash note on this boot's record through
       __mockState.lastRestart.crash, and a crash report into flash through
       __mockState.crashReport = {stored_time, time_valid, firmware, streak,
       parked, crash} (restart_tracker/HTTP_API.md) */
    "/api/restart/history": () => J({ boot_count: 42, unexpected_resets: 1, elf_sha: "76a961dd5f08aabb",
      brake: { verdict: "normal", streak: 0, limit: 3, parks: 0, settled: true, settle_s: 600, report_budget: 4 },
      ...(state.crashReport ? { report: state.crashReport } : {}), records: [
      { seq: 42, mode: "normal", settled: true, ...state.lastRestart, flags: 0, boot_time: now() - 8040, time_valid: true, request_time: now() - 8041, request_uptime_ms: 120033 },
      { seq: 41, reason: "poweron", planned: false, planned_reason: "none", source: "unknown", mode: "normal", settled: true, flags: 0, boot_time: now() - 90000, time_valid: true, request_time: 0, request_uptime_ms: 0 },
    ] }),
    /* the stored report as the firmware's text (restart_tracker_report_core.c) */
    "/api/restart/report": () => {
      const r = state.crashReport;
      if (!r) return J({ error: "no crash report is stored" }, 404);
      const c = r.crash || {};
      return T("WiCAN crash report\nDevice:    68ee8f5a653d\nFirmware:  " + (r.firmware || "not the one that stored this report")
        + "\nImage:     " + (c.elf_sha || "not recorded")
        + "\nStored:    " + (r.time_valid ? new Date(r.stored_time * 1000).toISOString().replace("T", " ").slice(0, 19) + " UTC" : "the clock was not set")
        + (r.streak >= 2 || r.parked ? "\nLoop:      " + r.streak + " crashes in a row" + (r.parked ? "; the device parked itself" : "") : "")
        + "\nCrash:     " + (c.summary || "") + ((c.backtrace || []).length ? "\nBacktrace: " + c.backtrace.join(" ") : "") + "\n");
    },
    "/api/events/log": () => J({
      stats: { published: 812, fired: 640, action_errors: 1 },
      events: [
        { ts: now() - 62, source: "timer", name: "tick", data: { timer: "dest1" }, fired: ["dest1"] },
        { ts: now() - 31, source: "autopid", name: "param", data: { name: "RPM", value: 843 }, fired: [] },
        { ts: now() - 5, source: "timer", name: "tick", data: { timer: "dest1" }, fired: ["dest1"] },
      ],
    }),
    "/api/scripts": () => J({
      scripts: Object.keys(state.files).filter((p) => p.startsWith("/data/scripts/") && p.endsWith(".be")).map((p) => ({ name: p.slice(14), size: state.files[p].length })),
      dir: "/data/scripts", busy: state.scriptBusy, enabled: !!(S.script_engine && S.script_engine.values.enabled), max_runtime_ms: 10000 }),
    /* the ECU flash lock, in the brief form the bar on every view asks for (2026-11-30) */
    "/api/scripts/status": () => {
      state.flashStatusReads++;
      if (state.flashLock === null) return J({ error: "mock: no such route" }, 404);
      return J({ lock: state.flashLock.lock, commit: state.flashLock.commit, running: !!state.flashLock.running });
    },
    /* the engine's self-description (a subset of the firmware's tables; shapes identical) */
    "/api/scripts/reference": () => J({
      language: "Berry 1.1.0", enabled: !!(S.script_engine && S.script_engine.values.enabled), allow_reflash: false,
      limits: { src_max: 8192, file_max: 65536, out_max: 4096, sleep_max_ms: 60000, name_max: 40, resp_max_bytes: 128, max_runtime_ms: 10000 },
      groups: [{ id: "basics", title: "Output & timing" }, { id: "obd", title: "OBD-II / UDS, one request at a time" }, { id: "session", title: "UDS conversation on a claimed bus" }],
      bindings: [
        { name: "log", sig: "log(msg)", group: "basics", ret: "nil", doc: "Print a line to the run output and the device log. Numbers need str().", ex: "log('rpm ' + str(rpm))" },
        { name: "sleep_ms", sig: "sleep_ms(ms)", group: "basics", ret: "nil", doc: "Pause for up to 60 000 ms. The run budget keeps counting while asleep.", ex: "sleep_ms(500)" },
        { name: "uds", sig: "uds(tx, rx, hexreq)", group: "obd", ret: "response hex string, or nil", doc: "One request to an ECU over ISO-TP with 11-bit CAN ids. Sets uds_ok and uds_nrc.", ex: "var r = uds(0x7E0, 0x7E8, '01 0C')" },
        { name: "obd_request", sig: "obd_request(hexreq[, timeout_ms])", group: "session", ret: "response hex string, or nil", doc: "Send a UDS request on the claimed connection and wait for the final answer.", ex: "var r = obd_request('22 F1 90')" },
      ],
      globals: [{ name: "uds_ok", doc: "1 when the last request got an answer." }, { name: "uds_nrc", doc: "The negative response code, or -1." }, { name: "evt_<field>", doc: "One global per field of the trigger event." }],
      primer: [{ title: "Variables", code: "var rpm = 0\nrpm += 1", note: "Declare with var." }, { title: "Loops", code: "for i : 0..4  log(str(i))  end", note: "0..4 is inclusive." }],
      errors: [{ match: "obd_claim() first", hint: "Call obd_claim(tx, rx) before obd_request()." }, { match: "syntax_error", hint: "Every block ends with end. The line number is in the message." }, { match: "my_error", hint: "A raise in the script." }],
      rules: { action: "script.run", with: "{\"name\": \"<script>\"}", event: "script.done" },
    }),
    "/api/scripts/examples": (full) => {
      const id = new URLSearchParams((full || "").split("?")[1] || "").get("id");
      if (id === "hello") return T("# Hello, WiCAN - the basics.\nlog('Hello from WiCAN')\nfor i : 1..3\n  log(str(i))\nend\n");
      if (id === "vin") return T("# Read the VIN.\nvar r = uds(0x7DF, 0x7E8, '09 02')\nlog(str(r))\n");
      if (id) return T("no such example", 404);
      return J({ examples: [
        { id: "hello", title: "Hello, WiCAN", desc: "Output, variables, loops and timing. Runs without a vehicle.", needs: "", level: 1, size: 812 },
        { id: "vin", title: "Read the VIN", desc: "Mode 09 first, UDS data identifier F190 as the fallback, decoded to text.", needs: "vehicle", level: 1, size: 1040 },
      ] });
    },
    "/api/j2534": () => J({ enabled: false, port: 6809, listening: false, client_connected: false, device_open: false, channels: 0,
                            frames_rx: 0, frames_tx: 0, tx_refused: 0, reflash_seen: 0, allow_lan: false, exclusive: !!state.j2534Exclusive,
                            autopid_paused: false, phase: "2 (CAN + ISO15765 channels)" }),
    "/api/uds": () => J(state.uds),
    /* the motion sensor (2026-12-16). state.imu (a probe's __mockPreset.imu) = what the device holds:
       live, level state, starts, bend; a measurement moves on by a third with each read unless `moving` */
    "/api/imu": () => J(imuStatus(true)),
    "/api/imu/level": (full, method, body) => {
      const m = state.imu, a = body && body.action;
      if (!["measure", "cancel", "clear"].includes(a)) return J({ error: "action must be measure, cancel or clear" }, 400);
      if (!m.live) return J({ error: "the live data is off (setting live)" }, 409);
      if (a === "measure") { m.before = m.state; m.state = "measuring"; m.progress = 0; m.failed = false; }
      else if (a === "cancel") { if (m.state === "measuring") m.state = m.before || "none"; }
      else { m.state = "none"; m.starts = 0; m.bend = false; m.time = 0; }
      return J(imuStatus(false));
    },
    "/api/sleep": () => J(sleepStatus()),
    /* the keep-awake button (2026-10-06): both deadlines out to now + minutes where that is
       later, three times per boot; 409 when nothing counts or the three are used */
    "/api/sleep/hold": (full, method, body) => {
      const minutes = body && typeof body.minutes === "number" ? body.minutes : 10;
      if (minutes < 1 || minutes > 30) return J({ error: "minutes must be 1..30" }, 400);
      const sp = state.sleepPending;
      if (state.shortWake) { state.shortWake = false; return J(sleepStatus()); }
      if (!sp) return J({ error: "nothing is counting" }, 409);
      if (state.holds >= 3) return J({ error: "hold limit reached" }, 409);
      if (!sp.t0) sp.t0 = Date.now();
      const now = Date.now();
      const left = Math.max(0, sp.in_s - (now - sp.t0) / 1000);
      sp.t0 = now; sp.in_s = Math.max(left, minutes * 60);
      state.holds += 1; state.holdUntil = now + minutes * 60000;
      return J(sleepStatus());
    },
    /* fixtures per folder + whatever probes uploaded (state.files) or created (state.dirs) */
    "/api/fs/list": (full) => {
      const p = ((new URLSearchParams((full || "").split("?")[1] || "")).get("path") || "/data").replace(/(.)\/$/, "$1");
      if (!/^\/(data|sd)(\/|$)/.test(p)) return J({ error: "invalid path" }, 400);
      if (!state.sdMounted && /^\/sd/.test(p)) return J({ error: "backend unavailable" }, 503);
      /* a card just formatted (2026-10-25) is empty */
      if (state.sd.formatted && /^\/sd/.test(p)) return p === "/sd" ? J({ path: p, entries: [] }) : J({ error: "not found" }, 404);
      const fixed = p === "/sd/logs" ? [
          { name: "dl_" + String(state.logEpoch).padStart(10, "0") + ".jsonl", dir: false, size: 240000 },
          { name: "dl_" + String(state.logEpoch).padStart(10, "0") + ".csv", dir: false, size: 120000 },
          { name: "dl_" + String(state.logEpoch).padStart(10, "0") + ".wdl", dir: false, size: 4096 },
          { name: "dl_" + String(state.logEpoch).padStart(10, "0") + ".db", dir: false, size: 28672 },
          { name: "dl_1784563543.db", dir: false, size: 28672 }, { name: "can_1784563543.wdl", dir: false, size: 0 },
          { name: "dl_1784329639.jsonl", dir: false, size: 42480 }, { name: "can_1783689511.asc", dir: false, size: 1498 },
        ]
        : p === "/sd" ? [{ name: "logs", dir: true, size: 0 }, { name: "fw", dir: true, size: 0 }, { name: "bench_ok.txt", dir: false, size: 33 }]
        : p === "/data" ? [{ name: "autopid", dir: true, size: 0 }, { name: "scripts", dir: true, size: 0 }, { name: "config.json", dir: false, size: 1420 }]
        : [];
      const seen = new Set(fixed.map((e) => e.name)), extra = [];
      const child = (k) => (k.startsWith(p + "/") && !k.slice(p.length + 1).includes("/")) ? k.slice(p.length + 1) : null;
      for (const dname of state.dirs) { const n = child(dname); if (n && !seen.has(n)) { seen.add(n); extra.push({ name: n, dir: true, size: 0 }); } }
      for (const f of Object.keys(state.files)) { const n = child(f); if (n && !seen.has(n)) { seen.add(n); extra.push({ name: n, dir: false, size: state.files[f].length }); } }
      return J({ path: p, entries: [...fixed, ...extra] });
    },
    "/api/autopid/std_scan": () => J(state.scan),
    "/api/j1939": () => J(j1939Doc()),
    "/api/autopid/std_scan/result": () => (state.scan.status === "done"
      ? J({ version: 1, protocol: "0", protocol_detected: scanCar().protocol, dialect: scanCar().dialect, vin: scanCar().vin !== undefined ? scanCar().vin : scanCar().key,
            fingerprint: scanCar().fingerprint, supported: state.detect === "profileonly" ? [] : scanRows(), found: state.detect === "profileonly" ? 0 : scanRows().length, ts: now(),
            /* 2026-10-26: what confirmed the car, and the profile request that answered when nothing standard did */
            confirmed_by: state.detect === "profileonly" ? "profile" : "obd",
            probe_answered: state.detect === "profileonly" ? ((state.scanProbe || {}).answered || "2101") : null,
            ...(state.detect === "wwh" ? { uds_protocol_id: 1 } : {}),
            /* the network step (phase 5): on every detection since 2026-10-03 */
            j1939: !!scanCar().j1939, j1939_listening: j1939Listening(), bus_kbps: state.detect === "j1939" ? 250 : 500,
            key: scanCar().key, known: !!state.scanKnown,
            name: (state.vehicles.vehicles.find((v) => v.key === scanCar().key) || {}).name || "" })
      : J({ error: "no scan stored" }, 404)),
    /* the vehicle store (autopid second pass, 2026-10-01) */
    "/api/autopid/vehicles": () => J({ current: state.vehicles.current, max: 8,
      vehicles: state.vehicles.vehicles.map((v) => ({ faces: [], confirmed_by: "obd", ...v, current: v.key === state.vehicles.current })) }),
    "/api/autopid/std_table": () => J({ version: 1, supported: STD_ROWS, found: STD_ROWS.length }),
    "/api/autopid/config": () => J(state.autopidCfg),
    "/api/settings": () => J(settingsList()),
  };

  async function handle(path, opts, full) {
    const method = ((opts && opts.method) || "GET").toUpperCase();
    const body = opts && typeof opts.body === "string" ? (() => { try { return JSON.parse(opts.body); } catch { return null; } })() : null;

    /* the factory default mode's setup window (2026-12-04): the page and the
       two setup routes, nothing else (first_setup_http.c, the web server's
       serve_only gate) */
    if (state.setup) {
      const w = state.setup;
      const open = w.phase === "open" || w.phase === "pending";
      const doc = () => ({ phase: w.phase, left_s: open ? w.left_s : 0, admin_set: !!w.admin_set,
        ap_min: 8, ap_max: 63, admin_min: 8, admin_max: 64, error: w.error || "" });
      if (method === "GET" && path === "/api/auth/state") {
        return J({ required: true, password_set: !!w.admin_set, authenticated: false, how: "none", min_length: 8, retry_after: 0,
          mandatory: true, setup: true, ...httpsDoc() });
      }
      if (method === "GET" && path === "/api/setup/state") { state.setupReads++; return J(doc()); }
      if (method === "POST" && path === "/api/setup/passwords") {
        state.setupPosts.push(body || {});
        const apw = body && body.ap_password, adm = body && body.admin_password;
        if (!open) return J({ error: "the setup window is not open" }, 400);
        if (typeof apw !== "string" || !apw) return J({ error: "a password for the access point is needed" }, 400);
        if (apw.length < 8) return J({ error: "the access point's password is too short: 8 characters at least" }, 400);
        if (apw.length > 63) return J({ error: "the access point's password is too long: 63 characters at most" }, 400);
        if (apw === "@meatpi#") return J({ error: "that is the factory password, which is the same on every WiCAN: choose another" }, 400);
        if (w.admin_set && adm) return J({ error: "an admin password is stored already: only the access point's password is asked for" }, 400);
        if (!w.admin_set && (typeof adm !== "string" || !adm)) return J({ error: "an admin password is needed" }, 400);
        if (!w.admin_set && adm.length < 8) return J({ error: "the admin password is too short: 8 characters at least" }, 400);
        if (!w.admin_set && adm === "@meatpi#") return J({ error: "that is the factory password, which is the same on every WiCAN: choose another admin password" }, 400);
        w.phase = "pending"; w.error = "";
        return J({ ...doc(), ok: true });
      }
      if (path.startsWith("/api/")) {
        state.setupGated++;
        return J({ error: "this WiCAN is being set up: open its page and set its passwords", setup: true }, 403);
      }
    }

    /* the admin password (2026-12-04): the login, the logout, what a client
       may know before it has logged in, and a new password. The answers are
       the device's (http_server_manager_login.c) */
    if (path.startsWith("/api/auth/") && !path.startsWith("/api/auth/token")) {
      const a = state.auth;
      if (a === null) return J({ error: "mock: no such route" }, 404);
      const asked = () => (!!a.required || !!a.mandatory) && a.password != null;
      const first = () => !!a.mandatory && a.password == null;
      const keep = () => { try { sessionStorage.setItem("mockAuth", JSON.stringify({ password: a.password, session: a.session, fails: a.fails })); } catch { /* no storage */ } };
      if (method === "GET" && path === "/api/auth/state") {
        return J({ required: asked() || first(), password_set: a.password != null, authenticated: !first() && (!asked() || !!a.session),
          how: first() ? "none" : !asked() ? "open" : a.session ? "session" : "none", min_length: 8, retry_after: 0, mandatory: !!a.mandatory, ...httpsDoc() });
      }
      if (method === "POST") state.authPosts.push({ path, body: body || {} });
      if (method === "POST" && path === "/api/auth/login") {
        if (first()) return J({ error: "no admin password is set yet: there is nothing to log in to" }, 409);
        if (!asked()) return J({ error: "the admin password is off: there is nothing to log in to" }, 409);
        if (!body || typeof body.password !== "string" || !body.password) return J({ error: "{\"password\":\"...\"} is needed" }, 400);
        if (body.password !== a.password) {
          /* three in a row cost nothing, then 1 s, 2 s, 4 s ... as the device counts */
          a.fails++; keep();
          return J({ error: "wrong password", retry_after: a.fails >= 3 ? Math.min(64, 1 << (a.fails - 3)) : 0 }, 401);
        }
        a.session = true; a.fails = 0; keep();
        return J({ ok: true });
      }
      if (method === "POST" && path === "/api/auth/logout") { a.session = false; keep(); return J({ ok: true }); }
      if (method === "POST" && path === "/api/auth/password") {
        if (asked() && !a.session) { state.authGated++; return J({ error: "password required" }, 401); }
        if (asked() && (!body || body.current !== a.password)) return J({ error: "the current password is wrong", retry_after: 0 }, 403);
        if (!body || typeof body.new !== "string") return J({ error: "{\"current\":\"...\",\"new\":\"...\"} is needed" }, 400);
        /* an empty "new" removes the password: the device is open then (never where it is mandatory) */
        if (body.new === "" && a.mandatory) return J({ error: "the admin password is mandatory: it can be changed, not removed" }, 400);
        if (body.new !== "" && body.new.length < 8) return J({ error: "the password is too short: 8 characters at least" }, 400);
        const revoked = (state.appTokens || []).length;
        a.password = body.new === "" ? null : body.new;
        if (a.password === null) a.session = false;
        keep();
        if (state.appTokens) state.appTokens = [];
        return J({ ok: true, required: asked(), password_set: a.password != null, tokens_revoked: revoked, sessions_ended: 0 });
      }
      return J({ error: "mock: no such route" }, 404);
    }
    /* a mandatory password that nobody has set yet: nothing answers */
    if (state.auth && state.auth.mandatory && state.auth.password == null && path.startsWith("/api/")) {
      state.authGated++;
      return J({ error: "this WiCAN has no admin password yet: open its page and set one", password_set: false }, 401);
    }
    /* while a password is asked for, a request without a login is refused */
    if (state.auth && (state.auth.required || state.auth.mandatory) && state.auth.password != null && !state.auth.session && path.startsWith("/api/")) {
      state.authGated++;
      return J({ error: "password required" }, 401);
    }

    /* the SD card format (2026-10-25): the phrase, then the slot's state decides */
    if (method === "POST" && path === "/api/sdcard/format") {
      const s = state.sd;
      state.sdPosts.push(body || {});
      if (!body || body.confirm !== "format sdcard") return J({ error: "confirm with {\"confirm\":\"format sdcard\"}" }, 400);
      if (s.state === "absent") return J({ error: "no card in the slot" }, 409);
      if (s.state === "mounted") return J({ error: "the card is mounted and in use: nothing to format" }, 409);
      if (s.state === "failed") return J({ error: "the card does not answer: it cannot be formatted" }, 409);
      if (s.state === "formatting") return J({ error: "a format is already running" }, 409);
      sdStartFormat();
      return J({ state: "formatting" }, 202);
    }
    /* firmware updates (2026-10-18): the three POSTs of /api/fw_update */
    if (method === "POST" && path === "/api/fw_update/check") {
      if (state.fwJob && state.fwJob.active && state.fwJob.version) return J({ error: "another update job is running", code: "busy" }, 409);
      state.fwChecks++;
      return J({ job_id: 10 + state.fwChecks, state: "checking" }, 202);
    }
    if (method === "POST" && path === "/api/fw_update/install") {
      const st = fwStatus(), self = st.targets.self, b = body || {};
      state.fwInstalls.push(b);
      if (state.fwJob && state.fwJob.active) return J({ error: "another update job is running", code: "busy" }, 409);
      if (b.target === "dongle") {
        const d = st.targets.dongle;
        if (!d.present) return J({ error: "no ESPNetLink dongle is reachable", code: "no_dongle" }, 409);
        if (d.verdict === "needs_usb_flash") return J({ error: "this dongle firmware cannot be updated from here", code: "needs_usb_flash" }, 409);
        if (st.cellular.is_cellular) return J({ error: "the device is online through the mobile connection: firmware downloads need a WiFi network", code: "cellular_blocked" }, 409);
        if (!d.available) return J({ error: "the dongle runs the newest release on this channel", code: "up_to_date" }, 409);
        const dv = b.version || d.target_version;
        if (dv !== d.target_version) return J({ error: "no such release in the manifest", code: "unknown_version" }, 404);
        fwStartDongleJob(dv);
        return J({ job_id: 8, state: "checking", target: "dongle", version: dv, from: DONGLE_FW }, 202);
      }
      if (!self.target) return J({ error: "the running firmware is the newest on this channel", code: "up_to_date" }, 409);
      const ver = b.version || self.target.version;
      if (ver === FW_INSTALLED) return J({ already: true, installed: FW_INSTALLED });
      if (ver !== self.target.version) return J({ error: "no such release in the manifest", code: "unknown_version" }, 404);
      if (self.target.verdict === "serial") return J({ error: "the release needs a USB flash", code: "layout_serial" }, 409);
      if (self.target.verdict === "wipe" && !b.confirm_wipe) return J({ error: "the new partition layout erases data: confirm the wipe", code: "needs_confirm_wipe", wipes: self.target.wipes }, 409);
      if (st.cellular.is_cellular) return J({ error: "the device is online through the mobile connection: firmware downloads need a WiFi network", code: "cellular_blocked" }, 409);
      fwStartJob(ver);
      return J({ job_id: 7, state: "checking", target: "self", version: ver, from: FW_INSTALLED }, 202);
    }
    if (method === "POST" && path === "/api/fw_update/abort") {
      if (!state.fwJob || !state.fwJob.active) return J({ error: "no update job is running", code: "no_job" }, 409);
      if (["rebooting", "pushing", "pending_verify"].includes(state.fwJob.state)) return J({ error: "too late to abort", code: "too_late" }, 409);
      state.fwAborts++;
      state.fwJob.active = false; state.fwJob.state = "aborted"; state.fwJob.error = "aborted";
      return J({ aborted: true, job_id: state.fwJob.id });
    }

    /* the OBD chip and the CAN self-test (issue #1023, 2026-10-28) */
    if (method === "POST" && path === "/api/obd_chip/update") {
      /* no force since 2026-11-01 (Ali): the device refuses it, and the
         probe proves the page never sends it */
      if (body && body.force) { state.diagForced = (state.diagForced || 0) + 1; return J({ error: "force is not supported: the chip is written only when the image is newer than its firmware" }, 400); }
      /* 2026-11-21: only in a start that began with the power coming on */
      if (((window.__mockPreset && window.__mockPreset.diag) || {}).noPowerOn && !(body && body.any_start)) { state.diagRefused = (state.diagRefused || 0) + 1; return J({ error: "the chip is updated only in a start that began with the power coming on: unplug the adapter, wait one minute and plug it back in", power_cycle: true }, 409); }
      state.diagUpdates = (state.diagUpdates || 0) + 1;
      /* the job (2026-11-08): one at a time, animated by GET /api/obd_chip */
      { const d = (window.__mockPreset && window.__mockPreset.diag) || {}; const ms = typeof d.updateMs === "number" ? d.updateMs : 3000;
        if (state.diagJob && Date.now() - state.diagJob.t0 < ms) return J({ error: "update already running" }, 409);
        state.diagJob = { t0: Date.now() }; }
      return J({ started: true, source: (body && body.path) || "builtin" }, 202);
    }
    if (method === "POST" && path === "/api/obd_chip/probe") {
      const kind = (body && body.kind) || "probe", baud = (body && body.baud) || 0, seconds = (body && body.seconds) || 10;
      const d = (window.__mockPreset && window.__mockPreset.diag) || {};
      const lines = kind === "scan" ? [{ baud: 115200, cmd: "ATI", prompt: true, bytes: 8, text: "ATI.?..>", hex: "41 54 49 0D 3F 0D 0D 3E" }]
        : kind === "probe" ? (d.down ? [{ baud: baud || 2000000, cmd: "ATI", prompt: false, bytes: 0, text: "", hex: "" }, { baud: baud || 2000000, cmd: "VTVERS", prompt: false, bytes: 2, text: "..", hex: "00 00" }]
                                     : [{ baud: baud || 2000000, cmd: "ATI", prompt: true, bytes: 14, text: "ELM327 v2.3..>", hex: "45 4C 4D 33 32 37 20 76 32 2E 33 0D 0D 3E" }, { baud: baud || 2000000, cmd: "VTVERS", prompt: true, bytes: 18, text: "MIC3624 V2.3.24..>", hex: "4D 49 43 33 36 32 34 20 56 32 2E 33 2E 32 34 0D 0D 3E" }])
        : [];
      state.diagProbe = { running: false, done: true, kind, baud, seconds, err: "ESP_OK",
        auto: kind === "auto" ? { edges: 72, measured: 115107, detected: 115200 } : kind === "scan" ? { edges: 0, measured: 0, detected: 115200 } : { edges: 0, measured: 0, detected: 0 },
        lines, raw: (kind === "listen" || kind === "auto") ? { baud: kind === "auto" ? 115200 : (baud || 2000000), total: 0, prompt: false, text: "", hex: "" } : { baud: 0, total: 0, prompt: false, text: "", hex: "" } };
      return J({ started: true, kind }, 202);
    }
    if (method === "POST" && path === "/api/can/selftest") {
      const d = (window.__mockPreset && window.__mockPreset.diag) || {};
      state.diagSelftests = (state.diagSelftests || 0) + 1;
      state.diagSelftest = d.selftestRefusal
        ? { running: false, done: true, pass: false, verdict: d.selftestRefusal, refusal: d.selftestRefusal, bus: { baud_kbps: 0, live: false }, esp_heard: false, reply: "none", rpm: -1, took_ms: 3, steps: [], lines: [] }
        : { running: false, done: true, pass: true, verdict: "PASS: both transceivers see each other", refusal: "", bus: { baud_kbps: 500, live: !!d.live }, esp_heard: true, reply: "ours", rpm: 1726, took_ms: 1880,
            steps: [{ name: "The chip asked, the ESP32 heard", ok: true, ms: 6, detail: "the chip sent 7DF 02 01 0C at 500 kbit/s; the ESP32 received it and acknowledged it" },
                    { name: "The ESP32 answered, the chip read it", ok: true, ms: 9, detail: "the ESP32 sent 7EF 04 41 0C 1A F8; the chip printed it: engine speed 1726 rpm, from the ESP32" },
                    { name: "Bus health and clean-up", ok: true, ms: 120, detail: "0 bus error(s), 0 tx error(s); chip restored, AutoPID resumes" }],
            lines: ["can    listened 412 ms at 500 kbit/s: silent", "apid   off the chip for the test (40 ms)", "chip   ATD       OK", "chip   ATE0      OK", "chip   ATTP6     OK", "chip   ATH1      OK", "chip   ATSH 7DF  OK", "chip   ATCAF1    OK", "chip   010C  (sent)", "can    rx 7DF [02 01 0C] after 6 ms", "can    tx 7EF [04 41 0C 1A F8]: queued", "chip   printed: 7EF 04 41 0C 1A F8", "chip   ATPC      OK", "chip   ATD       OK"] };
      return J({ started: true }, 202);
    }

    /* mutations */
    if (method === "POST" && path === "/api/uds") {
      if (body && typeof body.exclusive === "boolean") { state.uds.exclusive = body.exclusive; if (!body.exclusive) { state.uds.holding = false; state.uds.autopid_paused = false; } }
      return J(state.uds);
    }
    if (method === "POST" && path === "/api/uds/session") {
      const on = !!(body && body.action === "begin");
      state.uds.session_active = on;
      if (on && state.uds.exclusive) { state.uds.holding = true; state.uds.autopid_paused = true; }
      return J({ ...state.uds, ok: true });
    }
    if (method === "POST" && path === "/api/uds/request") {
      const req = String((body && body.data) || "").trim().toUpperCase().replace(/\s+/g, " ");
      const sid = parseInt(req.split(" ")[0] || "0", 16);
      let resp;
      if (req === "22 F1 90") resp = "62 F1 90 " + [..."1WCAN0FW0P0000001"].map((c) => c.charCodeAt(0).toString(16).toUpperCase()).join(" ");
      else if (req === "10 02") resp = "50 02 00 32 01 F4";
      else if (sid === 0x3E) resp = "7E 00";
      else if (sid === 0x19) resp = "59 02 FF";
      else resp = "7F " + sid.toString(16).toUpperCase().padStart(2, "0") + " 31";
      const bytes = resp.split(" ");
      const negative = bytes[0] === "7F";
      const r = { ok: true, response: resp, length: bytes.length, positive: !negative, sid: parseInt(negative ? bytes[1] : bytes[0], 16),
                  pending: 0, elapsed_ms: 24, backend: state.uds.backend_active };
      if (negative) { r.nrc = 0x31; r.nrc_name = "requestOutOfRange"; }
      if (state.uds.exclusive) { state.uds.holding = true; state.uds.autopid_paused = true; }
      state.uds.last = { age_ms: 0, ok: true, tx_id: String((body && body.tx_id) || "7E0"), rx_id: String((body && body.rx_id) || "7E8"),
                         req_sid: sid, sid: r.sid, positive: r.positive, pending: 0, elapsed_ms: 24, backend: r.backend };
      return J(r);
    }
    if (method === "POST" && path === "/api/j2534") {
      if (body && typeof body.exclusive === "boolean") state.j2534Exclusive = body.exclusive;
      return FIXED["/api/j2534"]();
    }
    if (method === "POST" && (path === "/api/autopid/std_scan" || path === "/api/autopid/vehicles/detect")) {
      /* three phases like the firmware: protocol detect, VIN, support bitmaps;
         at the end the store gets (or recognises) the simulator's car.
         2026-10-26: the body may name the car's profile ({profile, name,
         protocol, init, cmds}); the preset `detect: "profileonly"` plays a
         car that answers nothing standard (a Nissan Leaf): with the
         profile's requests in the body the job confirms it by the profile
         (phase "probe", no rows), without them it fails as before */
      if (state.scan.status === "running") return J({ error: "scan running" }, 409);
      /* the preset `detect: "refused"` (2026-11-27): the bus guard refuses the job at
         the door, as it does for a CAN protocol pinned by the setting on a bus that
         runs at the other bit rate. Nothing is asked: 409 with its sentence */
      if (state.detect === "refused") return J({ error: "the vehicle bus runs at 250 kbit/s and the protocol setting 6 transmits at 500: nothing is transmitted (set the protocol to Automatic)" }, 409);
      const probe = body && typeof body === "object" ? body : {};
      const probeCmds = Array.isArray(probe.cmds) ? probe.cmds.length : 0;
      const nothingStd = state.detect === "profileonly";
      state.scanProbe = { profile: String(probe.profile || ""), name: String(probe.name || ""), cmds: probeCmds,
        answered: probeCmds ? String(typeof probe.cmds[0] === "object" ? probe.cmds[0].cmd : probe.cmds[0]) : "",
        /* the requests as the page sent them (2026-11-10: which three of the profile's it picks) */
        list: probeCmds ? probe.cmds.map((c) => (typeof c === "object" ? { cmd: String(c.cmd), init: String(c.init || "") } : String(c))) : [] };
      state.scan = { status: "running", phase: "protocol", found: 0 };
      if (nothingStd && !probeCmds) {
        setTimeout(() => { state.scan = { status: "failed", phase: "idle", found: 0, error: "no ECU response (ignition on?)", stored: !!state.scanStored }; }, 1600);
        return J({ started: true }, 202);
      }
      setTimeout(() => { state.scan = { status: "running", phase: nothingStd ? "probe" : "vin", found: 0 }; }, 800);
      setTimeout(() => { state.scan = { status: "running", phase: nothingStd ? "probe" : "pids", found: 0 }; }, 1600);
      setTimeout(() => { state.scan = { status: "running", phase: "network", found: 0 }; }, 2100);
      setTimeout(() => {
        const rows = nothingStd ? [] : scanRows();
        state.scanStored = true;
        state.scan = { status: "done", phase: "idle", found: rows.length, ts: now(), stored: true };
        const car = scanCar(), key = car.key;
        let e = state.vehicles.vehicles.find((v) => v.key === key);
        state.scanKnown = !!e;   /* the firmware's `known`: the entry existed before this run */
        if (!e) {
          e = { key, vin: car.vin !== undefined ? car.vin : key, fingerprint: car.fingerprint, name: "", protocol: car.protocol, chip_protocol: car.protocol,
                dialect: car.dialect, j1939: !!car.j1939, ecus: car.ecus, profile: "", specific_init: "",
                std_supported: rows.length, pending_profile: true, first_seen: now(), last_seen: now(), scan_ts: now(),
                faces: [], confirmed_by: nothingStd ? "profile" : "obd" };
          /* the car named before the probe: stored under that name with the profile attached */
          if (state.scanProbe.profile) { e.profile = state.scanProbe.profile; e.pending_profile = false; if (probe.init) e.specific_init = String(probe.init); }
          if (state.scanProbe.name) e.name = state.scanProbe.name;
          state.vehicles.vehicles.push(e);
          /* the firmware's new-car path (autopid_vehicle_switch.c): the car's tables are
             the rows the scan found, type std in the default group, every one stored OFF
             (2026-10-09, Ali: nothing is read until the user enables the standard PIDs and
             ticks the ones they want). The firmware's tables hold these rows only (an
             earlier car's rows go to its own file); the mock keeps the custom and specific
             rows so the other probes' fixtures survive a detection. */
          const stdRows = rows.map((r) => ({ name: r.name, cmd: r.cmd, group: "default", type: "std",
            ...(r.init ? { init: r.init } : {}), enabled: false,
            parameters: (r.parameters || []).map((p) => ({ ...p })) }));
          state.autopidCfg.pids = state.autopidCfg.pids.filter((p) => p.type !== "std").concat(stdRows);
        } else { e.last_seen = now(); e.scan_ts = now(); e.std_supported = rows.length; if (e.confirmed_by === "profile" && !nothingStd) e.confirmed_by = "obd"; }
        state.vehicles.current = key;
      }, 2500);
      return J({ started: true }, 202);
    }
    let vm = path.match(/^\/api\/autopid\/vehicles\/([^/]+)(\/activate|\/merge)?$/);
    if (vm) {
      const key = decodeURIComponent(vm[1]);
      const e = state.vehicles.vehicles.find((v) => v.key === key);
      if (!e) return J({ error: "unknown vehicle" }, 404);
      if (method === "POST" && vm[2] === "/merge") {
        /* "Same car as..." (2026-10-26): the source's fingerprint and faces become faces of
           the target, the source goes; a current source makes the target current */
        const into = String((body && body.into) || "");
        const t = state.vehicles.vehicles.find((v) => v.key === into);
        if (!t) return J({ error: "no such vehicle" }, 404);
        if (t === e) return J({ error: "into: another car than this one" }, 400);
        t.faces = (t.faces || []).concat([e.fingerprint].concat(e.faces || [])).filter((f, i, a) => f && f !== t.fingerprint && a.indexOf(f) === i).slice(-4);
        if (!t.vin && e.vin) t.vin = e.vin;
        state.vehicles.vehicles = state.vehicles.vehicles.filter((v) => v !== e);
        if (state.vehicles.current === key) state.vehicles.current = into;
        state.vehicleMerges = (state.vehicleMerges || []).concat([{ from: key, into }]);
        return J({ ok: true });
      }
      if (method === "PUT" && !vm[2]) {
        if (body && typeof body.name === "string") e.name = body.name;
        if (body && typeof body.profile === "string") { e.profile = body.profile; e.pending_profile = false; e.specific_init = typeof body.specific_init === "string" ? body.specific_init : (body.profile ? e.specific_init : ""); }
        else if (body && typeof body.specific_init === "string") e.specific_init = body.specific_init;
        state.vehiclePuts = (state.vehiclePuts || []).concat([{ key, body }]);
        return J({ ...e, current: e.key === state.vehicles.current });
      }
      if (method === "POST" && vm[2]) { state.vehicles.current = key; return J({ ok: true }); }
      if (method === "DELETE" && !vm[2]) {
        state.vehicles.vehicles = state.vehicles.vehicles.filter((v) => v.key !== key);
        if (state.vehicles.current === key) state.vehicles.current = "";
        return T("", 204);
      }
    }
    if (method === "PUT" && path === "/api/autopid/config") {
      /* as the firmware (2026-11-11): a row that is switched on with a protocol preset or a link word in its request
         or init is refused, the OBD chip stores those every time they are sent; a row that is switched off may keep it */
      for (const p of (body && body.pids) || []) {
        const word = storesWord(p.cmd) || storesWord(p.init);
        if (word && p.enabled !== false) return J({ error: "pid " + p.name + ": " + word + " is stored by the OBD chip; use the row's Bus" }, 400);
      }
      /* as the firmware (autopid_config.c; in the mock since 2026-11-23): a filter whose frame_id is not a number from 1 up
         refuses the whole table, named by its position alone */
      const noId = ((body && body.filters) || []).findIndex((f) => typeof f.frame_id !== "number" || !(Math.trunc(f.frame_id) >= 1));
      if (noId >= 0) return J({ error: "filter " + noId + ": frame_id required" }, 400);
      state.autopidCfg = body || state.autopidCfg; return J({ ok: true });
    }
    const q = new URLSearchParams((full || "").split("?")[1] || "");
    if (method === "POST" && path === "/api/autopid/dbc") { const n = q.get("name") || "dbc"; state.dbcs = [...(state.dbcs || []), { name: n, messages: 1, signals: 1, bytes: String((opts && opts.body) || "").length }]; return J({ ok: true, name: n, messages: 1, signals: 1 }); }
    if (method === "POST" && path === "/api/fs/mkdir") { const p = q.get("path"); if (!p) return J({ error: "invalid path" }, 400); state.dirs.add(p); return J({ ok: true }); }   /* query string, like the firmware */
    if (method === "POST" && path === "/api/fs/upload") {
      let txt = "";
      try {
        if (typeof opts.body === "string") txt = opts.body;
        else if (opts.body && opts.body.get && opts.body.get("file")) txt = await opts.body.get("file").text();   /* FormData (XHR shim or fetch) */
        else txt = new TextDecoder().decode(opts.body);
      } catch (e) { txt = ""; }
      state.files[q.get("path")] = txt; return J({ ok: true, path: q.get("path"), size: txt.length });
    }
    if (method === "DELETE" && path === "/api/restart/report") {
      state.crashReport = null; state.crashReportClears = (state.crashReportClears || 0) + 1;
      return J({ cleared: true });
    }
    /* an app token revoked by name (2026-11-29, issue #1106): the firmware's
       answers, 200 / 400 / 404, and whatever a probe makes it refuse with */
    if (method === "DELETE" && path === "/api/auth/token") {
      state.appTokenDeletes.push((full || "").split("?")[1] || "");
      if (state.appTokens === null) return J({ error: "mock: no such route" }, 404);
      if (state.appTokenRefuse) return J({ error: state.appTokenRefuse.error }, state.appTokenRefuse.status);
      const n = q.get("name") || "";
      if (!n) return J({ error: "?name=<the token's name>" }, 400);
      const i = state.appTokens.findIndex((t) => t.name === n);
      if (i < 0) return J({ error: "no token of that name" }, 404);
      state.appTokens.splice(i, 1);
      return J({ ok: true });
    }
    if (method === "DELETE" && path === "/api/fs/file") {
      const p = q.get("path") || "";
      if (state.loggerRunning && p === "/sd/logs/" + state.loggerFile) return J({ error: "file in use" }, 409);
      if (state.dirs.has(p)) {
        const busy = Object.keys(state.files).some((f) => f.startsWith(p + "/")) || [...state.dirs].some((d) => d.startsWith(p + "/"));
        if (busy) return J({ error: "invalid path" }, 400);   /* the firmware refuses non-empty folders the same way */
        state.dirs.delete(p); return J({ ok: true });
      }
      delete state.files[p]; return J({ ok: true });
    }
    if (method === "POST" && path === "/api/scripts/run") {
      state.runs++;
      if (!(S.script_engine && S.script_engine.values.enabled)) return J({ ok: false, error: "busy or script_engine disabled" }, 409);
      const src = (body && body.src) || (body && body.name ? state.files["/data/scripts/" + body.name] : "") || "";
      if (/raise/.test(src)) return J({ ok: false, output: "before the error\n\nERROR: my_error: boom\nstack traceback:\n\tstring:3: in function `main`\n" });
      return J({ ok: true, output: "hello from the mock\nsum 1..10 = 55\n" });
    }
    if (method === "POST" && path === "/api/scripts/check") {
      state.checks++;
      if (!(S.script_engine && S.script_engine.values.enabled)) return J({ ok: false, error: "busy or script_engine disabled" }, 409);
      return /syntax/.test((body && body.src) || "") ? J({ ok: false, error: "syntax_error: string:2: unexpected symbol near 'end'\n" }) : J({ ok: true });
    }
    if (method === "POST" && path === "/api/scripts/stop") { state.stops++; return J({ ok: true }); }
    /* leave a failed (or restart-interrupted) flash's lock: the firmware's answers */
    if (method === "POST" && path === "/api/scripts/release") {
      state.flashReleases.push(body);
      if (!(body && body.ack === true)) return J({ ok: false, error: "{\"ack\": true} confirms the ECU may not start" }, 400);
      const st = state.flashLock ? state.flashLock.lock : "idle";
      if (st !== "failed" && st !== "recovery") return J({ ok: false, error: "nothing to release (a running flash is never released)" }, 409);
      state.flashLock = { lock: "idle", commit: "", running: false };
      if (state.flashReleaseKept) return J({ ok: true, record_kept: true, note: "released for this start; the record could not be erased (ESP_ERR_NVS_NOT_ENOUGH_SPACE), so the next start locks again" });
      return J({ ok: true });
    }
    if (method === "GET" && path === "/api/logger/export") {
      /* the params stream: 120 points, 30 s apart, for the requested name, NDJSON or CSV rows */
      const fmt = S.data_logger && S.data_logger.values.format;
      if (fmt !== "jsonl" && fmt !== "csv") return T("params stream is not jsonl or csv", 400);
      const name = q.get("name") || "RPM", nowMs = Date.now(), base = state.dash[name] != null ? state.dash[name] : 50;
      /* the file the rows come from (2026-10-13): the dashboard re-bases per file with the clock journal */
      let out = (fmt === "csv" ? "ts_ms,param,value\n" : "") + JSON.stringify({ _file: "dl_" + String(state.logEpoch).padStart(10, "0") + (fmt === "csv" ? ".csv" : ".jsonl") }) + "\n";
      for (let i = 120; i >= 1; i--) {
        const ts = nowMs - i * 30000, value = base + Math.sin(i / 7) * (name === "RPM" ? 300 : 5);
        out += fmt === "csv" ? ts + ",autopid." + name + "," + value.toFixed(6) + "\n" : JSON.stringify({ ts, param: "autopid." + name, value }) + "\n";
      }
      return T(out + JSON.stringify({ _cursor: "0:0", more: false }) + "\n");
    }
    if (method === "POST" && path === "/api/logger/gate") { state.gateCalls++; return J({ ok: true }); }
    /* the GPS track (2026-11-06): a three-point GPX document with the device's trailer */
    if (method === "GET" && path === "/api/logger/gpx") {
      const fmt = (S.data_logger && S.data_logger.values && S.data_logger.values.format) || "sqlite";
      if (fmt !== "jsonl" && fmt !== "csv") return T("params stream is not jsonl or csv", 400);
      const pts = [[-25.344400, 131.036900, 88.8], [-25.344900, 131.037400, 89.1], [-25.345600, 131.038200, 89.5]];
      const body = '<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="WiCAN PRO" xmlns="http://www.topografix.com/GPX/1/1">\n'
        + "<metadata><name>WiCAN track</name><time>2026-11-06T03:00:00.000Z</time></metadata>\n<trk><name>WiCAN track</name>\n<trkseg>\n"
        + pts.map((p, i) => '<trkpt lat="' + p[0].toFixed(6) + '" lon="' + p[1].toFixed(6) + '"><ele>' + p[2].toFixed(1) + "</ele><time>2026-11-06T03:00:0" + i + ".000Z</time><extensions><speed>17.10</speed><course>270.5</course><sat>7</sat></extensions></trkpt>\n").join("")
        + '</trkseg>\n</trk>\n</gpx>\n<!-- cursor="1793930400:4120" more="false" points="3" -->\n';
      return T(body);
    }
    if (method === "GET" && path === "/api/fs/download") {
      const p = q.get("path");
      /* the clock journal (2026-10-13): the legacy JSON-lines file and the ASC file were open when the clock
         became valid (an unsynced boot), the SQLite file saw a +2 h step */
      if (p === "/sd/logs/clock.jsonl") return T([
        '{"ev":"boot","boot":3,"ts":131000,"up_ms":131000,"valid":false,"source":"none"}',
        '{"ev":"valid","boot":3,"ts_before":140000,"ts_after":1784329700000,"delta_ms":1784329560000,"source":"sntp","files":["dl_1784329639.jsonl","can_1783689511.asc"]}',
        '{"ev":"rotate","boot":3,"ts":1784329700000,"stream":"params","from":"dl_1784329639.jsonl","to":"dl_1784329700.jsonl","why":"clock"}',
        '{"ev":"boot","boot":4,"ts":1784563540000,"up_ms":9000,"valid":true,"source":"rtc"}',
        '{"ev":"step","boot":4,"ts_before":1784563600000,"ts_after":1784570800000,"delta_ms":7200000,"source":"sntp","files":["dl_1784563543.db","can_1784563543.wdl"]}',
        '{"ev":"rotate","boot":4,"ts":1784570800000,"stream":"params","from":"dl_1784563543.db","to":"dl_1784570800.db","why":"clock"}',
        '{"ev":"step","boot":4,"ts_before":1784574400000,"ts_after":1784570800000,"delta_ms":-3600000,"source":"manual","files":["dl_1784570800.db"]}',
        ""].join("\n"));
      /* a binary log fixture the probe injects (window.__WDL_FIXTURE__: Uint8Array) */
      if (/\.wdl$/.test(p || "") && window.__WDL_FIXTURE__) {
        const buf = window.__WDL_FIXTURE__.buffer.slice(window.__WDL_FIXTURE__.byteOffset, window.__WDL_FIXTURE__.byteOffset + window.__WDL_FIXTURE__.byteLength);
        return { ok: true, status: 200, headers: { get: () => "application/octet-stream" }, arrayBuffer: async () => buf, text: async () => "", json: async () => { throw new Error("binary"); } };
      }
      const t = state.files[p]; return t != null ? T(t) : J({ error: "not found" }, 404);
    }
    if (method === "POST" && path === "/api/autopid/group") { if (body && typeof body.enabled === "boolean") state.groupOn = body.enabled; return J({ ok: true }); }
    if (method === "POST" && path === "/api/settings/submit") return J({ reboot: false });
    if (method === "POST" && path === "/api/restart") {
      /* refused while the chip's firmware is written (2026-11-21): 409, and nothing restarts */
      const dj = state.diagJob, dms = (((window.__mockPreset && window.__mockPreset.diag) || {}).updateMs) || 3000;
      if (dj && Date.now() - dj.t0 < dms) { state.restartsRefused = (state.restartsRefused || 0) + 1; return J({ error: "not now: the OBD chip's firmware is being updated. Try again in a minute" }, 409); }
      state.restarts = (state.restarts || 0) + 1; Object.values(S).forEach((x) => { x.pending = false; }); return J({ ok: true }); }
    if (method === "POST" && path === "/api/faults/clear") { S.__faults = []; return J({ cleared: true }); }
    if (method === "POST" && path === "/api/vpn/keygen") return J({ public_key: "MockPubKey000000000000000000000000000000000=" });
    if (method === "POST" && path === "/api/autopid/dtc/scan") return J({ started: true }, 202);
    if (method === "POST" && path === "/api/autopid/dtc/clear") {
      /* everything goes but the permanent codes; the lamps go out */
      const r = dtcDoc().report, before = r.stored.length;
      state.dtcReport = { ...r, mil: false, mil_count: 0, stored: [], pending: [], new: [],
                          sources: r.sources.map((s) => ({ ...s, mil: false, count: 0 })),
                          items: r.items.filter((it) => it.kind === "permanent") };
      state.lastDtcClear = body;
      return J({ ok: true, cleared: true, before, after: 0 });
    }
    if (method === "POST" && path === "/api/destinations/test") {
      const d = (S.data_destinations.values.destinations || []).find((x) => x.name === (body && body.name));
      if (!d) return J({ error: "unknown destination" }, 404);
      return J({ ok: d.name !== "cloud", status: d.type === "mqtt" ? 0 : (d.name === "cloud" ? 503 : 200), elapsed_ms: 87, error: d.name === "cloud" ? "http=503" : "" });
    }
    if (method === "POST" && path === "/api/autopid/test" && body && body.filter) {
      /* a CAN filter (2026-11-14): one monitor window for its frame, as the firmware
         answers it. __mockPreset.filterTest = "silent" plays a car that does not send
         the frame (probe_can_filters.mjs) */
      state.lastTest = body;
      const f = body.filter, id = Number(f.frame_id) || 0, prm = Array.isArray(f.parameters) ? f.parameters : [];
      if (id < 1 || id > 0x1FFFFFFF) return J({ error: "filter: frame_id 1 to 0x1FFFFFFF required" }, 400);
      const hex = id.toString(16).toUpperCase().padStart(id > 0x7FF ? 8 : 3, "0");
      /* a 29-bit ID on the mock's 11-bit car: the chip to the 29-bit protocol for the window and back */
      const wide = id > 0x7FF;
      const head = "> ATH1\n< OK\n" + (wide ? "> ATTP7\n< OK\n" : "") + "> ATCRA" + hex + "\n< OK\n> ATCAF0\n< OK\n> ATMA\n",
        tail = "> ATCAF1\n< OK\n> ATCRA\n< OK\n" + (wide ? "> ATTP6\n< OK\n" : "");
      if ((window.__mockPreset || {}).filterTest === "silent")
        return J({ ok: false, elapsed_ms: 0, error: "no frame with this CAN ID in the listen time", values: prm.map(() => null),
          transcript: head + tail + "! no frame with CAN ID " + id.toString(16).toUpperCase() + " in " + (f.monitor_ms || 1000) + " ms\n" });
      const data = "02 1E 02 1F 0B 7C 4E 20";   /* [B4:B5]/98 reads 30 */
      return J({ ok: true, elapsed_ms: 38.4, transcript: head + "< " + hex + " " + data + "\n" + tail, payload: data, values: prm.map((p, i) => (i === 0 ? 30 : i)) });
    }
    if (method === "POST" && path === "/api/autopid/test") {
      // 2026-09-16 shape: one shot decodes every expression; "transcript"
      // lists each exchange as the firmware ran it (type init, PID init,
      // ATCRA, request, ATCRA off)
      const expr = body && body.expression;
      const exprs = body && Array.isArray(body.expressions) ? body.expressions : null;
      state.lastTest = body;   // what the page asked for (the row's bus rides here, probe_row_bus.mjs)
      /* as the firmware (2026-11-11): the type's init is held, a PID of that type on the car's OBD protocol is not asked */
      const heldNow = state.held || HELD_AT_BOOT, initKey = ((body && body.type) || "") + "_init";
      if (heldNow[initKey] && !(body && body.bus && body.bus !== "obd") && !/^PGN:/i.test((body && body.cmd) || ""))
        return J({ error: initKey + " holds " + heldNow[initKey] + ", which the OBD chip stores every time it is sent: PIDs of this type on the car's OBD protocol are not asked. Take it out of the init, or choose the PID's Bus" }, 409);
      const raw = "7EC 10 27 62 01 01 FF F7 E7\n7EC 21 FF 84 84 84 84 84 84";
      const sent = [];
      for (const chain of [body && body.init]) for (const c of String(chain || "").split(";")) if (c.trim()) sent.push(c.trim());
      if (body && body.rxheader) sent.push("ATCRA" + body.rxheader);
      const transcript = sent.map((c) => "> " + c + "\n< OK\n").join("") +
        "> " + ((body && body.cmd) || "") + "\n< " + raw.replace(/\n/g, " ") + "\n" +
        (body && body.rxheader ? "> ATCRA\n< OK\n" : "");
      const rnd = () => Math.round(Math.random() * 900) / 10;
      /* a reply longer than a PID reads (2026-12-02, issue #1114): `cut` with the firmware's
         sentence, the values in front of the cut and null behind it. __mockPreset.testCut
         plays it (probe_test_cut.mjs): true = longer than a PID reads, "early" = a reply
         the chip ended behind its second frame */
      if ((window.__mockPreset || {}).testCut === "early")
        return J({ ok: true, raw, elapsed_ms: 131.2, transcript, payload: "11 E3 62 01 23 65 53 F1 21 00 65 53 FF 10 65 54", cut: true,
          note: "the reply ended early: 13 of 483 bytes came (the next frame did not come within the OBD chip's wait: ATST in the row's init sets it, ATAT0 keeps it from shrinking)",
          values: exprs ? exprs.map((e, i) => (i === 0 ? 1700000000 : null)) : undefined });
      if ((window.__mockPreset || {}).testCut) {
        const long = Array.from({ length: 1280 }, (_, i) => (i & 0xFF).toString(16).toUpperCase().padStart(2, "0")).join(" ");
        return J({ ok: true, raw, elapsed_ms: 310.5, transcript, payload: long, cut: true,
          note: "the reply is longer than a row reads (1280 bytes, 160 frames of 8): what is behind B1279 is not read",
          values: exprs ? exprs.map((e, i) => (i === 0 ? 1700000000 : null)) : undefined });
      }
      return J({ ok: true, raw, elapsed_ms: 42, transcript, cut: false, payload: "62 01 01 FF F7 E7 FF 84 84 84 84 84 84",
        value: expr ? rnd() : undefined, values: exprs ? exprs.map(() => rnd()) : undefined });
    }
    if (method === "POST" && path === "/api/usb/acm/cmd") {
      // canned dongle-console replies captured from a live ESPNetLink
      // (v1.22, BG95-M5): echo + payload + esp> prompt, as on the wire
      const cmd = (body && body.cmd) || "";
      const wrap = (b) => J({ ok: true, response: cmd + "\r\n\r\r\n" + b + "\r\r\nOK\r\r\nesp> ", connected: true });
      if (cmd.startsWith("lte -j")) return wrap(JSON.stringify({
        stage: "connected", status_valid: true, rssi: 27, rssi_dbm: -59, ber: 99,
        attached: true, ppp_connected: true, ip: "100.88.65.162",
        operator: "ALDI Mobile", operator_act: 8, network_type: "eMTC",
        modem_available: true, imsi: "505015634201328", iccid: "89610140000735834363",
        imei: "862382067194737", modem_model: "BG95-M5",
        modem_fw: "BG95M5LAR02A03_01.006.00.000", sim_status: "READY",
        cereg: "+CEREG: 0,1", creg: "+CREG: 0,1", csq: "+CSQ: 27,99",
        qnwinfo: '+QNWINFO: "eMTC","50501","LTE BAND 28",9410',
        serving_cell: "+QENG: servingcell,NOCONN", pdp_context: "+CGDCONT: 1,IP,telstra.internet",
        cops: "+COPS: 0,0,ALDI Mobile,8", psm_enabled: false, edrx_cycle_s: null,
      }));
      if (cmd.startsWith("gps")) return wrap(JSON.stringify({
        valid: true, lat: -25.344400, lon: 131.036900, satellites: 7, sats_in_view: 11,
        fix_quality: 1, fix_type: 3, altitude_m: 88.8, hdop: 1.2, pdop: 1.9, vdop: 1.4,
        speed_knots: 0.02, speed_kmph: 0.04, course_deg: 0, age_ms: 480,
        agnss_enabled: true, time_injected: true, position_injected: true,
        cached_lat: -25.344400, cached_lon: 131.036900, cached_alt: 88.8,
      }));
      if (cmd.startsWith("ver")) return wrap("ESPNetLink USB CLI (CDC-ACM)\r\nFW v1.22-31 (preview)\r\nESP-IDF v6.0.2\r\nOK");
      return wrap("OK");
    }
    /* the firmware key is auth_mode (wifi_manager_status.c), not auth */
    if (path === "/api/wifi/scan") return J({ networks: [
      { ssid: "HomeWiFi", rssi: -48, auth_mode: "WPA2_PSK", channel: 6, bssid: "aa:bb:cc:00:00:01" },
      { ssid: "HomeWiFi", rssi: -61, auth_mode: "WPA2_PSK", channel: 1, bssid: "aa:bb:cc:00:00:02" },
      { ssid: "Neighbor", rssi: -77, auth_mode: "WPA2_WPA3_PSK", channel: 11, bssid: "aa:bb:cc:00:00:03" },
      { ssid: "CafeFree", rssi: -70, auth_mode: "OPEN", channel: 6, bssid: "aa:bb:cc:00:00:04" },
    ] });
    if (path === "/api/settings/backup") return T("{\"mock\":true}");
    /* the factory reset (api_http.c): the confirm word, and "full" (2026-12-04)
       as a boolean or not at all; factoryResets keeps every body sent */
    if (path === "/api/settings/factory_reset") {
      (state.factoryResets = state.factoryResets || []).push(body);
      if (!body || body.confirm !== "factory-reset") return J({ error: "confirmation required: {\"confirm\":\"factory-reset\"}" }, 400);
      if (body.full !== undefined && typeof body.full !== "boolean") return J({ error: "full is true or false" }, 400);
      return J({ reboot: true, full: body.full === true });
    }

    /* the configuration backup (issue #979): GETs answer from the preset state,
       the mutations stage, unlock, restore (a restart follows), refresh */
    if (path === "/api/backup/status") return J(bkStatus());
    if (path === "/api/backup/key") { state.backup.keyDownloaded = true; state.backup.keyDownloadedAt = new Date().toISOString(); return T("# WiCAN backup key (mock)\n" + "00".repeat(32) + "\n"); }
    if (path === "/api/backup") return T(JSON.stringify({ wican_backup: 2, device_id: BK_DEV, fw_version: BK_FW, created: "", redacted: /redact=1/.test(full || ""), parts: {} }));
    if (method === "POST" && path === "/api/backup/copies/refresh") { state.backupRefreshes++; state.backup.copiesRefreshed = new Date().toISOString(); state.backup.held = false; return J({ ok: true, written: state.backup.sd ? ["internal", "sd"] : ["internal"] }); }
    const bm = path.match(/^\/api\/backup\/copies\/(internal|sd)$/);
    if (bm && method === "GET") {
      if (bm[1] === "sd" && !state.backup.sd) return J({ error: "no SD card" }, 409);
      const kind = bm[1] === "sd" && state.backup.sdDeviceId && state.backup.sdDeviceId !== BK_DEV ? "local_sd_other" : "local_internal";
      state.backupStaged = bkManifest(kind, bm[1]); return J(state.backupStaged);
    }
    if (method === "POST" && path === "/api/backup/inspect") {
      const name = ((full || "").match(/[?&]name=([^&]*)/) || [])[1];
      state.backupStaged = bkManifest(state.backup.inspectAs, "file", name ? decodeURIComponent(name) : "wican-" + BK_DEV + "-2026-10-11.json");
      return J(state.backupStaged);
    }
    if (method === "POST" && path === "/api/backup/unlock") {
      if (!state.backupStaged) return J({ error: "nothing staged" }, 409);
      if (!body || !/^[\s#].*|^[0-9a-f]{64}/i.test(String(body.key || ""))) return J({ error: "not a key file" }, 400);
      state.backupUnlocks++;
      const kind = state.backupStaged.source === "file" ? "enc_other_open" : "local_sd_other";
      state.backupStaged = bkManifest(kind, state.backupStaged.source, state.backupStaged.name); return J(state.backupStaged);
    }
    if (method === "POST" && path === "/api/backup/restore") {
      if (!state.backupStaged) return J({ error: "nothing staged" }, 409);
      if (state.backupStaged.locked || state.backupStaged.refused) return J({ error: "the backup cannot be restored" }, 409);
      state.backupRestores.push(body); const restored = (body && body.include) || Object.keys(state.backupStaged.parts);
      if (restored.includes("settings")) state.backup.held = false;   /* the user chose: a held copy follows again */
      state.backupStaged = null; return J({ restored, reboot: true });
    }
    if (method === "DELETE" && path === "/api/backup/staged") { state.backupStaged = null; return J({ ok: true }); }

    /* settings values + schema */
    let m = path.match(/^\/api\/settings\/([a-z0-9_]+)\/schema$/);
    if (m) return S[m[1]] ? J(S[m[1]].schema) : J({ error: "unknown component" }, 404);
    m = path.match(/^\/api\/settings\/([a-z0-9_]+)$/);
    if (m) {
      const c = m[1];
      if (!S[c]) return J({ error: "unknown component" }, 404);
      /* what the device hides since 2026-12-03 without a name that says so (api_http_util.c SECRET_KEYS): served as
         "" (the passkey, a number, as null); the same value sent back keeps the stored one; a key left out of the
         save takes its default, as every key does on the device (a full replace) */
      const HIDDEN = { ble_manager: { passkey: 123456 }, espnetlink: { sim_pin: "" }, ha_webhooks: { url: "", url2: "" } }[c] || {};
      if (method === "PUT") {
        const next = { ...body };
        for (const k of Object.keys(HIDDEN)) {
          if (!(k in next)) next[k] = HIDDEN[k];
          else if (next[k] === "" || next[k] === null) next[k] = S[c].values[k];
        }
        /* the device's own rule (ble_manager on_validate, 2026-12-04): Bluetooth on with the factory passkey */
        if (c === "ble_manager" && next.enabled && next.passkey === 123456) {
          state.bleKeyRefused = (state.bleKeyRefused || 0) + 1;
          return J({ error: "Bluetooth needs a passkey of your own: 123456 is the factory passkey, choose another 6-digit number" }, 400);
        }
        /* led_manager: the schema's refusal of a brightness outside 1..100 (2026-12-16) */
        if (c === "led_manager" && "brightness" in next) {
          const b = next.brightness;
          if (!Number.isInteger(b)) return J({ error: "brightness: expected integer" }, 400);
          if (b < 1) return J({ error: "brightness: below minimum 1" }, 400);
          if (b > 100) return J({ error: "brightness: above maximum 100" }, 400);
        }
        /* the device's own rule (led_manager on_validate, 2026-12-15): the sentence names the row */
        if (c === "led_manager" && Array.isArray(next.status)) {
          const bad = next.status.findIndex((r) => ![r.r, r.g, r.b].every((v) => Number.isInteger(v) && v >= 0 && v <= 255));
          if (bad >= 0) return J({ error: "status row " + (bad + 1) + " (" + next.status[bad].name + "): r must be 0..255" }, 400);
          const nw = next.status.findIndex((r) => !Array.isArray(r.when) || r.when.some((x) => !x || typeof x.value !== "string"));
          if (nw >= 0) return J({ error: "status row " + (nw + 1) + " (" + next.status[nw].name + '): when: condition 1: no "value"' }, 400);
        }
        state.puts = (state.puts || 0) + 1; state.lastPut = { component: c, body: { ...body } }; S[c].values = next; S[c].pending = true; return J({ changed: true });
      }
      const served = { ...S[c].values };
      for (const k of Object.keys(HIDDEN)) if (k in served) served[k] = typeof served[k] === "number" ? null : "";
      return J({ ...served, degraded: false, pending_reboot: false });
    }

    /* a probe presets window.__mockPreset.profiles = [cars...] to serve its own published list (2026-10-27, the passive-filters probe) */
    if (path.endsWith("/vehicle_profiles.json") && Array.isArray((window.__mockPreset || {}).profiles)) return J({ cars: window.__mockPreset.profiles });
    /* the Leaf ZE1 (2018-) heads the list (2026-10-27): the first published profile with passive CAN filters, two of its PIDs, its three filters as published */
    if (path.endsWith("/vehicle_profiles.json")) return J({"cars": [{"car_model": "Nissan: Leaf ZE1 (2018-)", "init": "ATSP6;ATST96;ATFCSH79B;ATFCSD300000;ATFCSM1;", "pids": [{"pid": "21018", "parameters": [{"name": "SOC", "expression": "[B39:B41]/10000", "unit": "%", "class": "battery"}, {"name": "HV_V", "expression": "[B22:B23]/100", "unit": "V", "class": "voltage"}, {"name": "HV_A", "expression": "[S4:S7]/1024", "unit": "A", "class": "current"}, {"name": "LV_V", "expression": "B11*0.08", "unit": "V", "class": "voltage"}, {"name": "BATT_CAPACITY", "expression": "[B36:B38]/10000", "unit": "Ah", "class": "none"}]}, {"pid": "2161", "parameters": [{"name": "SOH", "expression": "[B6:B7]/100", "unit": "%", "class": "none"}]}], "filters": [{"frame_id": "0x284", "monitor_ms": 500, "parameters": [{"name": "SPEED", "expression": "[B4:B5]/98", "unit": "km/h", "class": "speed"}]}, {"frame_id": "0x1DA", "monitor_ms": 500, "parameters": [{"name": "DM_F_RPM", "expression": "[S4:S5]/2", "unit": "rpm", "class": "none", "min": "-10100", "max": "10100"}]}, {"frame_id": "0x5C5", "monitor_ms": 500, "parameters": [{"name": "ODOMETER", "expression": "[B1:B3]", "class": "distance", "unit": "km", "min": "0"}]}]}, {"car_model": "AAA: Generic", "init": "ATSP6;", "pids": [{"pid": "010C1", "parameters": [{"name": "EngineRPM", "expression": "[B3:B4]*0.25", "unit": "RPM", "class": "frequency"}]}, {"pid": "010D1", "parameters": [{"name": "VehicleSpeed", "expression": "B3", "unit": "km/h", "class": "speed"}]}, {"pid": "01051", "parameters": [{"name": "Coolant", "expression": "B3-40", "unit": "°C", "class": "temperature"}]}, {"pid": "012F1", "parameters": [{"name": "FuelLevel", "expression": "B3/2.55", "unit": "%", "class": "none"}]}, {"pid": "010F1", "parameters": [{"name": "IntakeAirTemp", "expression": "B3-40", "unit": "°C", "class": "temperature"}]}, {"pid": "01111", "parameters": [{"name": "Throttle", "expression": "B3/2.55", "unit": "%", "class": "none"}]}, {"pid": "01101", "parameters": [{"name": "MAF", "expression": "[B3:B4]*0.01", "unit": "g/s", "class": "none"}]}, {"pid": "010A1", "parameters": [{"name": "FuelPressure", "expression": "B3*3", "unit": "kPa", "class": "pressure"}]}, {"pid": "01061", "parameters": [{"name": "ShortTermFuelTrim", "expression": "(B3/1.28)-100", "unit": "%", "class": "none"}]}, {"pid": "01A61", "parameters": [{"name": "Odometer", "expression": "[B3:B6]", "unit": "km", "class": "distance"}]}]}, {"car_model": "Hyundai: Ioniq2017", "init": "ATSP6;ATSH7E4;ATST96;", "pids": [{"pid": "21057", "parameters": [{"name": "SOC_DISPLAY", "expression": "B39/2", "unit": "%", "class": "battery"}, {"name": "SOH", "expression": "[B33:B34]/10", "unit": "%", "class": ""}]}, {"pid": "2101", "parameters": [{"name": "SOC_BMS", "expression": "B09/2", "unit": "%", "class": "battery"}, {"name": "Charger_Connected", "expression": "B14:5", "unit": "", "class": ""}, {"name": "Charging", "expression": "B14:7", "unit": "", "class": ""}, {"name": "HV_Charger_Connected", "expression": "B14:6", "unit": "", "class": ""}]}]}, {"car_model": "Kia/Hyundai: Niro/Soul/Kona", "init": "ATST96;", "pids": [{"pid_init": "ATSH7E4;", "pid": "2201019", "parameters": [{"name": "SOC_BMS", "expression": "B10/2", "unit": "%", "class": "battery"}, {"name": "Max_REGEN", "expression": "[B11:B12]/100", "unit": "kW", "class": "power"}, {"name": "Max_Power", "expression": "[B13:B14]/100", "unit": "kW", "class": "power"}, {"name": "Batt_Current", "expression": "(65536-([B17:B18]))/10", "unit": "A", "class": "current"}, {"name": "HV_Volts", "expression": "[B19:B20]/10", "unit": "V", "class": "voltage"}, {"name": "HV_Power", "expression": "([B19:B20]/10)*((65536-([B17:B18]))/10)", "unit": "W", "class": "power"}, {"name": "Batt_MaxT", "expression": "B21", "unit": "°C", "class": "temperature"}, {"name": "Batt_MinT", "expression": "B22", "unit": "°C", "class": "temperature"}, {"name": "Batt_Temp_1", "expression": "B23", "unit": "°C", "class": "temperature"}, {"name": "Batt_Temp_2", "expression": "B25", "unit": "°C", "class": "temperature"}, {"name": "Batt_Temp_3", "expression": "B26", "unit": "°C", "class": "temperature"}, {"name": "Batt_Temp_4", "expression": "B27", "unit": "°C", "class": "temperature"}, {"name": "Batt_InletT", "expression": "B30", "unit": "°C", "class": "temperature"}, {"name": "Max_Cell_V", "expression": "B31/50", "unit": "V", "class": "voltage"}, {"name": "Max_Cell_V_No", "expression": "B33", "unit": "none", "class": "none"}, {"name": "Min_Cell_V", "expression": "B34/50", "unit": "V", "class": "voltage"}, {"name": "Min_Cell_V_No", "expression": "B35", "unit": "none", "class": "none"}, {"name": "Aux_Batt_Volts", "expression": "B38*0.1", "unit": "V", "class": "voltage"}]}, {"pid_init": "ATSH7E4;", "pid": "2201057", "parameters": [{"name": "SOH", "expression": "[B34:B35]/10", "unit": "%", "class": "battery"}, {"name": "SOC_D", "expression": "B41/2", "unit": "%", "class": "battery"}, {"name": "Min_Cell_Det_No", "expression": "B39", "unit": "none", "class": "none"}, {"name": "Max_Cell_Det_No", "expression": "B36", "unit": "none", "class": "none"}, {"name": "Min_Cell_Det", "expression": "[B37:B38]/10", "unit": "%", "class": "battery"}]}, {"pid_init": "ATSH7E2;", "pid": "21014", "parameters": [{"name": "GearSelector_Raw", "expression": "B10", "unit": "none", "class": "none"}, {"name": "Speed_Vehicle", "expression": "[B19:B20]/100", "unit": "%", "class": "battery"}, {"name": "Car_Ready", "expression": "B26:3", "unit": "none", "class": "none"}, {"name": "Car_ParkBreak", "expression": "B26:5", "unit": "none", "class": "none"}]}]}]});
    /* the public list's parameter names (2026-12-15, the Share dialog): the names' shape and
       the entries used here are the published ones, not all 346 of them. A probe serves its
       own with __mockPreset.params, and null there = a browser without the internet */
    if (path.endsWith("/.vehicle_profiles/params.json")) {
      const own = (window.__mockPreset || {}).params;
      if (own === null) throw new TypeError("Failed to fetch");
      if (own) return J(own);
      const e = (description, unit, cls, min, max) => ({ description, settings: { unit, class: cls, ...(min != null ? { min } : {}), ...(max != null ? { max } : {}) } });
      const o = { HV_A: e("High Voltage Current", "A", "current"), HV_AH_CHARGED: e("Cumulative Charge Current", "Ah", "none", "0", "1000000"), HV_C_DIFF: e("Battery Cell Voltage Deviation", "V", "battery", "0", "4") };
      for (let i = 1; i <= 192; i++) { const n = String(i).padStart(3, "0"); o["HV_C_V_" + n] = e("Cell Voltage " + n, "V", "battery", "0", "10"); }
      Object.assign(o, { HV_C_V_MAX: e("HV Battery Highest cell voltage", "V", "voltage"), HV_C_V_MIN: e("HV Battery Lowest cell voltage", "V", "voltage") });
      for (let i = 1; i <= 35; i++) o["HV_T_" + i] = e("HV Battery Temperature " + i, "\u00b0C", "temperature");
      Object.assign(o, { HV_V: e("High Voltage Voltage", "V", "voltage"), HV_W: e("High Voltage Power in watts", "W", "power"), KWH_CHARGED: e("Total kWh Charged (Cumulative Energy Charged)", "kWh", "energy", "0", "1000000"), LV_V: e("12V Battery Voltage", "V", "voltage"),
        SOC: e("State Of Charge", "%", "battery", "0", "100"), SOH: e("EV Battery State of Health", "%", "none", "0", "105"), SPEED: e("Vehicle Speed", "km/h", "speed") });
      return J(o);
    }
    /* the release notes on the release server (2026-11-02): the page fetches the
       snapshot's notes_url itself; the shim answers any notes file under that tree */
    if (path.startsWith("/meatpiHQ/meatpi-devices/main/") && path.endsWith(".md")) return T(FW_NOTES);
    if (FIXED[path]) return FIXED[path](full || path, method, body);   /* a few mutate on method + body */
    return J({ error: "mock: " + method + " " + path + " not implemented" }, 404);
  }

  /* XMLHttpRequest over the same mock: pages that want upload progress use XHR */
  window.XMLHttpRequest = class {
    constructor() { this.upload = {}; this.status = 0; this.responseText = ""; }
    open(m, u) { this._m = m; this._u = u; }
    setRequestHeader() {}
    send(body) {
      const rel = String(this._u).replace(/^https?:\/\/[^/]+/, "");
      Promise.resolve(handle(rel.split("?")[0], { method: this._m, body }, rel))
        .then(async (r) => {
          if (this.upload.onprogress) this.upload.onprogress({ lengthComputable: true, loaded: 1, total: 1 });
          this.status = r.status || 200; this.responseText = r.text ? await r.text() : "";
          if (this.onload) this.onload();
        })
        .catch((e) => { if (this.onerror) this.onerror(e); });
    }
  };
  window.__mockState = state;   /* probes read counters (gate calls) and set the active log file */
  window.__mockSettings = S;    /* probes read what a page staged / PUT (values per component) */
  window.fetch = (url, opts) => {
    /* a countdown that ran out: the device is asleep and answers nothing */
    const sp = state.sleepPending;
    if (sp && sp.t0 && Date.now() >= sp.t0 + sp.in_s * 1000) state.asleep = true;
    if (state.asleep) return Promise.reject(new TypeError("mock: the device is asleep"));
    const u = String(url);
    /* another origin (the mDNS link wican_<id>.local, or the address the
       connection test returned) is another device-side door: the reconnect
       screen probes them with no-CORS fetches */
    if (/^http:\/\/(wican_[0-9a-f]+\.local|\d+\.\d+\.\d+\.\d+)(:\d+)?(\/|$)/i.test(u) && new URL(u).host !== location.host) {
      state.linkProbes = (state.linkProbes || 0) + 1;
      return state.linkAnswers ? Promise.resolve({ ok: false, status: 0, type: "opaque", headers: { get: () => null }, json: async () => { throw new TypeError("opaque"); }, text: async () => "" })
        : Promise.reject(new TypeError("mock: " + u + " is out of reach"));
    }
    /* asked without following a redirect: only the page's look for a unit that sends it on to https does that */
    if (opts && opts.redirect === "manual") state.manualAsks++;
    if (state.offline) return Promise.reject(new TypeError("mock: the page's origin is out of reach"));
    if (state.https && state.https.sent_on) {
      state.sentOnAsks++;
      return opts && opts.redirect === "manual"
        ? Promise.resolve({ ok: false, status: 0, type: "opaqueredirect", headers: { get: () => null }, json: async () => { throw new TypeError("opaque"); }, text: async () => "" })
        : Promise.reject(new TypeError("mock: sent on to https, where a page in clear may not follow"));
    }
    const path = u.startsWith("http") ? new URL(u).pathname + (new URL(u).search || "") : u;
    const clean = path.split("?")[0];
    return Promise.resolve(handle(clean, opts, path));
  };

  /* ---- WebSocket mock: /ws/can emits slcan frames; others stay quiet ---- */
  window.WebSocket = class {
    constructor(url) {
      this.url = String(url); this.readyState = 0; this._timers = [];
      if (this.url.includes("/ws/can")) state.wsCanOpened = (state.wsCanOpened || 0) + 1;   /* the monitor must not open one until Connect */
      setTimeout(() => {
        /* state.wsCanRefuse: the channel is disabled on the device (handshake refused) */
        if (state.wsCanRefuse && this.url.includes("/ws/can")) { this.readyState = 3; this.onclose && this.onclose({}); return; }
        this.readyState = 1; this.onopen && this.onopen({}); this._start();
      }, 60);
    }
    _start() {
      if (this.url.includes("/ws/can")) {
        /* state.wsCanPeriod: ms between frames (read when the socket opens); every
           10th frame is a remote frame; the first four bytes are letters so the
           monitor's ASCII column shows something readable */
        const ids = ["123", "2C4", "3E8", "18DAF110"];
        let n = 0;
        this._timers.push(setInterval(() => {
          if (!this.onmessage) return;
          n++;
          if (n % 10 === 0) { this.onmessage({ data: "r7DF0\r" }); return; }
          const id = ids[n % ids.length];
          const dlc = 8; let data = "";
          for (let i = 0; i < dlc; i++) data += (i < 4 ? 0x41 + ((n + i) % 26) : (Math.random() * 256 | 0)).toString(16).padStart(2, "0").toUpperCase();
          const f = (id.length > 3 ? "T" : "t") + id + dlc + data;
          this.onmessage({ data: f + "\r" });
        }, state.wsCanPeriod || 120));
      }
      if (this.url.includes("/ws/cli")) {
        setTimeout(() => this.onmessage && this.onmessage({ data: "WiCAN preview console (mock)\r\nwican> " }), 150);
      }
    }
    send(d) {
      if (this.url.includes("/ws/can")) (state.wsSent = state.wsSent || []).push(String(d));   /* the monitor's transmit */
      if (this.url.includes("/ws/cli") && this.onmessage) {
        setTimeout(() => this.onmessage({ data: "(preview: no device)\r\nwican> " }), 80);
      }
    }
    close() { this._timers.forEach(clearInterval); this.readyState = 3; this.onclose && this.onclose({}); }
  };

  console.log("[wican-preview] mock api installed:", Object.keys(S).length, "components");
})();
