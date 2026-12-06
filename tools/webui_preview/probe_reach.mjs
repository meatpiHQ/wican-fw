/* Probe (2026-12-04): who a TCP or UDP port answers. A socket server asks for
   no password, so it answers WiCAN's own WiFi and the USB link, and the home
   network and the VPN only where its `allow_lan` says so. The Connections card
   shows that per row as "Reachable from", with the reason in a bubble; a row
   says how often its port turned somebody away since the last restart
   (/api/sockets, stats.refused_lan); and a choice that is taken back does not
   stay staged behind a select that shows the opposite. Runs over the mock API:
   `python make_preview.py --fresh && node probe_reach.mjs` -> `REACH PROBE PASS`. */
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
const $ = (sel) => d().querySelector(sel), $$ = (sel) => [...d().querySelectorAll(sel)];
const nav = (hash) => { w.location.hash = hash; w.dispatchEvent(new w.Event("hashchange")); };
const store = () => w.eval("store");
const box = (name) => $('#view [data-row="' + name + '"]');
const lanSel = (name) => box(name) && box(name).querySelector('select[data-sel="lan"]');
const setSel = (el, v) => { el.value = v; el.dispatchEvent(new w.Event("change", { bubbles: true })); };
const setNum = (el, v) => { el.value = String(v); el.dispatchEvent(new w.Event("change", { bubbles: true })); };
const staged = (name) => { const p = store().pending.get("socket_manager"); return p && (p.servers || []).find((s) => s.name === name); };
const open = async () => { nav("#/status"); await sleep(300); nav("#/settings/connections"); await sleep(900); };

const BRIDGES = [
  { name: "br_obd", a: "obd", b: "ws_obd", translator: "raw", enabled: true },
  { name: "br_tcp_obd", a: "obd0", b: "obd", translator: "raw", enabled: true },
  { name: "br_usb_obd", a: "usb_obd", b: "obd", translator: "raw", enabled: true },
  { name: "br_slcan", a: "can", b: "slcan0", translator: "slcan", enabled: true },
];
const SERVERS = [
  { name: "obd0", proto: "tcp", port: 35000, enabled: true, allow_lan: false },
  { name: "slcan0", proto: "tcp", port: 3333, enabled: true, allow_lan: true },
  /* switched off, but once opened to every network: a slot a new row takes over */
  { name: "gvret0", proto: "tcp", port: 23, enabled: false, allow_lan: true },
  { name: "udp0", proto: "udp", port: 17, enabled: false, allow_lan: false },
];
const CHANNELS = [
  { name: "ws_obd", path: "/ws/obd", mode: "text", enabled: true },
  { name: "ws_can", path: "/ws/can", mode: "binary", enabled: true },
  { name: "ws_cli", path: "/ws/cli", mode: "text", enabled: true },
];
const resetMock = (S) => {
  S.bridge_manager.values.bridges = BRIDGES.map((b) => ({ ...b }));
  S.socket_manager.values.servers = SERVERS.map((s) => ({ ...s }));
  S.websocket_manager.values.channels = CHANNELS.map((c) => ({ ...c }));
  w.__mockRefusedLan = {};
  store().pending.clear(); store().dirty.clear(); w.eval("renderSubmit()");
};

