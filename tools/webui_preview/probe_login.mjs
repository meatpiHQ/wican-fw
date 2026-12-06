/* Probe (2026-12-04, the EU cybersecurity list's items A4 and E1): the admin
   password on the page. The page logs in once and the device hands the browser a
   session cookie; the password is no setting any more, it is set and changed in a
   dialog of its own (All Settings > Web server > Admin password).

   What the page must do:
   - a device that asks for no password: no login form, no Log out button, the
     Admin password row says that none is set and offers "Set password";
   - a device that asks for one and a browser that has not logged in: the login
     form over everything and NOTHING asked behind it; a wrong password is told,
     a wait the device asks for is counted down on the button; the right
     password opens the page, Log out closes it again;
   - logged in: "Change password" asks the current password again, a wrong one
     is told, the right one changes it at once, the app tokens list is read
     again (a new password signs every app out), nothing is staged for Submit;
   - a session the device no longer knows: the login form comes back by itself;
   - a firmware without the routes: no form, no row, the page as before.

   Layout is part of the claim (the action buttons at the right edge), which
   jsdom does not do, and the page reloads itself after a login: this probe
   drives the page in Chrome (playwright) over the mock API.

   python make_preview.py && node probe_login.mjs [--page <preview.html>] [--shots <dir>]
   ->  LOGIN PROBE PASS */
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
const TWO = [{ name: "Home Assistant 1a2b3c4d", created: 1795933663, uses: 4 }, { name: "Garage tablet", created: 1795933700, uses: 0 }];

const browser = await chromium.launch({ channel: "chrome" });
const errors = [];

async function scene(auth, { width = 1280, height = 900, tokens = [], hash = "" } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  /* a 401 the page expects is no error of the page; the mock answers in the page, so nothing else lands here */
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.addInitScript((p) => { window.__mockPreset = { auth: p.auth, appTokens: p.tokens }; }, { auth, tokens });
  await page.goto(PAGE + hash);
  await sleep(700);
  return page;
}
const mock = (page) => page.evaluate(() => ({ posts: window.__mockState.authPosts.slice(), gated: window.__mockState.authGated,
  auth: window.__mockState.auth && { ...window.__mockState.auth }, lists: window.__mockState.appTokenLists }));
const loginOf = (page) => page.evaluate(() => {
  const box = document.querySelector("#login");
  if (!box) return null;
  const f = box.querySelector("form"), b = f.querySelector("button[type=submit]"), i = f.querySelector("input[type=password]");
  const rb = b.getBoundingClientRect(), ri = i.getBoundingClientRect(), rbox = box.getBoundingClientRect();
  return { covers: rbox.left <= 0 && rbox.top <= 0 && rbox.right >= window.innerWidth && rbox.bottom >= window.innerHeight,
    title: f.querySelector("h3").textContent, text: f.querySelector("p").textContent, note: f.querySelector(".pwnote").textContent,
    button: b.textContent.trim(), disabled: b.disabled, atRight: Math.abs(rb.right - ri.right) <= 1.5, under: rb.top >= ri.bottom,
    inside: rb.right <= window.innerWidth && ri.left >= 0, autocomplete: i.getAttribute("autocomplete"),
    user: !!f.querySelector('input[autocomplete="username"]') };
});
/* shown = on the screen: the attribute alone does not hide a button the style sheet gives a display */
const logoutShown = (page) => page.evaluate(() => { const b = document.querySelector("#logoutbtn"); return !!b && getComputedStyle(b).display !== "none" && b.getBoundingClientRect().width > 0; });
const toastText = async (page, re) => { try { return await page.locator("#toasts .toast", { hasText: re }).first().textContent({ timeout: 3000 }); } catch { return null; } };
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
  const btn = document.querySelector("#view [data-pwchange]"), frow = line.closest(".frow"), ctl = line.closest(".ctl").getBoundingClientRect();
  const rb = btn.getBoundingClientRect(), rl = line.getBoundingClientRect();
  return { labels: [...frow.parentElement.querySelectorAll(":scope > .frow > label")].map((l) => l.textContent.trim().replace(/\s+/g, " ")),
    line: line.textContent, button: btn.textContent.trim(), atRight: Math.abs(rb.right - ctl.right) <= 1.5, beside: rb.left >= rl.right - 0.5,
    inside: rb.right <= window.innerWidth };
});
const dialogOf = (page) => page.evaluate(() => {
  const f = document.querySelector("#modal-root.on form.pwdlg");
  if (!f) return null;
  const acts = f.querySelector(".acts").getBoundingClientRect(), btns = [...f.querySelectorAll(".acts .btn")];
  const last = btns[btns.length - 1].getBoundingClientRect();
  return { title: f.querySelector("h3").textContent, labels: [...f.querySelectorAll("label")].map((l) => l.textContent),
    fields: f.querySelectorAll("input[type=password]").length, note: f.querySelector(".pwnote").textContent,
    buttons: btns.map((b) => b.textContent.trim()), atRight: Math.abs(last.right - acts.right) <= 1.5,
    fits: f.getBoundingClientRect().right <= window.innerWidth && f.getBoundingClientRect().bottom <= window.innerHeight };
});
const field = (page, label) => page.locator('#modal-root.on form.pwdlg input[aria-label="' + label + '"]');
const submitDialog = (page) => page.locator("#modal-root.on form.pwdlg button[type=submit]").click();
const staged = (page) => page.evaluate(() => ({ dirty: window.eval("store").dirty.size, pending: window.eval("store").pending.size }));

