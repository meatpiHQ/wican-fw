/* Probe (2026-12-05, the EU cybersecurity list's items C2 to C4): HTTPS on
   All Settings > Web server. The unit answers at https:// too, with a
   certificate it made for itself; the page shows whether its own connection
   is encrypted, offers the way over ("Open over https"), and shows the
   certificate's SHA-256 fingerprint to compare with what the browser shows in
   its warning (a bubble says why, a button copies it). Two settings sit above
   them: "HTTPS" and "Plain http from the home network". The Submit dialog says
   what a change of them means for the data. A page in clear that the unit
   sends on to https moves to the https address by itself.

   Claims: the two rows sit between the settings and "Admin password"; the
   link and the Copy button end at the right edge of their rows on a desktop
   and on a phone, and the group adds nothing to the page's width; the line
   says off / did not start / opened in clear / encrypted; the link names
   another port than 443; no fingerprint row without a fingerprint; no row at
   all on a firmware without HTTPS; nothing is staged by looking; the four
   Submit notes with their colours; the follow to https keeps the address,
   asks once in 15 s at most and never while the unit answers.

   Layout and navigation are part of the claim, which jsdom does not do: this
   probe drives the page in Chrome (playwright) over the mock API, served from
   a local http server (the page has to have an http address to be "in clear").

   python make_preview.py && node probe_https.mjs [--page <preview.html>] [--shots <dir>]
   ->  HTTPS PROBE PASS */
import { createRequire } from "node:module";
import { createServer } from "node:http";
import { mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { chromium } = createRequire(join(here, "package.json"))("playwright");
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : d; };
const HTML = readFileSync(arg("--page", join(here, "preview.html")));
const SHOTS = arg("--shots", "");
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };

const FP = "3A:7F:0C:91:E4:5B:D2:68:1F:A0:47:C3:9E:25:B6:0D:F8:72:4A:E1:5C:93:0B:D7:6E:14:A9:CF:38:82:5D:F0";
const SECURE = "https://wican.test";              /* the page as it is over https (answered by the probe) */

/* the page in clear: one file, served from this machine */
const server = createServer((q, s) => {
  if (q.url.split("?")[0] === "/") { s.writeHead(200, { "Content-Type": "text/html; charset=utf-8" }); s.end(HTML); }
  else { s.writeHead(404); s.end(); }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const CLEAR = "http://127.0.0.1:" + server.address().port;

const browser = await chromium.launch({ channel: "chrome" });
const errors = [];

/* a page with its own mock scene. `https` = the preset of the state (null = a
   firmware without HTTPS), `values` = the stored settings of the group */
async function open(base, hash, { https, values, width = 1280, height = 900 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, ignoreHTTPSErrors: true });
  await ctx.route(SECURE + "/**", (r) => r.fulfill({ status: 200, contentType: "text/html; charset=utf-8", body: HTML }));
  /* where a page that follows to https lands: no unit is there, the probe answers */
  await ctx.route("https://127.0.0.1/**", (r) => r.fulfill({ status: 200, contentType: "text/html", body: "<title>over https</title>" }));
  try { await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: CLEAR }); } catch { /* not asked for by this browser */ }
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
  /* an argument that is not set arrives as null, which is a preset of its own: told apart by `given` */
  await page.addInitScript(([given, t, v]) => {
    window.__mockPreset = given ? { https: t } : {};
    window.__probeValues = v || null;
  }, [https !== undefined, https === undefined ? null : https, values || null]);
  await page.goto(base + "/" + hash);
  return page;
}
async function scene(opts = {}, base = CLEAR) {
  const page = await open(base, "#/allsettings", opts);
  await page.waitForSelector("#view button.legend");
  page.widthBefore = await page.evaluate(() => document.documentElement.scrollWidth);
  await page.evaluate(() => { if (window.__probeValues) Object.assign(window.__mockSettings.http_server_manager.values, window.__probeValues); });
  await page.locator("#view button.legend", { has: page.locator("h3", { hasText: /^Web server$/ }) }).click();
  await page.waitForFunction(() => [...document.querySelectorAll("#view .frow > label")].some((l) => l.textContent.trim() === "Admin password"));
  await sleep(250);                               /* the feet are appended with the rows */
  return page;
}
const section = (page) => page.locator(".section", { has: page.locator("h3", { hasText: /^Web server$/ }) });
const shot = async (page, name) => { if (SHOTS) await section(page).screenshot({ path: join(SHOTS, name) }); };

