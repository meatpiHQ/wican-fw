/* Probe (2026-12-04, the EU cybersecurity list's item A1): the factory default mode.
   A device that is not set up opens a setup window that answers the page and
   /api/setup/* and nothing else (`setup` in GET /api/auth/state).

   What the page must do:
   - the form "Set up this WiCAN" over everything and NOTHING asked behind it but
     the two states (the device would answer 403 to all of it);
   - it asks for the Wi-Fi password of WiCAN's own network and the admin password,
     each twice; a password that is too short or typed differently twice is told
     and not sent; what the device refuses (the factory password) is told in the
     device's words;
   - the right passwords are sent once to POST /api/setup/passwords, and the page
     then says "Press the button on WiCAN": nothing is stored before the press;
   - the press (the device's phase turns "stored"): the page says where to go
     next, and asks the device nothing more;
   - a device that has an admin password already (a unit in use that never
     changed its access point password): the Wi-Fi password alone is asked for
     and sent;
   - a page reloaded while the device waits for the button: "Press the button";
   - a store that failed: the form again, with the device's reason;
   - a device that stops answering: the page says what that means, for the
     waiting step and for the form;
   - a device that is set up: no setup form;
   - a phone shows the three forms (setup, first password, login) at its own
     width, the rest of the page at its fixed one (2026-12-18);
   - the first visit after the setup opens Quick Setup, until it is skipped,
     left or finished (2026-12-18).

   Layout is part of the claim (the action button at the right edge, the bubble
   above the form), which jsdom does not do: this probe drives the page in Chrome
   (playwright) over the mock API.

   python make_preview.py && node probe_factory_setup.mjs [--page <preview.html>] [--shots <dir>]
   ->  FACTORY SETUP PROBE PASS */
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { chromium, devices } = createRequire(join(here, "package.json"))("playwright");
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : d; };
const PAGE = pathToFileURL(arg("--page", join(here, "preview.html"))).href;
const SHOTS = arg("--shots", "");
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0, checks = 0;
const check = (n, ok, extra) => { checks++; console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };

const WIFI = "garage door 77", ADMIN = "correct horse 42", FACTORY = "@meatpi#";
const browser = await chromium.launch({ channel: "chrome" });
const errors = [];

