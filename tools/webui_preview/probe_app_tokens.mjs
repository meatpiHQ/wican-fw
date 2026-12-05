/* Probe (2026-11-29, GitHub issue #1106): the apps that hold an app token, listed
   under the admin password on All Settings > Web server. With "Require a
   password" on, an app (the Home Assistant integration) exchanges the admin
   password once for a key of its own; the page names the apps that hold one and
   revokes one by name. The row must sit under "Admin password", show each app's
   name and when its token was made (a token made before the clock was set says
   so), keep Revoke at the right edge of its row on a desktop and on a phone,
   ask before it revokes, send DELETE /api/auth/token with the name encoded,
   read the list again, say why a revoke failed, stage nothing for Submit, and
   show no row at all on a firmware without the routes.

   Layout is part of the claim (a button at the right edge, not under the name),
   which jsdom does not do: this probe drives the page in Chrome (playwright, as
   probe_terminal_flood.mjs does) over the mock API.

   python make_preview.py && node probe_app_tokens.mjs [--page <preview.html>] [--shots <dir>]
   ->  APP TOKENS PROBE PASS */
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

const T_SET = 1795933663;                       /* a creation time with the clock set */
const ODD = "Garage tablet #2 & co";            /* a name the query string must encode */
const TWO = [
  { name: "Home Assistant 1a2b3c4d", created: T_SET, uses: 4 },
  { name: ODD, created: 0, uses: 0 },           /* made before the device's clock was set */
];

const browser = await chromium.launch({ channel: "chrome" });
const errors = [];

/* a page with its own mock scene, All Settings open and the Web server group unfolded */
async function scene(tokens, { width = 1280, height = 900, authOn = true } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  /* a firmware without the token routes (before 6.0.0-beta.16) has no password routes either (6.0.0-beta.18) */
  await page.addInitScript((t) => { window.__mockPreset = t === null ? { appTokens: null, auth: null } : { appTokens: t }; }, tokens);
  await page.goto(PAGE + "#/allsettings");
  await page.waitForSelector("#view button.legend");
  /* the page's width before the group is opened: what the row must not add to */
  page.widthBefore = await page.evaluate(() => document.documentElement.scrollWidth);
  await page.evaluate((on) => { window.__mockSettings.http_server_manager.values.auth_enabled = on; }, authOn);
  const head = page.locator("#view button.legend", { has: page.locator("h3", { hasText: /^Web server$/ }) });
  await head.click();
  await page.waitForFunction((mark) => [...document.querySelectorAll("#view .frow > label")].some((l) => l.textContent.trim() === mark),
    tokens === null ? "Require a password" : "Admin password");
  await sleep(250);                             /* the foot is appended with the rows */
  return page;
}
const shot = async (page, name) => { if (SHOTS) await page.locator(".section", { has: page.locator("h3", { hasText: /^Web server$/ }) }).screenshot({ path: join(SHOTS, name) }); };
const state = (page) => page.evaluate(() => ({ lists: window.__mockState.appTokenLists, deletes: window.__mockState.appTokenDeletes.slice(),
  dirty: window.eval("store").dirty.size, pending: window.eval("store").pending.size }));
/* the list as the page shows it */
const view = (page) => page.evaluate(() => {
  const box = document.querySelector("#view [data-apptokens]");
  if (!box) return null;
  const frow = box.closest(".frow"), labels = [...frow.parentElement.querySelectorAll(":scope > .frow > label")].map((l) => l.textContent.trim());
  const ctl = box.closest(".ctl").getBoundingClientRect();
  return {
    label: frow.querySelector(":scope > label").textContent.trim(), labels,
    quiet: box.querySelector(":scope > .help") ? box.querySelector(":scope > .help").textContent.trim() : null,
    rows: [...box.querySelectorAll("[data-token]")].map((r) => {
      const b = r.querySelector("button"), n = r.querySelector("b"), w = r.querySelector(".help");
      const rb = b.getBoundingClientRect(), rn = n.getBoundingClientRect(), rw = w.getBoundingClientRect();
      return { name: n.textContent, when: w.textContent, button: b.textContent.trim(), disabled: b.disabled,
        atRight: Math.abs(rb.right - ctl.right) <= 1.5,          /* the button ends where the row ends */
        beside: rb.left >= Math.max(rn.right, rw.right) - 0.5 && rb.top < rw.bottom && rb.bottom > rn.top,   /* beside the text, not under it */
        inside: rn.left >= ctl.left - 0.5 && rb.right <= window.innerWidth };
    }),
  };
});
const toastText = async (page, re) => { try { return await page.locator("#toasts .toast", { hasText: re }).first().textContent({ timeout: 3000 }); } catch { return null; } };
const modalOf = (page) => page.evaluate(() => { const m = document.querySelector("#modal-root.on .modal");
  return m ? { title: (m.querySelector("h3") || {}).textContent, text: (m.querySelector("p") || {}).textContent, buttons: [...m.querySelectorAll(".acts .btn")].map((b) => b.textContent.trim()) } : null; });