/* the group as the page shows it */
const view = (page) => page.evaluate(() => {
  const sec = [...document.querySelectorAll("#view .section")].find((s) => (s.querySelector("h3") || {}).textContent === "Web server");
  const labels = [...sec.querySelectorAll(".frow > label")].map((l) => l.textContent.trim());
  const line = sec.querySelector("[data-https]"), go = sec.querySelector("[data-httpsgo]"), fp = sec.querySelector("[data-httpsfp]");
  const edge = (el) => { if (!el) return null; const ctl = el.closest(".ctl").getBoundingClientRect(), r = el.getBoundingClientRect();
    return { atRight: Math.abs(r.right - ctl.right) <= 1.5, inside: r.left >= 0 && r.right <= window.innerWidth + 0.5, w: Math.round(r.width) }; };
  const copy = fp ? [...fp.closest(".ctl").querySelectorAll("button")].find((b) => b.textContent.trim() === "Copy") : null;
  const lineRow = line ? line.closest(".frow") : null, fpRow = fp ? fp.closest(".frow") : null;
  return {
    labels, line: line ? line.textContent.trim() : null, lineLabel: lineRow ? lineRow.querySelector(":scope > label").textContent.trim() : null,
    go: go ? { text: go.textContent.trim(), href: go.getAttribute("href"), ...edge(go), beside: go.getBoundingClientRect().left >= line.getBoundingClientRect().right - 0.5 } : null,
    fp: fp ? { text: fp.textContent, label: fpRow.querySelector(":scope > label").textContent.trim(), inside: edge(fp).inside,
      lines: Math.round(fp.getBoundingClientRect().height / parseFloat(getComputedStyle(fp).lineHeight || "16")) } : null,
    copy: copy ? edge(copy) : null,
    width: document.documentElement.scrollWidth,
    dirty: window.eval("store").dirty.size, pending: window.eval("store").pending.size,
  };
});
const toastText = async (page, re) => { try { return await page.locator("#toasts .toast", { hasText: re }).first().textContent({ timeout: 3000 }); } catch { return null; } };

/* stage a change in the group: the switch "HTTPS", the choice "Plain http ..." */
const row = (page, label) => page.evaluateHandle((l) => {
  const sec = [...document.querySelectorAll("#view .section")].find((s) => (s.querySelector("h3") || {}).textContent === "Web server");
  return [...sec.querySelectorAll(".frow")].find((r) => { const lb = r.querySelector(":scope > label"); return lb && lb.textContent.trim() === l; }) || null;
}, label);
async function flip(page, label) { const r = await row(page, label); await r.evaluate((el) => el.querySelector('input[type="checkbox"]').click()); }
async function choose(page, label, value) {
  const r = await row(page, label);
  await r.evaluate((el, v) => { const s = el.querySelector("select"); s.value = v; s.dispatchEvent(new Event("input", { bubbles: true })); s.dispatchEvent(new Event("change", { bubbles: true })); }, value);
}
/* Submit as far as its dialog: the notes under "What this changes for your data", then Cancel */
async function notes(page, name) {
  await page.locator("#submitbtn").click();
  await sleep(400);
  const out = await page.evaluate(() => { const blk = document.querySelector("#modal-root [data-protect]");
    return blk ? [...blk.querySelectorAll("[data-pnote]")].map((n) => ({ kind: n.dataset.pnote, what: n.querySelector("b").textContent, text: n.textContent })) : []; });
  if (SHOTS && name) await page.screenshot({ path: join(SHOTS, name) });
  const no = page.locator("#modal-root .acts button", { hasText: /Cancel/ });
  if (await no.count()) await no.first().click();
  await sleep(200);
  return out;
}
const find = (list, re) => list.find((n) => re.test(n.what));
const ours = (list) => list.filter((n) => /HTTPS|Plain http/.test(n.what));

