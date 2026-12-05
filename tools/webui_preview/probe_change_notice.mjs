/* Probe (2026-12-05, RED / EN 18031 item F3: UNM-1 and UNM-2): the page tells
   the owner what a change means for his data.

   1. At Submit. A staged change that affects the protection or the privacy
      of personal data (a port opened, the logger switched on, a new
      destination, Bluetooth, the admin password's switch, developer mode,
      ...) is named in the Submit dialog with what changes and what that
      means, before anything is saved. A change that has nothing to do with
      it keeps the plain dialog. The texts come from the stored and the
      staged document alone, so the probe stages documents and reads the
      dialog.
   2. At the next visit. A change that did not come from this browser (an
      app, another computer, the console, the device itself) shows as a chip
      in the header, "N changes since your last visit"; a click lists the
      changes with the new ones marked and what each means. The mark is the
      browser's own (its storage, per device); a browser's first visit shows
      nothing.

   Layout is part of the claim (the dialog and the chip on a phone), which
   jsdom does not do: this probe drives the page in Chrome (playwright) over
   the mock API.

   python make_preview.py && node probe_change_notice.mjs [--page <preview.html>] [--shots <dir>]
   ->  CHANGE NOTICE PROBE PASS */
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { chromium } = createRequire(join(here, "package.json"))("playwright");
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : d; };
const PAGE = pathToFileURL(arg("--page", join(here, "preview.html"))).href;
const SHOTS = arg("--shots", "");
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };

const DEVICE = "14c19f44e349";                  /* the mock's device id: the mark is kept per device */
const KEY = "wican-seen-" + DEVICE;
const YOU = "192.168.80.2";                     /* this browser's address in the mock's log */
const MARKUP = '<img src=x onerror="window.__pwned=1">';
const PLAIN = "Applying these changes restarts WiCAN (~15 s) to take effect. Continue?";
const HEAD = "What this changes for your data";

const browser = await chromium.launch({ channel: "chrome" });
const errors = [];

async function scene(preset = {}, { width = 1280, height = 900, seen } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.addInitScript(({ p, key, mark }) => {
    window.__mockPreset = p;
    if (mark !== undefined && !sessionStorage.getItem("probeMarked")) {   /* once: a reload keeps what the page stored */
      sessionStorage.setItem("probeMarked", "1");
      localStorage.setItem(key, JSON.stringify({ seq: mark }));
    }
  }, { p: preset, key: KEY, mark: seen });
  await page.goto(PAGE + "#/status");
  await page.waitForSelector("#submitbtn");
  await sleep(500);                             /* the start's reads are through */
  return page;
}
/* the stored document of a group gets these values (as a save before this visit would have left them) */
const stored = (page, c, patch) => page.evaluate(async ({ c, patch }) => {
  const v = await window.api("/api/settings/" + c); delete v.degraded; delete v.pending_reboot;
  await window.api("/api/settings/" + c, { method: "PUT", body: { ...v, ...patch } });
}, { c, patch });
/* the page stages the group with these values, as its forms do */
const stage = (page, c, patch) => page.evaluate(async ({ c, patch }) => {
  const v = await window.api("/api/settings/" + c); delete v.degraded; delete v.pending_reboot;
  window.eval("store").stage(c, { ...v, ...patch });
}, { c, patch });
const puts = (page) => page.evaluate(() => window.__mockState.puts || 0);
/* Submit pressed: the dialog as the page shows it */
async function submit(page) {
  await page.locator("#submitbtn").click();
  await page.waitForSelector("#modal-root.on .modal");
  await sleep(120);
  return page.evaluate(() => {
    const m = document.querySelector("#modal-root.on .modal"), r = m.getBoundingClientRect();
    const blk = m.querySelector("[data-protect]");
    return { title: (m.querySelector("h3") || {}).textContent, lead: (m.querySelector("p") || {}).textContent,
      head: blk ? blk.querySelector(":scope > b").textContent : null,
      notes: blk ? [...blk.querySelectorAll("[data-pnote]")].map((n) => ({ kind: n.dataset.pnote, what: n.querySelector("b").textContent, text: n.textContent,
        warn: n.classList.contains("warn") })) : [],
      acts: [...m.querySelectorAll(".acts .btn")].map((b) => ({ text: b.textContent.trim(), off: b.disabled })),
      checkbox: m.querySelectorAll("input[type=checkbox]").length,
      elements: blk ? blk.querySelectorAll("img,script,iframe,a").length : 0,
      fits: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight,
      scrolls: blk ? blk.scrollHeight > blk.clientHeight + 1 : false };
  });
}
const press = async (page, text) => { await page.locator("#modal-root.on .modal .acts .btn", { hasText: text }).click(); await sleep(200); };
/* one staged change, the dialog read, cancelled, the stage dropped */
async function one(page, c, patch, before) {
  if (before) await stored(page, c, before);
  await stage(page, c, patch);
  const d = await submit(page);
  await press(page, "Cancel");
  await page.evaluate(() => window.eval("store").clear());
  return d;
}
const has = (d, what, ...res) => { const n = d.notes.find((x) => x.what === what); return !!n && res.every((re) => re.test(n.text)); };
const kinds = (d) => d.notes.map((n) => n.kind + (n.warn ? "!" : "")).join(",");