const revokeBtn = (page, name) => page.locator('#view [data-apptokens] button[data-revoke="' + name.replace(/"/g, '\\"') + '"]');
const answer = (page, label) => page.locator("#modal-root.on .modal .acts .btn", { hasText: label }).click();

try {
  /* 1. two apps: where the row sits, what a row says, the button at the right edge */
  let page = await scene(TWO);
  let v = await view(page);
  const whenSet = await page.evaluate((t) => "made " + new Date(t * 1000).toLocaleString(), T_SET);
  check("the App tokens row is the last row of the Web server group, under Admin password",
    !!v && v.label === "App tokens" && v.labels.join("|") === "Require a password|HTTPS|Plain http from the home network|Admin password|App tokens", v && v.labels);
  check("two apps are listed by name, in the device's order", !!v && v.rows.map((r) => r.name).join("|") === TWO.map((t) => t.name).join("|"), v && v.rows.map((r) => r.name));
  check("a row says when the token was made, in the page's date form", !!v && v.rows[0].when === whenSet, v && [v.rows[0].when, whenSet]);
  check("a token made before the clock was set says so", !!v && v.rows[1].when === "made before the device's clock was set", v && v.rows[1].when);
  check("each row has one Revoke button, at the right edge and beside the text", !!v && v.rows.every((r) => r.button === "Revoke" && r.atRight && r.beside && r.inside && !r.disabled), v && v.rows);
  check("no quiet line while apps are listed, and nothing of a secret or a counter on the page",
    !!v && v.quiet === null && !(await page.locator("#view [data-apptokens]").textContent()).match(/wct_|uses|hash/i));
  await shot(page, "app_tokens_1_two_apps.png");

  /* 2. the info bubble: what a token is, how an app gets one, what signs every app out */
  await page.locator("#view [data-apptokens]").locator("xpath=ancestor::div[contains(@class,'frow')][1]").locator("button.ibtn").click();
  const bub = await page.evaluate(() => { const b = document.querySelector(".ibubble"); if (!b) return null; const r = b.getBoundingClientRect();
    return { title: b.querySelector("b").textContent, text: b.querySelector("p").textContent, fits: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight }; });
  check("the info bubble opens with the title App tokens and fits the window", !!bub && bub.title === "App tokens" && bub.fits, bub && { title: bub.title, fits: bub.fits });
  check("it says what a token is, that the app asks for the admin password once, and that a new password signs every app out",
    !!bub && /key of its own/.test(bub.text) && /asks you for the password once/.test(bub.text) && /changing the admin password signs every app out/.test(bub.text)
    && /up to 8/.test(bub.text) && bub.text.split(/[.] /).length <= 3, bub && bub.text);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "app_tokens_2_bubble.png") });
  await page.keyboard.press("Escape");
  check("Escape closes the bubble", (await page.locator(".ibubble").count()) === 0);

  /* 3. a revoke: the question first, Cancel sends nothing, Continue sends the DELETE and reads the list again */
  let s0 = await state(page);
  await revokeBtn(page, ODD).click();
  let m = await modalOf(page);
  check("Revoke asks first: the page's confirmation, with the app's name", !!m && m.title === "Revoke app token" && m.text.includes(ODD) && /signed out at once/.test(m.text) && m.buttons.join("|") === "Cancel|Continue", m);
  check("nothing is sent while the question is open", (await state(page)).deletes.length === 0);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "app_tokens_3_confirm.png") });
  await answer(page, "Cancel");
  await sleep(200);
  let s1 = await state(page);
  check("Cancel sends nothing and keeps both rows", s1.deletes.length === 0 && s1.lists === s0.lists && (await view(page)).rows.length === 2, s1);
  await revokeBtn(page, ODD).click();
  await answer(page, "Continue");
  const okToast = await toastText(page, /App token revoked/);
  await page.waitForFunction(() => document.querySelectorAll("#view [data-apptokens] [data-token]").length === 1);
  s1 = await state(page);
  v = await view(page);
  check("Continue sends one DELETE /api/auth/token with the name encoded", s1.deletes.length === 1 && s1.deletes[0] === "name=Garage%20tablet%20%232%20%26%20co", s1.deletes);
  check("the list is read again and the revoked app is gone", s1.lists === s0.lists + 1 && v.rows.length === 1 && v.rows[0].name === TWO[0].name, { lists: [s0.lists, s1.lists], rows: v.rows.map((r) => r.name) });
  check("the page says the token was revoked", !!okToast && /App token revoked/.test(okToast), okToast);
  check("a revoke is an action of its own: nothing is staged for Submit", s1.dirty === 0 && s1.pending === 0, { dirty: s1.dirty, pending: s1.pending });
  await shot(page, "app_tokens_4_after_revoke.png");

  /* 4. a refused revoke: the page signed in with an app token (403), the row stays */
  await page.evaluate(() => { window.__mockState.appTokenRefuse = { status: 403, error: "an app token can revoke only itself" }; });
  await revokeBtn(page, TWO[0].name).click();
  await answer(page, "Continue");
  const t403 = await toastText(page, /Revoke refused/);
  await sleep(300);
  v = await view(page);
  check("a 403 is told in plain words: sign in with the admin password", !!t403 && /signed in with an app token/.test(t403) && /admin password/.test(t403), t403);
  check("the refused app is still listed and its button works again", v.rows.length === 1 && v.rows[0].name === TWO[0].name && !v.rows[0].disabled, v.rows);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "app_tokens_5_refused.png") });

  /* 5. the device away: the reason, and the list as it was */
  await sleep(3400);                            /* the last toast is gone */
  await page.evaluate(() => { window.__mockState.appTokenRefuse = null; window.__mockState.offline = true; });
  await revokeBtn(page, TWO[0].name).click();
  await answer(page, "Continue");
  const tAway = await toastText(page, /Revoke failed/);
  await sleep(300);
  v = await view(page);
  await page.evaluate(() => { window.__mockState.offline = false; });
  check("a device that is away: Revoke failed with the reason", !!tAway && /Revoke failed: /.test(tAway), tAway);
  check("the list stays as it was and the button works again", !!v && v.rows.length === 1 && !v.rows[0].disabled, v && v.rows);

  /* 6. a token that is already gone on the device (404): the reason, and the list as the device has it */
  await sleep(3400);
  await page.evaluate(() => { window.__mockState.appTokens.length = 0; });
  await revokeBtn(page, TWO[0].name).click();
  await answer(page, "Continue");
  const t404 = await toastText(page, /Revoke failed/);
  await page.waitForFunction(() => document.querySelectorAll("#view [data-apptokens] [data-token]").length === 0);
  v = await view(page);
  check("a token that is already gone: the device's reason, then the empty list", !!t404 && /no token of that name/.test(t404) && v.rows.length === 0 && v.quiet === "No app holds a token.", { toast: t404, quiet: v.quiet });
  await page.context().close();

  /* 7. no app holds a token: one quiet line, no button */
  page = await scene([]);
  v = await view(page);
  check("no app: the row is there with one quiet line and no button", !!v && v.label === "App tokens" && v.rows.length === 0 && v.quiet === "No app holds a token."
    && (await page.locator("#view [data-apptokens] button").count()) === 0, v);
  await shot(page, "app_tokens_6_empty.png");
  await page.context().close();

  /* 8. a firmware without the routes: no row, the form as before, no error on the page */
  page = await scene(null);
  const none = await page.evaluate(() => ({ row: !!document.querySelector("#view [data-apptokens]"),
    labels: [...document.querySelectorAll("#view .frow > label")].map((l) => l.textContent.trim()).filter((t) => /password|App tokens/.test(t)),
    crit: document.querySelectorAll("#view .banner.crit").length, asked: window.__mockState.appTokenLists }));
  check("a firmware without the routes: the list is asked for once, no row, no error banner",
    !none.row && none.labels.join("|") === "Require a password" && none.crit === 0 && none.asked === 1, none);
  await page.context().close();

  /* 9. a phone: the button stays at the right of its row, nothing leaves the screen */
  page = await scene(TWO, { width: 390, height: 800 });
  v = await view(page);
  const widthNow = await page.evaluate(() => document.documentElement.scrollWidth);
  check("on a phone (390 px) Revoke stays at the right edge, beside the text", !!v && v.rows.length === 2 && v.rows.every((r) => r.atRight && r.beside && r.inside), v && v.rows);
  /* All Settings is 2 px wider than a 390 px screen by itself (its header): the row must add nothing */
  check("the row makes the page no wider on a phone", widthNow === page.widthBefore, { before: page.widthBefore, now: widthNow });
  await page.locator("#view [data-apptokens]").scrollIntoViewIfNeeded();
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "app_tokens_7_phone.png") });
  await page.context().close();

  /* 10. the password off: the list is still shown as the device has it (a stored token works again with the same password) */
  page = await scene(TWO, { authOn: false });
  v = await view(page);
  check("with the password off the row lists what the device holds", !!v && v.rows.length === 2, v && v.rows.map((r) => r.name));
  await page.context().close();

  check("no page error and no console error", errors.length === 0, errors.slice(0, 3));
} catch (e) {
  check("the probe ran to its end", false, String(e && e.stack || e).slice(0, 600));
} finally {
  await browser.close();
}
console.log(fails ? `APP TOKENS PROBE FAIL (${fails})` : "APP TOKENS PROBE PASS");
process.exit(fails ? 1 : 0);
