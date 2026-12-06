/* Probe (2026-12-04, the EU cybersecurity list's items A2 and A5): a firmware that
   makes the admin password mandatory (`mandatory` in GET /api/auth/state).

   What the page must do:
   - no password stored yet: the form "Set the admin password" over everything and
     NOTHING asked behind it (the device would answer 401 to all of it); a password
     that is too short or typed differently twice is told and not sent; the right
     pair is sent once to POST /api/auth/password without a current password, the
     page logs in with it and opens;
   - a password stored and the browser not logged in: the login form, as on a
     device whose owner switched the password on;
   - logged in: the Web server group has no "Require a password" switch (it has no
     say), the Admin password row says the password can be changed and not
     removed, the dialog asks for the current one;
   - a firmware that does not make it mandatory: the switch is there, as before.

   Layout is part of the claim (the action button at the right edge), which jsdom
   does not do, and the page reloads itself after the first password: this probe
   drives the page in Chrome (playwright) over the mock API.

   python make_preview.py && node probe_first_password.mjs [--page <preview.html>] [--shots <dir>]
   ->  FIRST PASSWORD PROBE PASS */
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

const PW = "correct horse 42";
const browser = await chromium.launch({ channel: "chrome" });
const errors = [];

async function scene(auth, { width = 1280, height = 900 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.addInitScript((p) => { window.__mockPreset = { auth: p.auth, appTokens: [] }; }, { auth });
  await page.goto(PAGE);
  await sleep(700);
  return page;
}
const mock = (page) => page.evaluate(() => ({ posts: window.__mockState.authPosts.slice(), gated: window.__mockState.authGated,
  auth: window.__mockState.auth && { ...window.__mockState.auth }, log: (window.__mockLog || []).length }));
const formOf = (page) => page.evaluate(() => {
  const box = document.querySelector("#login");
  if (!box) return null;
  const f = box.querySelector("form"), b = f.querySelector("button[type=submit]"), ins = [...f.querySelectorAll("input[type=password]")];
  const rb = b.getBoundingClientRect(), rl = ins[ins.length - 1].getBoundingClientRect(), rbox = box.getBoundingClientRect();
  return { first: box.hasAttribute("data-first"),
    covers: rbox.left <= 0 && rbox.top <= 0 && rbox.right >= window.innerWidth && rbox.bottom >= window.innerHeight,
    title: f.querySelector("h3").textContent, text: f.querySelector("p").textContent, note: f.querySelector(".pwnote").textContent,
    fields: ins.map((i) => i.getAttribute("aria-label")), autocomplete: ins.map((i) => i.getAttribute("autocomplete")),
    apart: ins.length < 2 || ins[1].getBoundingClientRect().top >= ins[0].getBoundingClientRect().bottom + 4,
    button: b.textContent.trim(), atRight: Math.abs(rb.right - rl.right) <= 1.5, under: rb.top >= rl.bottom,
    inside: rb.right <= window.innerWidth && rl.left >= 0 && rb.bottom <= window.innerHeight,
    user: !!f.querySelector('input[autocomplete="username"]') };
});
const fld = (page, label) => page.locator('#login input[aria-label="' + label + '"]');
const submit = (page) => page.locator("#login button[type=submit]").click();
async function openWebServer(page) {
  await page.evaluate(() => { location.hash = "#/allsettings"; });
  await page.waitForSelector("#view button.legend");
  await page.locator("#view button.legend", { has: page.locator("h3", { hasText: /^Web server$/ }) }).click();
  await page.waitForSelector("#view [data-pwstate]", { timeout: 5000 });
  await sleep(250);
}
const rowOf = (page) => page.evaluate(() => {
  const line = document.querySelector("#view [data-pwstate]");
  if (!line) return null;
  const frow = line.closest(".frow");
  return { labels: [...frow.parentElement.querySelectorAll(":scope > .frow > label")].map((l) => l.textContent.trim().replace(/\s+/g, " ")),
    line: line.textContent, button: document.querySelector("#view [data-pwchange]").textContent.trim(),
    empty: !!frow.parentElement.querySelector(".empty") };
});

/* The dialog puts the focus on its first field 30 ms after it opens. A probe
   that types before that has its text land in the field the focus moves to
   (seen 2026-12-05: about one run in six ended with "The two new passwords
   are not the same"). Nobody types that fast by hand. */
const dialogFocused = (page) => page.waitForFunction(() => {
  const a = document.activeElement;
  return !!a && a.tagName === "INPUT" && !!a.closest("#modal-root.on form.pwdlg");
});

try {
  /* A. mandatory, none stored: the form for the first password */
  for (const [name, size] of [["desktop", { width: 1280, height: 900 }], ["phone", { width: 390, height: 780 }]]) {
    const page = await scene({ mandatory: true, password: null }, size);
    const f = await formOf(page);
    check(`${name}: the form for the first password covers the page`, !!f && f.first && f.covers && f.title === "Set the admin password", f && { first: f.first, covers: f.covers, title: f.title });
    check(`${name}: it says why, and asks for the password twice`, !!f && /shows nothing until it has an admin password/.test(f.text) && /8 characters/.test(f.text)
      && f.fields.join("|") === "New password|New password again" && f.autocomplete.every((a) => a === "new-password") && f.user, f && { text: f.text, fields: f.fields });
    check(`${name}: Set password at the right edge under the fields, the fields apart, all on the screen`, !!f && f.button === "Set password" && f.atRight && f.under && f.apart && f.inside, f && { atRight: f.atRight, under: f.under, apart: f.apart, inside: f.inside });
    const m = await mock(page);
    check(`${name}: nothing is asked behind the form but the state`, m.gated === 0 && m.posts.length === 0, m);
    if (SHOTS) await page.screenshot({ path: join(SHOTS, `first_password_${name}.png`) });
    await page.context().close();
  }

  let page = await scene({ mandatory: true, password: null });
  await fld(page, "New password").fill("short");
  await fld(page, "New password again").fill("short");
  await submit(page);
  await sleep(200);
  let f = await formOf(page);
  check("a password of 5 characters: the reason, and nothing is sent", !!f && /8 characters at least/.test(f.note) && (await mock(page)).posts.length === 0, f && f.note);
  await fld(page, "New password").fill(PW);
  await fld(page, "New password again").fill(PW + "x");
  await submit(page);
  await sleep(200);
  f = await formOf(page);
  check("two different passwords: the reason, and nothing is sent", !!f && /not the same/.test(f.note) && (await mock(page)).posts.length === 0, f && f.note);
  await fld(page, "New password again").fill(PW);
  await Promise.all([page.waitForEvent("load"), submit(page)]);
  await sleep(700);
  let m = await mock(page);
  check("the right pair: the page is open after its reload, the device holds the password and this browser is logged in",
    (await formOf(page)) === null && m.auth.password === PW && m.auth.session === true, { form: await formOf(page), session: m.auth.session });
  check("the page shows the device (a view is drawn)", await page.evaluate(() => !!document.querySelector("#view") && document.querySelector("#view").children.length > 0));

  /* B. logged in on a device with a mandatory password: no switch, the row's words, the dialog asks for the current one */
  await openWebServer(page);
  let r = await rowOf(page);
  check("Web server: no Require a password switch, the Admin password row and the App tokens row", !!r && r.labels.join("|") === "HTTPS|Plain http from the home network|Admin password|App tokens" && !r.empty, r);
  check("the row says the password can be changed, not removed", !!r && /can be changed, not removed/.test(r.line) && r.button === "Change password", r);
  await page.locator("#view [data-pwchange]").click();
  await page.waitForSelector("#modal-root.on form.pwdlg");
  await dialogFocused(page);
  const labels = await page.evaluate(() => [...document.querySelectorAll("#modal-root.on form.pwdlg label")].map((l) => l.textContent));
  check("the dialog asks for the current password", labels.join("|") === "Current password|New password|New password again", labels);
  await page.context().close();

  /* C. mandatory, a password stored, not logged in: the login form */
  page = await scene({ mandatory: true, password: PW, session: false });
  f = await formOf(page);
  check("a stored password and no login: the login form, not the first-password form", !!f && !f.first && f.button === "Log in", f && { first: f.first, button: f.button });
  await page.context().close();

  /* D. the first-password form sends what the device is told: one POST, no current password */
  page = await scene({ mandatory: true, password: null });
  await fld(page, "New password").fill(PW);
  await fld(page, "New password again").fill(PW);
  const sent = [];
  await page.exposeFunction("__sent", (x) => { sent.push(x); });
  await page.evaluate(() => { const st = window.__mockState; const push = st.authPosts.push.bind(st.authPosts); st.authPosts.push = (x) => { window.__sent(x); return push(x); }; });
  await Promise.all([page.waitForEvent("load"), submit(page)]);
  await sleep(500);
  check("one POST /api/auth/password with the new password alone, then the login", sent.length === 2 && sent[0].path === "/api/auth/password"
    && JSON.stringify(Object.keys(sent[0].body)) === '["new"]' && sent[0].body.new === PW && sent[1].path === "/api/auth/login", sent.map((s) => [s.path, Object.keys(s.body)]));
  await page.context().close();

  /* E. a firmware that leaves the password to its owner: the switch is there */
  page = await scene({ mandatory: false, required: false, password: null });
  check("not mandatory and no password: no form at all", (await formOf(page)) === null);
  await openWebServer(page);
  r = await rowOf(page);
  check("not mandatory: Require a password is offered as before", !!r && r.labels.join("|") === "Require a password|HTTPS|Plain http from the home network|Admin password|App tokens", r && r.labels);
  await page.context().close();

  check("no page error and no console error", errors.length === 0, errors.slice(0, 3));
} catch (e) {
  check("the probe ran to its end", false, String(e && e.stack || e).slice(0, 600));
} finally {
  await browser.close();
}
console.log(fails ? `FIRST PASSWORD PROBE FAIL (${fails})` : "FIRST PASSWORD PROBE PASS");
process.exit(fails ? 1 : 0);