try {
  /* ---- 1. HTTPS on, the page opened in clear: the rows, the link, the fingerprint ---- */
  let page = await scene();
  let v = await view(page);
  check("the group's rows in order: the three settings, Encrypted connection, Certificate fingerprint, then the password and the tokens",
    v.labels.join("|") === "Require a password|HTTPS|Plain http from the home network|Encrypted connection|Certificate fingerprint|Admin password|App tokens", v.labels);
  check("the line says that HTTPS is on and that this page was opened in clear", v.line === "HTTPS is on. This page was opened in clear.", v.line);
  check("the link Open over https leads to this address over https, on the page it is on",
    !!v.go && v.go.text === "Open over https" && v.go.href === "https://127.0.0.1/#/allsettings", v.go);
  check("the link ends at the right edge of its row, beside the line", !!v.go && v.go.atRight && v.go.beside && v.go.inside, v.go);
  check("the fingerprint is the unit's, whole: 32 pairs", !!v.fp && v.fp.text === FP && v.fp.text.split(":").length === 32, v.fp && v.fp.text);
  check("the Copy button ends at the right edge of its row", !!v.copy && v.copy.atRight && v.copy.inside, v.copy);
  check("looking stages nothing for Submit", v.dirty === 0 && v.pending === 0, { dirty: v.dirty, pending: v.pending });
  check("the group adds nothing to the page's width on a desktop", v.width <= page.widthBefore, [page.widthBefore, v.width]);
  await shot(page, "https_1_in_clear.png");

  /* the bubble: why a fingerprint */
  const fpRow = await row(page, "Certificate fingerprint");
  /* the button is brought on screen first, as a person does, and the scroll
     is over before the click: a scroll closes a bubble */
  const ibtn = await fpRow.asElement().$("button.ibtn");
  await ibtn.scrollIntoViewIfNeeded();
  await sleep(300);
  await ibtn.click();
  await sleep(200);
  const bub = await page.evaluate(() => { const b = document.querySelector(".ibubble"); if (!b) return null; const r = b.getBoundingClientRect();
    return { title: b.querySelector("b").textContent, text: b.querySelector("p").textContent, fits: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight }; });
  check("the info bubble asks the owner's question and fits the window", !!bub && bub.title === "Is this really my WiCAN?" && bub.fits, bub && { title: bub.title, fits: bub.fits });
  check("it says that the browser warns once, what to compare, and what a match means",
    !!bub && /your browser warns about it once/.test(bub.text) && /compare its SHA-256 fingerprint with this one/.test(bub.text) && /nobody sits in between/.test(bub.text), bub && bub.text);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "https_2_bubble.png") });
  await page.keyboard.press("Escape");
  check("Escape closes the bubble", (await page.locator(".ibubble").count()) === 0);

  /* Copy */
  await section(page).locator("button", { hasText: /^Copy$/ }).click();
  const copied = await toastText(page, /Fingerprint copied|Could not copy/);
  check("Copy says that the fingerprint was copied", !!copied && /Fingerprint copied/.test(copied), copied);
  let clip = null;
  try { clip = await page.evaluate(() => navigator.clipboard.readText()); } catch { /* a browser that does not let a probe read it */ }
  check("what was copied is the fingerprint", clip === null || clip === FP, clip);
  v = await view(page);
  check("copying stages nothing for Submit", v.dirty === 0 && v.pending === 0);
  await page.context().close();

  /* ---- 2. a phone: the buttons stay at the right edge, the fingerprint wraps, the page keeps its width ---- */
  page = await scene({ width: 390, height: 800 });
  v = await view(page);
  check("on a phone the link and the Copy button end at the right edge and stay inside the window",
    !!v.go && v.go.atRight && v.go.inside && !!v.copy && v.copy.atRight && v.copy.inside, { go: v.go, copy: v.copy });
  check("on a phone the fingerprint wraps inside its row", !!v.fp && v.fp.inside && v.fp.lines >= 2, v.fp);
  check("on a phone the group adds nothing to the page's width", v.width <= page.widthBefore, [page.widthBefore, v.width]);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "https_3_phone.png"), fullPage: true });
  await page.context().close();

  /* ---- 3. the page over https: nothing to go over to ---- */
  page = await scene({ https: { secure: true } }, SECURE);
  v = await view(page);
  check("over https the line says that this page is on an encrypted connection", v.line === "This page is on an encrypted connection.", v.line);
  check("over https there is no link to go over, and the fingerprint is still shown", v.go === null && !!v.fp && v.fp.text === FP, { go: v.go });
  await shot(page, "https_4_encrypted.png");
  await page.context().close();

  /* ---- 4. HTTPS off: said so, no link, no fingerprint row ---- */
  page = await scene({ https: { enabled: false, running: false, fingerprint: "", not_after: "" }, values: { https: false } });
  v = await view(page);
  check("HTTPS off: the line says that the page and the API are served in clear only", v.line === "HTTPS is off: the page and the API are served in clear only.", v.line);
  check("HTTPS off: no link, and no fingerprint row without a fingerprint",
    v.go === null && v.fp === null && !v.labels.includes("Certificate fingerprint") && v.labels.includes("Encrypted connection"), v.labels);
  await shot(page, "https_5_off.png");
  await page.context().close();

  /* ---- 5. on, and the server did not start ---- */
  page = await scene({ https: { running: false } });
  v = await view(page);
  check("HTTPS on that did not start: said so, with where to look, and no link to a server that is not there",
    v.line === "HTTPS is on and did not start. The device log says why." && v.go === null, { line: v.line, go: v.go });
  await page.context().close();

  /* ---- 6. another port than 443 is named in the link ---- */
  page = await scene({ https: { port: 8443 } });
  v = await view(page);
  check("a port that is not the scheme's own is named in the link", !!v.go && v.go.href === "https://127.0.0.1:8443/#/allsettings", v.go && v.go.href);
  await page.context().close();

  /* ---- 7. a firmware without HTTPS: no row of it ---- */
  page = await scene({ https: null });
  v = await view(page);
  check("a firmware without HTTPS in its state: neither row, the password and the tokens as before",
    v.line === null && v.fp === null && !v.labels.includes("Encrypted connection") && !v.labels.includes("Certificate fingerprint")
    && v.labels.slice(-2).join("|") === "Admin password|App tokens", v.labels);
  await page.context().close();

  /* ---- 8. the Submit dialog: what a change means for the data ---- */
  page = await scene();
  await flip(page, "HTTPS");
  let ns = await notes(page, "https_6_submit_off.png"), n = find(ns, /^HTTPS is switched off/);
  check("HTTPS on to off: the Submit dialog says so in the warning colours, and that the admin password can then be read on the home network",
    !!n && n.kind === "lower" && /served in clear only/.test(n.text) && /the admin password included/.test(n.text) && ours(ns).length === 1, ns);
  await page.context().close();

  page = await scene({ https: { enabled: false, running: false, fingerprint: "" }, values: { https: false } });
  await flip(page, "HTTPS");
  ns = await notes(page); n = find(ns, /^HTTPS is switched on/);
  check("HTTPS off to on: a plain note, with the certificate warning and the fingerprint to compare",
    !!n && n.kind === "other" && /after the restart/i.test(n.text) && /compare the fingerprint/.test(n.text) && ours(ns).length === 1, ns);
  await page.context().close();

  page = await scene();
  await choose(page, "Plain http from the home network", "redirect");
  ns = await notes(page, "https_7_submit_sent_on.png"); n = find(ns, /^Plain http from your home network and your VPN is sent on to https/);
  check("plain http answered to sent on: a plain note that names what stops working, and what stays in clear",
    !!n && n.kind === "other" && /only speaks http stops working/.test(n.text) && /own Wi-Fi and the USB link are still answered in clear/.test(n.text) && ours(ns).length === 1, ns);
  await page.context().close();

  page = await scene({ https: { plain_http: "redirect" }, values: { plain_http: "redirect" } });
  await choose(page, "Plain http from the home network", "serve");
  ns = await notes(page); n = find(ns, /^Plain http from your home network and your VPN is answered again/);
  check("plain http sent on to answered: the warning colours, and that the admin password can be read again",
    !!n && n.kind === "lower" && /the admin password included/.test(n.text) && ours(ns).length === 1, ns);
  await page.context().close();

  page = await scene({ https: { enabled: false, running: false, fingerprint: "" }, values: { https: false } });
  await choose(page, "Plain http from the home network", "redirect");
  ns = await notes(page);
  check("sent on chosen while HTTPS is off: no note promises a redirect that will not happen", ours(ns).length === 0, ns);
  await page.context().close();

  page = await scene();
  await flip(page, "Require a password");
  ns = await notes(page);
  check("a change of another setting of the group brings no HTTPS note", ours(ns).length === 0 && ns.length >= 1, ns);
  await page.context().close();

  /* ---- 9. the follow to https ---- */
  /* a unit that answers: never asked without following */
  page = await open(CLEAR, "#/status");
  await page.waitForSelector("#view");
  await sleep(7000);
  let asks = await page.evaluate(() => ({ manual: window.__mockState.manualAsks, url: location.href }));
  check("a unit that answers is never asked without following, and the page stays", asks.manual === 0 && asks.url === CLEAR + "/#/status", asks);

  /* a unit that is out of reach: asked once, not on every ping, and the page stays */
  await page.evaluate(() => { window.__mockState.offline = true; });
  await sleep(8000);
  asks = await page.evaluate(() => ({ manual: window.__mockState.manualAsks, url: location.href }));
  check("a unit out of reach is asked once in 15 s, not on every ping, and the page stays where it is", asks.manual === 1 && asks.url === CLEAR + "/#/status", asks);
  await page.context().close();

  /* a unit that sends the page on: the page moves, to the same address over https */
  page = await open(CLEAR, "?probe=1#/settings/bluetooth");
  await page.waitForSelector("#view");
  await sleep(500);
  await page.evaluate(() => { window.__mockState.https.sent_on = true; });
  let landed = null;
  try { await page.waitForURL("https://127.0.0.1/**", { timeout: 9000 }); landed = page.url(); } catch { landed = page.url(); }
  check("a page in clear that is sent on moves to https by itself, the address kept (path, query and page)",
    landed === "https://127.0.0.1/?probe=1#/settings/bluetooth", landed);
  await page.context().close();

  /* a page that is over https already never asks */
  page = await open(SECURE, "#/status", { https: { secure: true } });
  await page.waitForSelector("#view");
  await page.evaluate(() => { window.__mockState.offline = true; });
  await sleep(7000);
  asks = await page.evaluate(() => ({ manual: window.__mockState.manualAsks, url: location.href }));
  check("a page over https never asks: there is nowhere to go over to", asks.manual === 0 && asks.url === SECURE + "/#/status", asks);
  await page.context().close();

  check("no page error in any scene", errors.length === 0, errors.slice(0, 5));
} finally {
  await browser.close();
  server.close();
}
console.log(fails ? "HTTPS PROBE FAIL (" + fails + ")" : "HTTPS PROBE PASS");