async function scene(preset, { width = 1280, height = 900 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  /* the mock's 403 and 400 answers are no page errors: Chrome reports no console
     line for a fetch the mock answers itself */
  /* a preview opened from a file looks for a chunk (/ui/setup.js) on the disk once before
     it uses its own copy: no error of the page */
  page.on("console", (m) => { if (m.type() === "error" && !/ERR_FILE_NOT_FOUND/.test(m.text())) errors.push(m.text()); });
  await page.addInitScript((p) => { window.__mockPreset = p; }, preset);
  await page.goto(PAGE);
  await sleep(700);
  return page;
}
const mock = (page) => page.evaluate(() => ({ posts: window.__mockState.setupPosts.slice(), gated: window.__mockState.setupGated,
  reads: window.__mockState.setupReads, authGated: window.__mockState.authGated, phase: window.__mockState.setup && window.__mockState.setup.phase }));
const setMock = (page, patch) => page.evaluate((p) => { Object.assign(window.__mockState.setup, p.setup || {}); if (p.offline !== undefined) window.__mockState.offline = p.offline; }, patch);
const viewOf = (page) => page.evaluate(() => {
  const box = document.querySelector("#login");
  if (!box) return null;
  const shown = (el) => !!el && !el.hidden && el.getBoundingClientRect().height > 0;
  const form = box.querySelector("form"), press = box.querySelector("[data-press]"), done = box.querySelector("[data-done]");
  const cur = shown(form) ? form : shown(press) ? press : shown(done) ? done : null;
  const rbox = box.getBoundingClientRect();
  const out = { setup: box.hasAttribute("data-setup"), view: cur === form ? "form" : cur === press ? "press" : cur === done ? "done" : "none",
    covers: rbox.left <= 0 && rbox.top <= 0 && rbox.right >= window.innerWidth && rbox.bottom >= window.innerHeight,
    shownCount: [form, press, done].filter(shown).length };
  if (!cur) return out;
  out.title = cur.querySelector("h3").textContent;
  out.text = cur.querySelector("p").textContent;
  const leftEl = cur.querySelector("[data-left]");
  out.left = leftEl ? leftEl.textContent : "";
  const b = cur.querySelector(".acts button");
  if (b) {
    const rb = b.getBoundingClientRect(), rm = cur.getBoundingClientRect(), pad = parseFloat(getComputedStyle(cur).paddingRight);
    out.button = b.textContent.trim();
    out.atRight = Math.abs(rb.right - (rm.right - pad - parseFloat(getComputedStyle(cur).borderRightWidth))) <= 1.5;
    out.inside = rb.right <= window.innerWidth && rb.bottom <= window.innerHeight && rm.left >= 0 && rm.top >= 0;
  }
  if (cur === form) {
    const ins = [...form.querySelectorAll("input[type=password]")].filter((i) => i.getBoundingClientRect().height > 0);
    out.fields = ins.map((i) => i.getAttribute("aria-label"));
    out.note = form.querySelector(".pwnote").textContent;
    out.labels = [...form.querySelectorAll("label")].filter((l) => l.getBoundingClientRect().height > 0).map((l) => l.textContent.trim());
    out.infos = [...form.querySelectorAll("button.ibtn")].filter((i) => i.getBoundingClientRect().height > 0).length;
    out.under = ins.length > 0 && b.getBoundingClientRect().top >= ins[ins.length - 1].getBoundingClientRect().bottom;
    out.apart = ins.every((i, k) => k === 0 || i.getBoundingClientRect().top >= ins[k - 1].getBoundingClientRect().bottom + 4);
    out.wide = ins.every((i) => Math.abs(i.getBoundingClientRect().right - b.getBoundingClientRect().right) <= 1.5);
  }
  return out;
});
const fld = (page, label) => page.locator('#login input[aria-label="' + label + '"]');
const submit = (page) => page.locator("#login form button[type=submit]").click();
async function fill(page, wifi, wifi2, admin, admin2) {
  await fld(page, "New Wi-Fi password").fill(wifi);
  await fld(page, "New Wi-Fi password again").fill(wifi2);
  if (admin !== undefined) {
    await fld(page, "Admin password").fill(admin);
    await fld(page, "Admin password again").fill(admin2);
  }
}

try {
  /* A. a device from the factory: the form, and nothing behind it */
  for (const [name, size] of [["desktop", { width: 1280, height: 900 }], ["phone", { width: 360, height: 700 }]]) {
    const page = await scene({ setup: {} }, size);
    const v = await viewOf(page);
    check(`${name}: the setup form covers the page, and it is the only step shown`, !!v && v.setup && v.covers && v.view === "form" && v.shownCount === 1 && v.title === "Set up this WiCAN", v && { view: v.view, covers: v.covers, shown: v.shownCount, title: v.title });
    check(`${name}: it says what it is for, and asks for each password twice`, !!v && /no Wi-Fi and no service until its passwords are set/.test(v.text) && /before you press its button/.test(v.text)
      && v.fields.join("|") === "New Wi-Fi password|New Wi-Fi password again|Admin password|Admin password again" && v.labels.join("|") === "Wi-Fi password|Admin password" && v.infos === 2, v && { text: v.text, fields: v.fields, labels: v.labels, infos: v.infos });
    check(`${name}: Continue at the right edge under the fields, the fields apart and as wide as the form, all on the screen`, !!v && v.button === "Continue" && v.atRight && v.under && v.apart && v.wide && v.inside, v && { atRight: v.atRight, under: v.under, apart: v.apart, wide: v.wide, inside: v.inside });
    check(`${name}: the time that is left is shown`, !!v && v.left === "The setup closes in 3:00 unless it is used.", v && v.left);
    const m = await mock(page);
    check(`${name}: nothing is asked behind the form (no request the device would refuse, nothing sent)`, m.gated === 0 && m.authGated === 0 && m.posts.length === 0 && m.reads >= 1, m);
    if (SHOTS) await page.screenshot({ path: join(SHOTS, `factory_setup_${name}.png`) });
    await page.context().close();
  }

  /* B. the rules the page checks itself: told, and nothing sent */
  let page = await scene({ setup: {} });
  await fill(page, "short", "short", ADMIN, ADMIN);
  await submit(page); await sleep(200);
  let v = await viewOf(page);
  check("a Wi-Fi password of 5 characters: the reason, nothing sent", v.view === "form" && /Wi-Fi password needs 8 to 63 characters/.test(v.note) && (await mock(page)).posts.length === 0, v.note);
  await fill(page, WIFI, WIFI + "x", ADMIN, ADMIN);
  await submit(page); await sleep(200);
  v = await viewOf(page);
  check("two different Wi-Fi passwords: the reason, nothing sent", v.view === "form" && /two Wi-Fi passwords are not the same/.test(v.note) && (await mock(page)).posts.length === 0, v.note);
  await fill(page, WIFI, WIFI, "short", "short");
  await submit(page); await sleep(200);
  v = await viewOf(page);
  check("an admin password of 5 characters: the reason, nothing sent", v.view === "form" && /admin password needs 8 to 64 characters/.test(v.note) && (await mock(page)).posts.length === 0, v.note);
  await fill(page, WIFI, WIFI, ADMIN, ADMIN + "x");
  await submit(page); await sleep(200);
  v = await viewOf(page);
  check("two different admin passwords: the reason, nothing sent", v.view === "form" && /two admin passwords are not the same/.test(v.note) && (await mock(page)).posts.length === 0, v.note);

  /* C. what the device refuses is told in its words, and the form stays */
  await fill(page, FACTORY, FACTORY, ADMIN, ADMIN);
  await submit(page); await sleep(300);
  v = await viewOf(page);
  let m = await mock(page);
  check("the factory password as the Wi-Fi password: sent, refused by the device, its reason shown, the form stays", v.view === "form" && /factory password, which is the same on every WiCAN/.test(v.note) && m.posts.length === 1 && m.phase === "open", { note: v.note, posts: m.posts.length, phase: m.phase });

  /* D. the info bubble opens above the form */
  await page.locator('#login form button.ibtn[aria-label="About the Wi-Fi password"]').click();
  await sleep(200);
  const bub = await page.evaluate(() => {
    const b = document.querySelector(".ibubble");
    if (!b) return null;
    const r = b.getBoundingClientRect();
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return { onTop: !!top && b.contains(top), text: b.textContent, inside: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight };
  });
  check("the Wi-Fi password's bubble: above the form, on the screen, says what the password is", !!bub && bub.onTop && bub.inside && /own Wi-Fi network/.test(bub.text) && /same on every WiCAN/.test(bub.text), bub);
  await page.keyboard.press("Escape");
  await sleep(100);
  check("Escape closes the bubble", await page.evaluate(() => !document.querySelector(".ibubble")));

  /* E. the right passwords: one POST with both, then "press the button" */
  await fill(page, WIFI, WIFI, ADMIN, ADMIN);
  await submit(page); await sleep(300);
  v = await viewOf(page);
  m = await mock(page);
  const sent = m.posts[m.posts.length - 1];
  check("the right passwords: sent once, both of them and nothing else", m.posts.length === 2 && sent.ap_password === WIFI && sent.admin_password === ADMIN && Object.keys(sent).length === 2 && m.phase === "pending", { posts: m.posts.length, keys: Object.keys(sent), phase: m.phase });
  check("the page asks for the button, and that step alone is shown", v.view === "press" && v.shownCount === 1 && v.title === "Press the button on WiCAN" && /once, briefly/.test(v.text) && /LED blinks white/.test(v.text), { view: v.view, title: v.title, text: v.text });
  check("Change the passwords at the right edge, on the screen, the time left shown", v.button === "Change the passwords" && v.atRight && v.inside && /The setup closes in \d:\d\d/.test(v.left), { button: v.button, atRight: v.atRight, left: v.left });
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "factory_setup_press.png") });

  /* F. back to the form and forward again: the passwords are kept in the form, a second send replaces the first */
  await page.locator("#login [data-press] .acts button").click(); await sleep(200);
  v = await viewOf(page);
  const kept = await fld(page, "New Wi-Fi password").inputValue();
  check("Change the passwords: the form again, with what was typed", v.view === "form" && kept === WIFI, { view: v.view });
  await sleep(3300); /* one poll while the device still waits: the form must stay */
  v = await viewOf(page);
  check("a poll while the device waits does not take the form away from a user who is typing", v.view === "form", v.view);
  await fill(page, WIFI + "!", WIFI + "!", ADMIN, ADMIN);
  await submit(page); await sleep(300);
  m = await mock(page);
  check("the changed passwords are sent, and the page asks for the button again", (await viewOf(page)).view === "press" && m.posts.length === 3 && m.posts[2].ap_password === WIFI + "!", { posts: m.posts.length });

  /* G. the press: stored, where to go next, and no more requests */
  await setMock(page, { setup: { phase: "stored" } });
  await sleep(3500);
  v = await viewOf(page);
  check("the button was pressed: Stored, and where to go next", v.view === "done" && v.shownCount === 1 && v.title === "Stored" && /new Wi-Fi password/.test(v.text) && /log in with the admin password/.test(v.text), { view: v.view, title: v.title, text: v.text });
  const readsThen = (await mock(page)).reads;
  await sleep(6500);
  m = await mock(page);
  check("after Stored the page asks the device nothing more", m.reads === readsThen && m.gated === 0, { then: readsThen, now: m.reads, gated: m.gated });
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "factory_setup_stored.png") });
  await page.context().close();

  /* H. a device that has its admin password already: the Wi-Fi password alone */
  page = await scene({ setup: { admin_set: true } });
  v = await viewOf(page);
  check("an admin password is stored already: the Wi-Fi password alone is asked for", v.view === "form" && v.fields.join("|") === "New Wi-Fi password|New Wi-Fi password again" && v.labels.join("|") === "Wi-Fi password" && v.infos === 1 && v.atRight && v.under, { fields: v.fields, labels: v.labels });
  await fill(page, WIFI, WIFI);
  await submit(page); await sleep(300);
  m = await mock(page);
  check("it is sent alone (no admin password in the body), and the page asks for the button", (await viewOf(page)).view === "press" && m.posts.length === 1 && m.posts[0].ap_password === WIFI && !("admin_password" in m.posts[0]), m.posts.map((p) => Object.keys(p)));
  await page.context().close();

  /* I. a page reloaded while the device waits for the button */
  page = await scene({ setup: { phase: "pending", left_s: 95 } });
  v = await viewOf(page);
  check("the device waits for the button when the page loads: the page asks for it", v.view === "press" && v.left === "The setup closes in 1:35 unless it is used.", { view: v.view, left: v.left });

  /* J. the store failed: the form again, with the device's reason */
  await setMock(page, { setup: { phase: "open", error: "the WiFi settings could not be read" } });
  await sleep(3500);
  v = await viewOf(page);
  check("the store failed: the form again, with the device's reason", v.view === "form" && v.note === "the WiFi settings could not be read", { view: v.view, note: v.note });

  /* K. the device stops answering while the form is open: the window ran out */
  await setMock(page, { offline: true });
  await sleep(10500);
  v = await viewOf(page);
  check("no answer any more with the form open: The setup has closed, and how to start again", v.view === "done" && v.title === "The setup has closed" && /Hold its button for 5 seconds/.test(v.text), { view: v.view, title: v.title });
  await page.context().close();

  /* L. the device stops answering while it waits for the button: both readings are told */
  page = await scene({ setup: { phase: "pending" } });
  await setMock(page, { offline: true });
  await sleep(10500);
  v = await viewOf(page);
  check("no answer any more while waiting for the button: both meanings are told", v.view === "done" && v.title === "WiCAN does not answer" && /If you pressed its button, the passwords are stored/.test(v.text) && /hold the button for 5 seconds/.test(v.text), { view: v.view, title: v.title });
  await page.context().close();

  /* M. one missed poll is no verdict */
  page = await scene({ setup: {} });
  await setMock(page, { offline: true });
  await sleep(3500);
  await setMock(page, { offline: false });
  await sleep(3500);
  v = await viewOf(page);
  check("one missed answer changes nothing: the form stays", v.view === "form", v.view);
  await page.context().close();

  /* N. a device that is set up shows no setup form */
  page = await scene({});
  check("a device in normal use: no setup form, the page is drawn", (await viewOf(page)) === null && await page.evaluate(() => !!document.querySelector("#view") && document.querySelector("#view").children.length > 0));
  await page.context().close();
  page = await scene({ auth: { mandatory: true, password: null } });
  v = await page.evaluate(() => { const b = document.querySelector("#login"); return b && { first: b.hasAttribute("data-first"), setup: b.hasAttribute("data-setup") }; });
  check("a device in use that waits for its first admin password: that form, not the setup form", !!v && v.first && !v.setup, v);
  await page.context().close();

  /* O. a real phone: it lays the page out 1024 px wide, so a form alone on it was a
     third of its width */
  const ADMIN_AUTH = { required: true, mandatory: true, password: ADMIN };
  const phone = async (preset) => {
    const ctx = await browser.newContext({ ...devices["iPhone 13"] });
    const pg = await ctx.newPage();
    pg.on("pageerror", (e) => errors.push(String(e)));
    await pg.addInitScript((p) => { window.__mockPreset = p; }, preset);
    await pg.goto(PAGE);
    await sleep(1500);
    return pg;
  };
  for (const [name, preset] of [["the setup form", { setup: {} }], ["the first admin password", { auth: { mandatory: true, password: null } }], ["the login form", { auth: ADMIN_AUTH }]]) {
    page = await phone(preset);
    const z = await page.evaluate(() => {
      const form = document.querySelector("#login form"), i = form && form.querySelector("input[type=password]");
      return { width: window.innerWidth, form: form ? Math.round(form.getBoundingClientRect().width) : 0, font: i ? parseFloat(getComputedStyle(i).fontSize) : 0,
        sideways: document.querySelector("#login") ? document.querySelector("#login").scrollWidth > window.innerWidth : null };
    });
    check(`a phone: ${name} fills the screen's width, its fields 16 px`, z.width <= 400 && z.form >= z.width * 0.85 && z.form <= z.width && z.font >= 16 && z.sideways === false, z);
    if (SHOTS) await page.screenshot({ path: join(SHOTS, "phone_" + name.replace(/ /g, "_") + ".png") });
    await page.context().close();
  }
  page = await phone({});
  const pageWidth = await page.evaluate(() => window.innerWidth);
  check("a phone: the rest of the page keeps its fixed width", pageWidth >= 1024, pageWidth);
  await page.context().close();

  /* P. the passwords that were sent leave a mark: the next visit that names no page is Quick Setup */
  const landed = (pg) => pg.evaluate(() => ({ mark: localStorage.getItem("wican-setup-next"), h1: (document.querySelector("#view h1") || {}).textContent || "" }));
  const IN_USE = { apDefaultPassword: false, staConnected: false, auth: { ...ADMIN_AUTH, session: true } };
  page = await scene({ setup: {} });
  check("a setup form nobody has sent leaves no mark", (await landed(page)).mark === null);
  await fill(page, WIFI, WIFI, ADMIN, ADMIN);
  await submit(page); await sleep(300);
  check("the passwords were sent: the mark is there", (await landed(page)).mark === "1");
  await page.addInitScript((p) => { window.__mockPreset = p; }, IN_USE);
  await page.goto(PAGE + "?after"); await sleep(1500);
  let at = await landed(page);
  check("the first visit after the restart: Quick Setup, with the own access point password", /Quick Setup/.test(at.h1), at);
  const skip = page.getByRole("button", { name: "Skip setup for now" });
  check("it can be skipped, as on a new device", (await skip.count()) === 1);
  await skip.click(); await sleep(500);
  await page.goto(PAGE + "?again"); await sleep(1500);
  at = await landed(page);
  check("skipped: the mark is gone, the next visit is Status", at.mark === null && /Status/.test(at.h1), at);
  await page.context().close();

  check("no page error in any scene", errors.length === 0, errors.slice(0, 5));
} finally {
  await browser.close();
}
console.log(fails === 0 ? `FACTORY SETUP PROBE PASS (${checks} checks)` : `FACTORY SETUP PROBE FAIL: ${fails} of ${checks}`);