const T = 1796374990;
const rec = (seq, event, via, who, detail, extra = {}) =>
  ({ seq, class: "change", event, via, who, detail, time: T + seq, iso: "", boot: 2, uptime_s: 40 + seq, count: 1, span_s: 0, ...extra });
const access = (seq, who) => ({ seq, class: "access", event: "login", via: "http", who, detail: "", time: T + seq, iso: "", boot: 2, uptime_s: 40 + seq, count: 1, span_s: 0 });
/* newest first; 1 to 5 are the past, the rest came after the mark */
const OLD = [rec(5, "settings", "http", YOU, "wifi_manager"), access(4, YOU), rec(3, "password", "http", YOU, "set"), rec(1, "factory_reset", "button", "", "")];
const NEWER = [
  rec(16, "settings", "http", "10.0.0.77", MARKUP),
  rec(15, "card_format", "console", "", "exfat"),
  rec(14, "settings", "http", "10.0.0.77", "led_manager"),
  rec(13, "settings", "http", YOU, "data_logger"),
  access(12, "10.0.0.77"),
  rec(11, "firmware_installed", "device", "", "6.0.0-beta.19"),
  rec(10, "password", "http", "10.0.0.77", "changed"),
  rec(9, "token_created", "http", "10.0.0.30", "Home Assistant 1a2b3c4d"),
  rec(8, "settings", "http", "10.0.0.77", "ble_manager"),
  rec(7, "developer_mode", "device", "", "on at this start"),
  rec(6, "data_deleted", "http", "10.0.0.77", "dl_1764892800.db"),
];
/* wide: the page is wider with the chip than without it */
const chipOf = (page) => page.evaluate(() => { const el = document.querySelector("#chgnote"); const r = el.getBoundingClientRect();
  const was = el.hidden, w1 = document.documentElement.scrollWidth; el.hidden = true; const w0 = document.documentElement.scrollWidth; el.hidden = was;
  return { shown: !el.hidden, text: el.textContent.trim(), inside: el.hidden || (r.left >= 0 && r.right <= window.innerWidth), wide: w1 > w0 }; });
const markOf = (page) => page.evaluate((k) => { try { return JSON.parse(localStorage.getItem(k)).seq; } catch { return null; } }, KEY);
const reads = (page) => page.evaluate(() => window.__mockState.securityLogReads.slice());
const listOf = (page) => page.evaluate(() => {
  const m = document.querySelector("#modal-root.on .modal");
  if (!m) return null;
  const list = m.querySelector("[data-seclist]"), r = m.getBoundingClientRect();
  return { title: m.querySelector("h3").textContent, tabs: [...m.querySelectorAll(".seg button")].map((b) => b.textContent.trim() + (b.classList.contains("on") ? "*" : "")).join("|"),
    rows: [...list.querySelectorAll("[data-secrec]")].map((d) => ({ seq: +d.getAttribute("data-secrec"), what: d.querySelector("b").textContent,
      fresh: !!d.querySelector("[data-secnew]"), effect: d.querySelector("[data-seceffect]") ? d.querySelector("[data-seceffect]").textContent : null })),
    elements: list.querySelectorAll("img,script,iframe,a").length,
    fits: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight,
    rowsInside: [...list.querySelectorAll("[data-secrec]")].every((d) => { const q = d.getBoundingClientRect(); return q.left >= r.left - 0.5 && q.right <= r.right + 0.5; }) };
});
const recheck = async (page, log, you) => { await page.evaluate(async ({ log, you }) => { window.__mockState.securityLog = log; if (you !== undefined) window.__mockState.securityLogYou = you;
  window.__mockState.securityLogReads.length = 0; await window.changesCheck(); }, { log, you }); await sleep(100); };