/* The dialog puts the focus on its first field 30 ms after it opens. A probe
   that types before that has its text land in the field the focus moves to
   (seen 2026-12-05: about one run in six ended with "The two new passwords
   are not the same"). Nobody types that fast by hand. */
const dialogFocused = (page) => page.waitForFunction(() => {
  const a = document.activeElement;
  return !!a && a.tagName === "INPUT" && !!a.closest("#modal-root.on form.pwdlg");
});

try {
  /* A. a device that asks for no password and has none */
  let page = await scene({ required: false, password: null });
  check("no password asked for: no login form and no Log out button", (await loginOf(page)) === null && !(await logoutShown(page)));
  await openWebServer(page);
  let r = await rowOf(page);
  check("Web server: Require a password, the two HTTPS settings, Admin password, App tokens, in that order", !!r && r.labels.join("|") === "Require a password|HTTPS|Plain http from the home network|Admin password|App tokens", r && r.labels);
  check("the row says that no password is set and offers Set password at the right edge", !!r && /No password is set/.test(r.line) && r.button === "Set password" && r.atRight && r.beside && r.inside, r);
  await page.locator("#view [data-pwchange]").click();
  await page.waitForSelector("#modal-root.on form.pwdlg");
  await dialogFocused(page);
  let d = await dialogOf(page);
  check("the dialog sets a password: no current password is asked, two fields, Cancel and Set password at the right edge",
    !!d && d.title === "Set the admin password" && d.fields === 2 && d.labels.join("|") === "New password|New password again" && d.buttons.join("|") === "Cancel|Set password" && d.atRight && d.fits, d);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "login_1_set_password.png") });
  await field(page, "New password").fill("short");
  await field(page, "New password again").fill("short");
  await submitDialog(page);
  await sleep(200);
  d = await dialogOf(page);
  check("a password of 5 characters: the reason, and nothing is sent", !!d && /8 characters at least/.test(d.note) && (await mock(page)).posts.length === 0, d && d.note);
  await field(page, "New password").fill(PW);
  await field(page, "New password again").fill(PW + "x");
  await submitDialog(page);
  await sleep(200);
  d = await dialogOf(page);
  check("two different passwords: the reason, and nothing is sent", !!d && /not the same/.test(d.note) && (await mock(page)).posts.length === 0, d && d.note);
  await field(page, "New password again").fill(PW);
  await submitDialog(page);
  const setToast = await toastText(page, /Password set/);
  await sleep(400);
  let m = await mock(page);
  r = await rowOf(page);
  check("the password is sent once, to POST /api/auth/password", m.posts.length === 1 && m.posts[0].path === "/api/auth/password" && m.posts[0].body.new === PW && m.posts[0].body.current === "", m.posts);
  check("the dialog is closed, the page says Password set, the row says that one is set and offers Change password",
    (await dialogOf(page)) === null && !!setToast && !!r && r.line === "A password is set." && r.button === "Change password", { toast: setToast, row: r });
  const st = await staged(page);
  check("a new password is an action of its own: nothing is staged for Submit", st.dirty === 0 && st.pending === 0, st);
  await page.context().close();

  /* B. a device that asks for its password, a browser that has not logged in */
  page = await scene({ required: true, password: PW, session: false });
  await sleep(3600);                            /* longer than the page's 3 s poll */
  let l = await loginOf(page);
  m = await mock(page);
  check("the login form is over everything", !!l && l.covers && l.title === "WiCAN" && /admin password/.test(l.text), l);
  check("nothing is asked behind the form: no request was refused in 3.6 s", m.gated === 0 && m.posts.length === 0, { gated: m.gated });
  check("Log in is at the right edge under the field, and a password manager finds a user name and the password",
    !!l && l.button === "Log in" && l.atRight && l.under && l.inside && l.autocomplete === "current-password" && l.user, l);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "login_2_form.png") });
  await page.locator("#login input[type=password]").fill("wrong wrong");
  await page.locator("#login button[type=submit]").click();
  await sleep(300);
  l = await loginOf(page);
  check("a wrong password is told in two words and the form stays", !!l && l.note === "Wrong password." && !l.disabled, l && l.note);
  for (let i = 0; i < 2; i++) { await page.locator("#login button[type=submit]").click(); await sleep(250); }
  l = await loginOf(page);
  check("the third wrong password in a row: the device's wait is counted down on the button", !!l && l.disabled && /^Log in \(\d+ s\)$/.test(l.button), l && l.button);
  await sleep(1700);
  l = await loginOf(page);
  check("the wait over: the button works again", !!l && !l.disabled && l.button === "Log in", l && l.button);
  await page.locator("#login input[type=password]").fill(PW);
  await Promise.all([page.waitForEvent("load"), page.locator("#login button[type=submit]").click()]);
  await page.waitForSelector("#menu .nav-btn", { timeout: 6000 });
  await sleep(500);
  m = await mock(page);
  check("the right password opens the page: the form is gone, the menu is there, Log out is shown",
    (await loginOf(page)) === null && (await logoutShown(page)) && m.auth.session === true, { session: m.auth.session });
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "login_3_logged_in.png") });
  await Promise.all([page.waitForEvent("load"), page.locator("#logoutbtn").click()]);
  await sleep(700);
  m = await mock(page);
  check("Log out: the device forgets the session and the form is back", (await loginOf(page)) !== null && m.auth.session === false && !(await logoutShown(page)), { session: m.auth.session });
  await page.context().close();

  /* B2. the form on a phone */
  page = await scene({ required: true, password: PW, session: false }, { width: 390, height: 800 });
  l = await loginOf(page);
  check("on a phone (390 px) the form fits and Log in stays at the right edge", !!l && l.covers && l.atRight && l.inside
    && (await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)), l);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "login_4_phone.png") });
  await page.context().close();

  /* C. logged in: the password is changed, the current one is asked again */
  page = await scene({ required: true, password: PW, session: true }, { tokens: TWO });
  check("logged in: no form, Log out is shown", (await loginOf(page)) === null && (await logoutShown(page)));
  await openWebServer(page);
  check("two apps hold a token before the change", (await page.locator("#view [data-apptokens] [data-token]").count()) === 2);
  await page.locator("#view [data-pwchange]").click();
  await page.waitForSelector("#modal-root.on form.pwdlg");
  await dialogFocused(page);
  d = await dialogOf(page);
  check("Change password asks the current password again: three fields",
    !!d && d.title === "Change the admin password" && d.fields === 3 && d.labels.join("|") === "Current password|New password|New password again" && d.buttons.join("|") === "Cancel|Change password", d);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "login_5_change_password.png") });
  await field(page, "Current password").fill("not the password");
  await field(page, "New password").fill("another one 99");
  await field(page, "New password again").fill("another one 99");
  await submitDialog(page);
  await sleep(300);
  d = await dialogOf(page);
  m = await mock(page);
  check("a wrong current password is told and the password stays", !!d && d.note === "The current password is wrong." && m.auth.password === PW, { note: d && d.note });
  const lists0 = m.lists;
  await field(page, "Current password").fill(PW);
  await submitDialog(page);
  const chToast = await toastText(page, /Password changed/);
  await page.waitForFunction(() => document.querySelectorAll("#view [data-apptokens] [data-token]").length === 0, null, { timeout: 4000 });
  m = await mock(page);
  check("the right one changes it at once: the device holds the new password, the page says Password changed",
    m.auth.password === "another one 99" && !!chToast && (await dialogOf(page)) === null, { toast: chToast });
  check("the app tokens list is read again and is empty: a new password signs every app out",
    m.lists > lists0 && (await page.locator("#view [data-apptokens] .help").first().textContent()) === "No app holds a token.", { lists: [lists0, m.lists] });
  check("this browser stays logged in and nothing is staged for Submit", (await loginOf(page)) === null && m.auth.session === true && (await staged(page)).dirty === 0);
  await page.locator("#view [data-pwchange]").click();
  await page.waitForSelector("#modal-root.on form.pwdlg");
  await dialogFocused(page);
  await page.locator("#modal-root.on form.pwdlg .acts .btn", { hasText: "Cancel" }).click();
  await sleep(200);
  check("Cancel closes the dialog and sends nothing", (await dialogOf(page)) === null && (await mock(page)).posts.length === m.posts.length);

  /* a session the device no longer knows (a restart, an hour without a request) */
  await page.evaluate(() => { window.__mockState.auth.session = false; });
  await page.waitForSelector("#login", { timeout: 5000 });
  check("a session the device no longer knows: the login form comes back by itself", (await loginOf(page)) !== null);
  await page.context().close();

  /* D. a firmware without the routes: the page as before */
  page = await scene(null);
  await openWebServerOld(page);
  const old = await page.evaluate(() => ({ login: !!document.querySelector("#login"), row: !!document.querySelector("#view [data-pwstate]"),
    logout: getComputedStyle(document.querySelector("#logoutbtn")).display !== "none", crit: document.querySelectorAll("#view .banner.crit").length,
    labels: [...document.querySelectorAll("#view .frow > label")].map((x) => x.textContent.trim().replace(/\s+/g, " ")).filter((t) => /password|App tokens/.test(t)) }));
  check("a firmware without the routes: no login form, no Admin password row, no Log out, no error banner",
    !old.login && !old.row && !old.logout && old.crit === 0 && old.labels.join("|") === "Require a password|App tokens", old);
  await page.context().close();

  check("no page error and no console error", errors.length === 0, errors.slice(0, 3));
} catch (e) {
  check("the probe ran to its end", false, String(e && e.stack || e).slice(0, 600));
} finally {
  await browser.close();
}
console.log(fails ? `LOGIN PROBE FAIL (${fails})` : "LOGIN PROBE PASS");
process.exit(fails ? 1 : 0);

/* the Web server group on a firmware without the password routes: the App tokens row is the mark */
async function openWebServerOld(page) {
  await page.evaluate(() => { location.hash = "#/allsettings"; });
  await page.waitForSelector("#view button.legend");
  await page.locator("#view button.legend", { has: page.locator("h3", { hasText: /^Web server$/ }) }).click();
  await page.waitForSelector("#view [data-apptokens]", { timeout: 5000 });
  await sleep(250);
}
