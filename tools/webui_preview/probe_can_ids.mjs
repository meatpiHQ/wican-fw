/* Probe (2026-11-30): the list of CAN IDs of a connection row (Settings > Connections,
   a bridge row's `can_ids`). A row with the CAN bus carries a button, "CAN IDs: All" or
   "CAN IDs: <entries>"; a click opens the field under the row. The list travels with the
   row: it is read from the device, shown, and written back at Submit, and a row that is
   only shown and compiled again must not lose it (until that day the card wrote a row
   back as name, a, b, translator and enabled alone). A list that does not read is said
   under the field in the firmware's own words, opens by itself, and holds the staging
   back. Rows of the OBD chip carry no button. Runs over the mock API:
   `python make_preview.py --fresh && node probe_can_ids.mjs` -> `CAN IDS PROBE PASS`. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const errs = [];
const vc = new VirtualConsole();
vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));

const dom = new JSDOM(html, {
  runScripts: "dangerously", url: "http://wican.local/#/",
  pretendToBeVisual: true, virtualConsole: vc,
  beforeParse(w) {
    w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
    w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
    if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
  },
});
const w = dom.window, d = () => w.document;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; } };
const $$ = (sel) => [...d().querySelectorAll(sel)];
const fire = (el, type) => el.dispatchEvent(new w.Event(type, { bubbles: true }));
const typeIn = (el, v) => { el.value = v; fire(el, "input"); };
const setText = (el, v) => { typeIn(el, v); fire(el, "change"); };
const nav = (hash) => { w.location.hash = hash; w.dispatchEvent(new w.Event("hashchange")); };
const row = (name) => d().querySelector('#view [data-row="' + name + '"]');
const btn = (name) => row(name).querySelector("[data-ids-btn]");
const box = (name) => row(name).querySelector("[data-ids-box]");
const field = (name) => row(name).querySelector("[data-ids]");
const hint = (name) => row(name).querySelector("[data-ids-hint]");
const staged = () => w.eval("store").pending.get("bridge_manager");
const stagedRow = (name) => ((staged() || {}).bridges || []).find((b) => b.name === name);

const BRIDGES = [
  { name: "br_obd", a: "obd", b: "ws_obd", translator: "raw", enabled: true },
  { name: "br_tcp_obd", a: "obd0", b: "obd", translator: "raw", enabled: true },
  { name: "br_slcan", a: "can", b: "slcan0", translator: "slcan", enabled: true, can_ids: "0C0, 1F9, 7E8-7EF" },
  { name: "br_can", a: "can", b: "ws_can", translator: "slcan", enabled: true, can_ids: "" },
];
const SERVERS = [
  { name: "obd0", proto: "tcp", port: 35000, enabled: true },
  { name: "slcan0", proto: "tcp", port: 3333, enabled: true },
];
const CHANNELS = [
  { name: "ws_obd", path: "/ws/obd", mode: "text", enabled: true },
  { name: "ws_can", path: "/ws/can", mode: "binary", enabled: true },
];

(async () => {
  await sleep(1200);
  const S = w.__MOCK_SETTINGS__;
  check("mock settings reachable", !!(S && S.bridge_manager && S.socket_manager && S.websocket_manager));
  S.bridge_manager.values.bridges = BRIDGES.map((b) => ({ ...b }));
  S.socket_manager.values.servers = SERVERS.map((s) => ({ ...s }));
  S.websocket_manager.values.channels = CHANNELS.map((c) => ({ ...c }));

  nav("#/settings/connections");
  await sleep(900);

  /* 1. the button: on rows of the CAN bus only, and it says what is set */
  check("four rows, nothing staged by looking", $$("#view .brline").length === 4 && !staged(), { rows: $$("#view .brline").length });
  check("a row of the CAN bus with a list says how many entries", !!btn("br_slcan") && btn("br_slcan").textContent === "CAN IDs: 3", btn("br_slcan") && btn("br_slcan").textContent);
  check("a row of the CAN bus without a list says All", !!btn("br_can") && btn("br_can").textContent === "CAN IDs: All", btn("br_can") && btn("br_can").textContent);
  check("rows of the OBD chip carry no button", !row("br_obd").querySelector("[data-ids-btn]") && !row("br_tcp_obd").querySelector("[data-ids-btn]"));
  check("the field is closed until asked for", !box("br_slcan") && !box("br_can") && btn("br_can").getAttribute("aria-expanded") === "false");

  /* 2. the list survives a change of something else on its row (the row is compiled
        again as a whole): until 2026-11-30 the card wrote back five keys */
  const port = row("br_slcan").querySelector("[data-port]");
  setText(port, "3334"); await sleep(200);
  check("a row whose port changes keeps its list in what is staged", !!stagedRow("br_slcan") && stagedRow("br_slcan").can_ids === "0C0, 1F9, 7E8-7EF", stagedRow("br_slcan"));
  check("a row without a list is staged without the key", !!stagedRow("br_can") && !("can_ids" in stagedRow("br_can")), stagedRow("br_can"));
  check("the rows of the OBD chip are staged without the key", ["br_obd", "br_tcp_obd"].every((n) => stagedRow(n) && !("can_ids" in stagedRow(n))));

  /* 3. the field: opens under the row, shows the list, counts while typing */
  btn("br_can").click(); await sleep(150);
  check("a click opens the field under that row alone", !!box("br_can") && !box("br_slcan") && btn("br_can").getAttribute("aria-expanded") === "true");
  check("an empty field says that the connection gets every frame", /gets every frame/.test(hint("br_can").textContent), hint("br_can").textContent);
  typeIn(field("br_can"), "280, 18DAF110");
  check("the count follows the typing", /^2 entries of 32/.test(hint("br_can").textContent) && !hint("br_can").classList.contains("err"), hint("br_can").textContent);
  setText(field("br_can"), "  280, 18DAF110 "); await sleep(200);
  check("the list is staged with its row, trimmed", !!stagedRow("br_can") && stagedRow("br_can").can_ids === "280, 18DAF110", stagedRow("br_can"));
  check("the button says 2 and the field stays open", btn("br_can").textContent === "CAN IDs: 2" && !!box("br_can"), btn("br_can").textContent);

  /* 4. a list that does not read: said under the field, the staging held back */
  const before = JSON.stringify(staged());
  typeIn(field("br_can"), "280, XYZ");
  check("a text that is no CAN ID is said while typing", hint("br_can").classList.contains("err") && /'XYZ' is not a CAN ID/.test(hint("br_can").textContent), hint("br_can").textContent);
  setText(field("br_can"), "7F0-900"); await sleep(200);
  check("the range that mixes the two kinds is said in the firmware's words", /'7F0-900' mixes an 11-bit and a 29-bit ID/.test(hint("br_can").textContent), hint("br_can").textContent);
  const warn = $$("#view .banner").map((b) => b.textContent.trim()).join(" | ");
  check("the card says which connection has the bad list", /CAN IDs: '7F0-900' mixes/.test(warn), warn.slice(0, 200));
  check("nothing new is staged while a list does not read", JSON.stringify(staged()) === before);
  check("the button asks for a look", btn("br_can").textContent === "CAN IDs: check" && !!box("br_can"));
  for (const [text, word] of [["300-100", "has its larger ID first"], ["100-", "is not a range"], ["123456789", "is not a CAN ID"], ["20000000", "is not a CAN ID"]]) {
    typeIn(field("br_can"), text);
    check("refused while typing: " + text, hint("br_can").classList.contains("err") && hint("br_can").textContent.includes(word), hint("br_can").textContent);
  }
  typeIn(field("br_can"), "7 07E8 0x7FF 800 000007E8 7E8-7EF,18DAF100-18DAF1FF");
  check("the shapes the firmware takes are taken", /^7 entries of 32/.test(hint("br_can").textContent), hint("br_can").textContent);

  /* 5. Clear: back to everything, the key gone from what is staged */
  setText(field("br_can"), "280"); await sleep(200);
  row("br_can").querySelector("[data-ids-clear]").click(); await sleep(200);
  check("Clear empties the list", btn("br_can").textContent === "CAN IDs: All" && !!stagedRow("br_can") && !("can_ids" in stagedRow("br_can")), stagedRow("br_can"));

  /* 6. an interface changed to the OBD chip: no button, no key; changed back: the list is there again */
  const ifaceSel = row("br_slcan").querySelector('[data-sel="iface"]');
  ifaceSel.value = "obd"; fire(ifaceSel, "change"); await sleep(200);
  const moved = $$("#view [data-row]").find((r) => r.querySelector("[data-port]") && r.querySelector("[data-port]").value === "3334");
  check("a row moved to the OBD chip carries no button and no key", !!moved && !moved.querySelector("[data-ids-btn]") && !((staged().bridges || []).some((b) => b.a === "obd" && "can_ids" in b)));
  const back = moved.querySelector('[data-sel="iface"]');
  back.value = "can"; fire(back, "change"); await sleep(200);
  check("moved back to the CAN bus, its list is there again", (staged().bridges || []).some((b) => b.a === "can" && b.can_ids === "0C0, 1F9, 7E8-7EF"), (staged().bridges || []).map((b) => [b.a, b.can_ids]));

  check("no jsdom errors", errs.length === 0, errs.slice(0, 3));
  console.log(fails ? `CAN IDS PROBE FAIL (${fails})` : "CAN IDS PROBE PASS");
  process.exit(fails ? 1 : 0);
})();