(async () => {
  await sleep(1200);
  const S = w.__MOCK_SETTINGS__;
  check("mock settings reachable", !!(S && S.bridge_manager && S.socket_manager && S.websocket_manager));
  resetMock(S);

  /* 0. the mock's /api/sockets carries allow_lan and the counter like the firmware */
  const sk = await (await w.fetch("/api/sockets")).json();
  const s0 = (sk.servers || []).find((s) => s.name === "obd0");
  check("/api/sockets: a server carries allow_lan and stats.refused_lan", !!s0 && s0.allow_lan === false && s0.stats && s0.stats.refused_lan === 0, s0);

  /* 1. the rows say who their port answers; a row without a port says nothing */
  await open();
  check("four connections listed", $$("#view .brline").length === 4, $$("#view .brline").length);
  const a = lanSel("br_tcp_obd"), b = lanSel("br_slcan");
  check("TCP 35000 (allow_lan off): WiCAN's own WiFi and USB", !!a && a.value === "0" && a.selectedOptions[0].textContent === "WiCAN's own WiFi and USB", a && a.selectedOptions[0].textContent);
  check("TCP 3333 (allow_lan on): Every network WiCAN is on", !!b && b.value === "1" && b.selectedOptions[0].textContent === "Every network WiCAN is on", b && b.selectedOptions[0].textContent);
  check("the field is labelled Reachable from", !!a && /Reachable from/.test(a.closest(".brf").textContent), a && a.closest(".brf").textContent.slice(0, 40));
  check("the WebSocket and the USB row have no such field", !lanSel("br_obd") && !lanSel("br_usb_obd"));
  check("nothing is staged by opening the page", store().pending.size === 0, [...store().pending.keys()]);
  check("no refused line while nobody was turned away", $$("#view [data-lan-refused]").length === 0);

  /* 2. the bubble says why */
  const ib = box("br_tcp_obd").querySelector(".brf button.ibtn");
  check("an info button sits beside the field", !!ib && ib.getAttribute("aria-label") === "About who can reach this port");
  ib.click(); await sleep(150);
  const bub = $(".ibubble");
  check("the bubble names the reason and the risk", !!bub && /asks for no password/.test(bub.textContent) && /only on a network you trust/.test(bub.textContent), bub && bub.textContent.slice(0, 90));
  ib.click(); await sleep(100);

  /* 3. the choice is staged as allow_lan of that server, and of that one only */
  setSel(lanSel("br_tcp_obd"), "1"); await sleep(250);
  const p1 = store().pending.get("socket_manager");
  check("socket_manager is staged with obd0.allow_lan true", !!staged("obd0") && staged("obd0").allow_lan === true, staged("obd0"));
  check("the other three servers are as stored", !!p1 && p1.servers.length === 4 &&
    ["slcan0", "gvret0", "udp0"].every((n) => JSON.stringify(staged(n)) === JSON.stringify(SERVERS.find((s) => s.name === n))), p1 && p1.servers);
  check("the select shows the staged choice after the re-render", lanSel("br_tcp_obd").value === "1");

  /* 4. taken back: the page must not keep the opposite of what it shows */
  setSel(lanSel("br_tcp_obd"), "0"); await sleep(250);
  check("the select is back at WiCAN's own WiFi and USB", lanSel("br_tcp_obd").value === "0");
  check("a choice that is taken back is not left staged", !staged("obd0") || staged("obd0").allow_lan === false, staged("obd0"));
  check("the servers are as stored again: socket_manager is not staged", !store().pending.has("socket_manager"), store().pending.get("socket_manager"));

  /* 5. closing an open port */
  setSel(lanSel("br_slcan"), "0"); await sleep(250);
  check("TCP 3333 closed to the other networks: slcan0.allow_lan false", !!staged("slcan0") && staged("slcan0").allow_lan === false, staged("slcan0"));

  /* 6. a new row on a new port takes over the slot of a server that is off:
        it must not inherit that server's "every network" */
  resetMock(S); await open();
  $("#view button[data-add]").click(); await sleep(250);
  const nb = $('#view [data-row="new"]');
  check("the added row shows the default: WiCAN's own WiFi and USB", !!nb && nb.querySelector('select[data-sel="lan"]').value === "0");
  setNum(nb.querySelector("input[data-port]"), 3301); await sleep(250);
  const taken = staged("tcp3301");
  check("the new server took the slot of the one that was off", !!taken && taken.port === 3301 && taken.enabled === true && !staged("gvret0"), store().pending.get("socket_manager"));
  check("and is closed to the other networks, as its row shows", !!taken && taken.allow_lan === false, taken);
  const nb2 = $('#view [data-row="new"]');
  check("the row still shows WiCAN's own WiFi and USB", !!nb2 && nb2.querySelector('select[data-sel="lan"]').value === "0");
  setSel(nb2.querySelector('select[data-sel="lan"]'), "1"); await sleep(250);
  check("opened on purpose: tcp3301.allow_lan true", !!staged("tcp3301") && staged("tcp3301").allow_lan === true, staged("tcp3301"));

  /* 7. a row says how often its port turned somebody away */
  resetMock(S);
  w.__mockRefusedLan = { obd0: 3, slcan0: 5 };
  await open();
  const line = box("br_tcp_obd").querySelector("[data-lan-refused]");
  check("TCP 35000: 3 attempts from another network were refused", !!line && line.getAttribute("data-lan-refused") === "3" &&
    /^3 attempts to reach this port from another network were refused since the last restart\./.test(line.textContent) &&
    /Every network WiCAN is on/.test(line.textContent), line && line.textContent);
  check("a port that answers every network shows no such line", !box("br_slcan").querySelector("[data-lan-refused]"));
  check("the line alone stages nothing", store().pending.size === 0, [...store().pending.keys()]);
  w.__mockRefusedLan = { obd0: 1 };
  await open();
  const one = box("br_tcp_obd").querySelector("[data-lan-refused]");
  check("one attempt reads as one", !!one && /^1 attempt to reach this port from another network was refused/.test(one.textContent), one && one.textContent);

  /* 8. All Settings: the server's own switch and the log tail's are there by name */
  resetMock(S);
  nav("#/allsettings"); await sleep(900);
  const head = (t) => $$("#view button.legend").find((x) => (x.querySelector("h3") || {}).textContent === t);
  check("Socket servers is listed under All Settings", !!head("Socket servers"));
  head("Socket servers").click(); await sleep(900);
  check("a server's form has Expose on LAN", /Expose on LAN/.test($("#view").textContent));

  check("no jsdom errors", errs.length === 0, errs.slice(0, 3));
  console.log(fails ? `REACH PROBE FAIL (${fails})` : "REACH PROBE PASS");
  process.exit(fails ? 1 : 0);
})();