try {
  /* ---------------------------------------------------------------- 1. the Submit dialog */
  let page = await scene({ ota: { signing: true } });
  let d;
  check("the two lists of groups are the same groups", await page.evaluate(() => { const a = Object.keys(window.eval("PROTECT")).sort().join(), b = Object.keys(window.eval("PROTECT_GROUPS")).sort().join(); return a === b && a.length > 0; }));

  d = await one(page, "led_manager", { idle_r: 9 });
  check("a change that has nothing to do with the data keeps the plain dialog", d.title === "Submit changes" && d.lead === PLAIN && d.head === null && d.notes.length === 0
    && d.acts.map((a) => a.text).join("|") === "Cancel|Continue", { lead: d.lead, head: d.head });

  d = await one(page, "data_logger", { enabled: true });
  check("the logger switched on: one note under its heading, marked as a change that records more",
    d.head === HEAD && d.notes.length === 1 && kinds(d) === "lower!" && d.lead === "Applying these changes restarts WiCAN (~15 s) to take effect."
    && has(d, "The logger is switched on.", /goes to the SD card/, /not encrypted: whoever takes the card can read them/, /noted in the security log/), d);
  check("the dialog keeps Cancel and Continue and asks for no tick", d.acts.map((a) => a.text + (a.off ? "(off)" : "")).join("|") === "Cancel|Continue" && d.checkbox === 0, d.acts);
  if (SHOTS) { await stage(page, "data_logger", { enabled: true }); await submit(page); await page.screenshot({ path: join(SHOTS, "change_notice_1_submit.png") }); await press(page, "Cancel"); await page.evaluate(() => window.eval("store").clear()); }
  d = await one(page, "data_logger", { enabled: true, can_log: true, autopid_log: "all" }, { enabled: true, can_log: false, autopid_log: "off" });
  check("a logger that is on and records more says what more, each its own note",
    d.notes.length === 2 && kinds(d) === "lower!,lower!" && has(d, "The logger also records the values WiCAN polls from the car.", /SD card/)
    && has(d, "The logger also records the frames of the CAN bus.", /Everything the car sends on the bus/), d.notes.map((n) => n.what));
  d = await one(page, "data_logger", { enabled: false });
  check("the logger switched off is told too, as a change that records less, and says that the files stay",
    d.notes.length === 1 && kinds(d) === "other" && has(d, "The logger is switched off.", /stay until you delete them/), d.notes);
  await stored(page, "data_logger", { enabled: false, can_log: false, autopid_log: "off" });

  const SRV = [{ name: "obd0", proto: "tcp", port: 35000, enabled: true, allow_lan: false }, { name: "slcan0", proto: "tcp", port: 3333, enabled: false, allow_lan: false },
    { name: "udp0", proto: "udp", port: 17, enabled: true, allow_lan: true }];
  const srv = (...ch) => SRV.map((s, i) => ({ ...s, ...(ch[i] || {}) }));
  d = await one(page, "socket_manager", { servers: srv({ allow_lan: true }, { enabled: true }, { enabled: false }) }, { servers: SRV });
  check("ports: one opened to every network, one switched on, one switched off, each named with its number",
    d.notes.length === 3 && kinds(d) === "lower!,lower!,other"
    && has(d, "TCP port 35000 will answer every network WiCAN is on, your home network and your VPN included.", /asks for no password/, /send requests to the car/)
    && has(d, "TCP port 3333 opens.", /a device on WiCAN's own WiFi and USB can read the car's data/)
    && has(d, "UDP port 17 closes.", /Nothing is answered/), d.notes.map((n) => n.what));
  d = await one(page, "socket_manager", { servers: srv({}, {}, { allow_lan: false }) });
  check("a port taken back to WiCAN's own WiFi and USB says who is no longer answered", d.notes.length === 1 && kinds(d) === "other"
    && has(d, "UDP port 17 will answer WiCAN's own WiFi and USB only.", /home network and your VPN are no longer answered/), d.notes);
  d = await one(page, "socket_manager", { servers: srv({ port: 35001 }) });
  check("a port whose number alone changes gets no note", d.notes.length === 0 && d.lead === PLAIN, d.notes);
  d = await one(page, "j2534_server", { enabled: true, allow_lan: true });
  check("the J2534 server follows the same rule", d.notes.length === 1 && has(d, "The J2534 server (TCP port 6809) opens.", /every network WiCAN is on/), d.notes);

  d = await one(page, "log_sinks", { tcp_enabled: true, udp_enabled: true, udp_host: "10.0.0.5", file_enabled: true });
  check("the device log: over TCP, over UDP and to the card are three notes", d.notes.length === 3 && kinds(d) === "lower!,lower!,lower!"
    && has(d, "The device log can be read on TCP port 5515.", /asks for no password/, /WiCAN's own WiFi and USB/)
    && has(d, "The device log is sent to 10.0.0.5 over UDP.", /not encrypted/) && has(d, "The device log is also written to the SD card.", /whoever takes the card/), d.notes.map((n) => n.what));

  d = await one(page, "ble_manager", { enabled: true, passkey: 421337 });
  check("Bluetooth switched on with a new passkey: who can then connect, and that paired phones are forgotten",
    d.notes.length === 2 && kinds(d) === "lower!,other" && has(d, "Bluetooth is switched on.", /in radio range/, /passkey/)
    && has(d, "The Bluetooth passkey changes.", /forgotten and has to pair again/), d.notes.map((n) => n.what));
  d = await one(page, "ble_manager", { tx_power_dbm: 3, passkey: null });
  check("a Bluetooth change that keeps the passkey and the switch gets no note", d.notes.length === 0, d.notes);
  d = await one(page, "ble_manager", { sc_only: false });
  check("Secure Connections switched off says what a listener gets", d.notes.length === 1 && kinds(d) === "lower!" && has(d, "Bluetooth will also pair with phones that cannot do Secure Connections.", /records such a pairing/), d.notes);

  d = await one(page, "wifi_manager", { sta_ssid: MARKUP, ap_password: "new-secret-1" });
  check("a new network on a WiCAN that asks for no password: everyone on it can read and change everything",
    has(d, "WiCAN will join the WiFi network “" + MARKUP + "”.", /ask for no password/, /read and change everything/) && d.notes.find((n) => /join/.test(n.what)).kind === "lower", d.notes.map((n) => n.what));
  check("a network's name is on the page as text: no element was made of it and nothing ran", d.elements === 0 && (await page.evaluate(() => window.__pwned)) === undefined);
  check("a new access point password says who is kept out, and the password is not in the dialog",
    has(d, "The password of WiCAN's own access point changes.", /join it again/) && !d.notes.some((n) => /new-secret-1/.test(n.text)), d.notes.map((n) => n.what));
  d = await one(page, "wifi_manager", { sta_trusted: false }, { sta_ssid: "HomeWiFi", sta_trusted: true });
  check("a network made untrusted says that the page is no longer answered on it", d.notes.length === 1 && kinds(d) === "other" && has(d, "“HomeWiFi” becomes an untrusted network.", /no longer answered/), d.notes);

  d = await one(page, "vpn_manager", { enabled: true }, { enabled: false });
  check("the VPN switched on, on a WiCAN that asks for no password, says so", d.notes.length === 1 && kinds(d) === "lower!" && has(d, "The VPN is switched on.", /which ask for no password/, /every port that is open to every network/), d.notes);

  d = await one(page, "data_destinations", { destinations: [{ name: "cloud", type: "http", enabled: true, url: "http://collector.example.org:8080/in?key=s3cret" },
    { name: "abrp1", type: "abrp", enabled: true, url: "" }, { name: "off1", type: "https", enabled: false, url: "https://x.example.org/" }] }, { destinations: [] });
  check("a new destination names the server, not the whole address, and says when the way there is plain http",
    d.notes.length === 2 && kinds(d) === "lower!,lower!" && has(d, "The car's data is sent to collector.example.org:8080 (destination “cloud”).", /over plain http, which is not encrypted/)
    && has(d, "The car's data is sent to A Better Routeplanner (ABRP) (destination “abrp1”).", /leaves WiCAN for that server\.$/) && !d.notes.some((n) => /s3cret/.test(n.text)), d.notes.map((n) => n.what));
  d = await one(page, "mqtt_manager", { enabled: true, url: "mqtt://broker.local:1883" });
  check("an MQTT broker over mqtt:// is named with the fact that the way is not encrypted", d.notes.length === 1 && has(d, "WiCAN connects to the MQTT broker broker.local:1883.", /not encrypted \(mqtt:\/\/\)/), d.notes);
  d = await one(page, "mqtt_manager", { enabled: true, url: "mqtts://broker.example.org:8883" });
  check("one over mqtts:// is named without it", d.notes.length === 1 && has(d, "WiCAN connects to the MQTT broker broker.example.org:8883.", /goes to that broker\.$/), d.notes);
  d = await one(page, "ha_webhooks", { enabled: true, url: "http://homeassistant.local:8123/api/webhook/abcdef123456" });
  check("pushes to Home Assistant name the server and keep the webhook's id out of the dialog",
    d.notes.length === 1 && has(d, "The car's data is pushed to Home Assistant at homeassistant.local:8123.", /plain http/) && !/abcdef123456/.test(d.notes[0].text), d.notes);

  d = await one(page, "fw_update", { developer_mode: true, enabled: false });
  check("developer mode on and the update check off are two notes", d.notes.length === 2 && kinds(d) === "lower!,lower!"
    && has(d, "Developer mode is switched on.", /did not sign/, /can read everything WiCAN stores/) && has(d, "WiCAN stops checking for updates by itself.", /Check now/), d.notes.map((n) => n.what));

  d = await one(page, "http_server_manager", { auth_enabled: true });
  check("Require a password switched on without a password says that nothing changes until one is set",
    d.notes.length === 1 && kinds(d) === "other" && has(d, "The page and the API will ask for the admin password.", /No password is set yet/), d.notes);

  /* Cancel saves nothing, Continue saves */
  await stage(page, "data_logger", { enabled: true });
  const p0 = await puts(page);
  await submit(page);
  await press(page, "Cancel");
  const p1 = await puts(page);
  await submit(page);
  await press(page, "Continue");
  await sleep(300);
  check("Cancel saves nothing and keeps the change staged, Continue saves the group", p1 === p0 && (await puts(page)) === p0 + 1, { p0, p1, after: await puts(page) });
  await page.context().close();

  /* a WiCAN that asks for the password, and one where developer mode has no say */
  page = await scene({ auth: { required: true, password: "long-enough", session: true } });
  d = await one(page, "http_server_manager", { auth_enabled: false }, { auth_enabled: true });
  check("Require a password switched off says who can then read and change everything", d.notes.length === 1 && kinds(d) === "lower!"
    && has(d, "The page and the API stop asking for the admin password.", /Everyone on a network that reaches WiCAN/, /trip logs/), d.notes);
  d = await one(page, "wifi_manager", { sta_ssid: "Garage" });
  check("a new network on a WiCAN that asks for the password gets no note", d.notes.length === 0, d.notes);
  d = await one(page, "vpn_manager", { enabled: true }, { enabled: false });
  check("the VPN there says that the page is behind the admin password", d.notes.length === 1 && has(d, "The VPN is switched on.", /behind the admin password/), d.notes);
  d = await one(page, "fw_update", { developer_mode: true });
  check("developer mode on a firmware that checks no signature gets no note", d.notes.length === 0, d.notes);
  await page.context().close();

  page = await scene({ auth: { required: true, password: "long-enough", session: true, mandatory: true } });
  d = await one(page, "http_server_manager", { auth_enabled: false }, { auth_enabled: true });
  check("where the password is mandatory its switch has no say and gets no note", d.notes.length === 0, d.notes);
  await page.context().close();

  /* sleep off: the dialog with the tick carries the notes too */
  page = await scene();
  await stage(page, "sleep_manager", { enabled: false });
  await stage(page, "data_logger", { enabled: true });
  d = await submit(page);
  check("with sleep switched off the dialog keeps its warning and its tick, and carries the note",
    d.checkbox === 1 && d.head === HEAD && d.notes.length === 1 && d.acts.map((a) => a.text + (a.off ? "(off)" : "")).join("|") === "Cancel|Submit anyway(off)", d);
  await press(page, "Cancel");
  await page.context().close();

  /* many notes on a phone: the dialog stays on the screen, the notes scroll inside it */
  page = await scene({}, { width: 390, height: 700 });
  await stage(page, "log_sinks", { tcp_enabled: true, udp_enabled: true, udp_host: "10.0.0.5", file_enabled: true });
  await stage(page, "data_logger", { enabled: true });
  await stage(page, "ble_manager", { enabled: true, passkey: 421337 });
  await stored(page, "vpn_manager", { enabled: false });
  await stage(page, "vpn_manager", { enabled: true });
  d = await submit(page);
  check("seven notes on a phone: the dialog fits the screen and the notes scroll inside it", d.notes.length === 7 && d.fits && d.scrolls, { notes: d.notes.length, fits: d.fits, scrolls: d.scrolls });
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "change_notice_2_phone.png") });
  await press(page, "Cancel");
  await page.context().close();

  /* ---------------------------------------------------------------- 2. changes since the last visit */
  page = await scene({ securityLog: OLD });
  let c = await chipOf(page);
  check("a browser's first visit shows no chip and remembers the newest change", !c.shown && (await markOf(page)) === 5, { chip: c, mark: await markOf(page) });
  check("it asked the device for one record for that", (await reads(page)).join("|") === "class=change&limit=1", await reads(page));

  await recheck(page, [...NEWER, ...OLD]);
  c = await chipOf(page);
  /* 16, 15, 14, 11, 10, 9, 8, 7, 6: the changes after the mark that did not come from this browser (13 did; 12 is a sign-in) */
  check("at the next visit the changes from elsewhere are counted in a chip in the header", c.shown && c.text === "9 changes since your last visit" && c.inside && !c.wide, c);
  check("the mark stays until the list was looked at", (await markOf(page)) === 5, await markOf(page));
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "change_notice_3_chip.png") });
  await page.locator("#chgnote").click();
  await page.waitForSelector("#modal-root.on .modal [data-seclist]");
  await sleep(150);
  let v = await listOf(page);
  const by = (seq) => v.rows.find((x) => x.seq === seq) || {};
  check("the chip opens the security log on Changes", !!v && v.title === "Security log" && v.tabs === "All|Sign-ins and refusals|Changes*|Trip data", v && v.tabs);
  check("the changes from elsewhere are marked new, the browser's own and the ones from before are not",
    v.rows.filter((x) => x.fresh).map((x) => x.seq).join(",") === "16,15,14,11,10,9,8,7,6" && !by(13).fresh && !by(5).fresh && !by(3).fresh, v.rows.filter((x) => x.fresh).map((x) => x.seq));
  check("a settings group that protects the data says what it decides", by(8).what === "Settings changed: Bluetooth"
    && by(8).effect === "This group decides whether Bluetooth is on and how phones pair. Have a look at it if the change is not yours.", by(8));
  check("a settings group that does not is new without such a line", by(14).fresh && by(14).effect === null, by(14));
  check("the admin password, an app token and a firmware say what they mean for the data",
    /Whoever knows this password can read and change everything/.test(by(10).effect) && /without the admin password until its token is revoked/.test(by(9).effect)
    && /release notes of this version say what changed/.test(by(11).effect), [by(10).effect, by(9).effect, by(11).effect]);
  check("developer mode, a deleted log file and a format of the card too",
    /did not sign/.test(by(7).effect) && /gone from the SD card/.test(by(6).effect) && /Everything on the SD card was erased/.test(by(15).effect), [by(7).effect, by(6).effect, by(15).effect]);
  check("a record that is not new has no such line", by(13).effect === null && by(5).effect === null && by(1).effect === null);
  check("a group name that is not one is on the page as text", v.elements === 0 && (await page.evaluate(() => window.__pwned)) === undefined && by(16).fresh && by(16).effect === null, by(16));
  check("the list fits the window and its rows stay inside it", v.fits && v.rowsInside, { fits: v.fits, rowsInside: v.rowsInside });
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "change_notice_4_list.png") });
  await page.locator("#modal-root.on .modal .acts .btn", { hasText: "Close" }).click();
  await sleep(150);
  c = await chipOf(page);
  check("after the look the chip is gone and the mark is the newest change", !c.shown && (await markOf(page)) === 16, { chip: c, mark: await markOf(page) });
  await page.reload();
  await page.waitForSelector("#submitbtn");
  await sleep(500);
  await recheck(page, [...NEWER, ...OLD]);
  c = await chipOf(page);
  check("a reload does not bring it back: the mark is kept in the browser", !c.shown && (await markOf(page)) === 16, c);

  /* the browser's own changes alone move the mark without a word */
  await recheck(page, [rec(18, "settings", "http", YOU, "vpn_manager"), rec(17, "password", "http", YOU, "changed"), ...NEWER, ...OLD]);
  c = await chipOf(page);
  check("changes that came from this browser's own address show no chip and move the mark", !c.shown && (await markOf(page)) === 18, { chip: c, mark: await markOf(page) });
  await recheck(page, [rec(19, "token_created", "http", "10.0.0.30", "Home Assistant 9f8e7d6c"), rec(18, "settings", "http", YOU, "vpn_manager"), ...NEWER, ...OLD]);
  c = await chipOf(page);
  check("one change from elsewhere is counted in the singular", c.shown && c.text === "1 change since your last visit", c);
  /* the device stops answering between the chip and the click */
  await page.evaluate(() => { window.__mockState.securityLog = null; });
  await page.locator("#chgnote").click();
  let failed = null;
  try { failed = await page.locator("#toasts .toast", { hasText: /Could not read the security log/ }).first().textContent({ timeout: 3000 }); } catch { /* none */ }
  c = await chipOf(page);
  check("a list that cannot be read says so, and the chip and the mark stay", !!failed && c.shown && (await markOf(page)) === 18 && (await page.locator("#modal-root.on").count()) === 0, { failed, chip: c });

  /* the log started over (a factory reset by somebody): all of the new log is new */
  await recheck(page, [rec(2, "password", "http", "10.0.0.77", "set"), rec(1, "factory_reset", "http", "", "")]);
  c = await chipOf(page);
  check("a log that started over counts all of its changes", c.shown && c.text === "2 changes since your last visit", c);
  await page.context().close();

  /* at the start of the page, with a mark from an earlier visit: the start itself asks */
  page = await scene({ securityLog: [...NEWER, ...OLD] }, { width: 390, height: 800, seen: 5 });
  c = await chipOf(page);
  check("the page asks at its start, and on a phone the chip stays inside the screen and does not widen the page", c.shown && c.text === "9 changes since your last visit" && c.inside && !c.wide, c);
  await page.locator("#chgnote").click();
  await page.waitForSelector("#modal-root.on .modal [data-seclist]");
  await sleep(150);
  v = await listOf(page);
  check("the list fits the phone's screen", v.fits && v.rowsInside && v.rows.filter((x) => x.fresh).length === 9, { fits: v.fits, rowsInside: v.rowsInside });
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "change_notice_5_phone_list.png") });
  await page.context().close();

  /* a firmware that does not say who asks, and one without the log */
  page = await scene({ securityLog: [...NEWER, ...OLD], securityLogYou: null }, { seen: 5 });
  c = await chipOf(page);
  check("a firmware whose log does not say who asks gets no chip, and the mark is left alone", !c.shown && (await markOf(page)) === 5, { chip: c, mark: await markOf(page) });
  await page.context().close();
  page = await scene({ securityLog: null }, { seen: 5 });
  c = await chipOf(page);
  check("a firmware without the security log gets no chip", !c.shown, c);
  await page.context().close();

  /* the mock answers a route that is not there with 404, which Chrome notes on its console */
  const real = errors.filter((e) => !/404/.test(e));
  check("no page error and no console error", real.length === 0, real.slice(0, 3));
} catch (e) {
  check("the probe ran to its end", false, String(e && e.stack || e).slice(0, 700));
} finally {
  await browser.close();
}
console.log(fails ? `CHANGE NOTICE PROBE FAIL (${fails})` : "CHANGE NOTICE PROBE PASS");
process.exit(fails ? 1 : 0);
