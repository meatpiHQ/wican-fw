/* Probe (2026-12-04, RED / EN 18031 item F2): the factory reset's dialog.
   System > Maintenance > Factory Reset asked for the word "factory-reset" in
   a prompt. It is a dialog of its own now: what the reset erases, one option
   for a WiCAN that changes hands ("Also erase what WiCAN wrote to the SD
   card, and its backup key": the full reset), and the word. The button stays
   off until the word is typed; the option is off unless it is ticked; a
   ticked option sends "full": true and an unticked one sends no "full" at
   all; with no card WiCAN reads in the slot the dialog says that only the
   key goes; Cancel sends nothing.

   The dialog's fit on a phone is part of the claim, which jsdom does not do:
   this probe drives the page in Chrome (playwright) over the mock API.

   python make_preview.py && node probe_factory_reset.mjs [--page <preview.html>] [--shots <dir>]
   ->  FACTORY RESET PROBE PASS */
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

const browser = await chromium.launch({ channel: "chrome" });
const errors = [];

/* a page with its own mock scene, System > Maintenance open, the dialog up */
async function scene({ sd = "mounted", width = 1280, height = 900 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.addInitScript((s) => { window.__mockPreset = { sd: s }; }, sd);
  await page.goto(PAGE + "#/system/maintenance");
  const btn = page.locator("#view button.danger", { hasText: /^Factory Reset$/ });
  await btn.waitFor();
  await btn.click();
  await page.waitForSelector("#modal-root.on .modal [data-frword]");
  await sleep(120);
  return page;
}
const sent = (page) => page.evaluate(() => (window.__mockState.factoryResets || []).slice());
const dialog = (page) => page.evaluate(() => {
  const m = document.querySelector("#modal-root.on .modal");
  if (!m) return null;
  const r = m.getBoundingClientRect(), ok = m.querySelector(".acts button.danger"), cb = m.querySelector("[data-frfull]"), no = m.querySelector("[data-frnocard]");
  return { title: m.querySelector("h3").textContent, text: m.querySelector("p").textContent, acts: [...m.querySelectorAll(".acts .btn")].map((b) => b.textContent.trim()),
    okOff: ok.disabled, ticked: cb.checked, option: cb.closest("label").textContent.trim(), nocard: getComputedStyle(no).display !== "none" ? no.textContent.trim() : null,
    focus: document.activeElement === m.querySelector("[data-frword]"),
    fits: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight,
    /* what is shown (a hidden line has no box) stays inside the dialog */
    inside: [...m.querySelectorAll("label,input,.help,.acts .btn")].every((e) => { const q = e.getBoundingClientRect(); return q.width === 0 || (q.left >= r.left - 0.5 && q.right <= r.right + 0.5); }) };
});
const type = async (page, text) => { const i = page.locator("#modal-root.on [data-frword]"); await i.fill(text); };
const press = (page, label) => page.locator("#modal-root.on .modal .acts .btn", { hasText: label }).click();
const conn = (page) => page.evaluate(() => { const c = window.eval("conn"); return { waiting: c.rebootUntil > Date.now() }; });

try {
  /* 1. the dialog as it opens */
  let page = await scene();
  let d = await dialog(page);
  check("Factory Reset opens a dialog of that name with Cancel and Factory Reset", !!d && d.title === "Factory reset" && d.acts.join("|") === "Cancel|Factory Reset", d && { title: d.title, acts: d.acts });
  check("it says what goes and that the SD card is kept", !!d && /all settings and everything stored on WiCAN/.test(d.text) && /The SD card is kept\./.test(d.text), d && d.text);
  check("the option for the card and the key is there, not ticked", !!d && d.option === "Also erase what WiCAN wrote to the SD card, and its backup key" && d.ticked === false, d && [d.option, d.ticked]);
  check("the button is off until the word is typed, and the cursor is in the field", !!d && d.okOff && d.focus, d && [d.okOff, d.focus]);
  check("nothing about a missing card while a card is in", !!d && d.nocard === null, d && d.nocard);
  check("the dialog fits the window", !!d && d.fits && d.inside, d && [d.fits, d.inside]);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "factory_reset_1_dialog.png") });

  /* 2. the word */
  await type(page, "factory");
  check("half the word keeps the button off", (await dialog(page)).okOff === true);
  await type(page, "Factory-Reset");
  check("the word in other letters keeps it off", (await dialog(page)).okOff === true);
  await type(page, " factory-reset ");
  check("the word with a space around it turns it on", (await dialog(page)).okOff === false);

  /* 3. the info bubble */
  await page.locator("#modal-root.on .modal button.ibtn").click();
  const bub = await page.evaluate(() => { const b = document.querySelector(".ibubble"); if (!b) return null; const q = b.getBoundingClientRect();
    return { title: b.querySelector("b").textContent, text: b.querySelector("p").textContent, fits: q.left >= 0 && q.right <= window.innerWidth && q.top >= 0 && q.bottom <= window.innerHeight }; });
  check("the info bubble says what goes from the card, what stays, what the key means and that files are not overwritten",
    !!bub && bub.fits && /logs, GPX tracks, recorded CAN frames, device logs and backup copies/.test(bub.text) && /your own files on the card stay/.test(bub.text)
    && /opens only with its key file/.test(bub.text) && /deleted, not overwritten/.test(bub.text), bub);
  await page.keyboard.press("Escape");
  check("Escape closes the bubble and leaves the dialog", (await page.locator(".ibubble").count()) === 0 && !!(await dialog(page)));

  /* 4. the plain reset: no "full" in the request */
  check("nothing was sent while the dialog was open", (await sent(page)).length === 0);
  await press(page, "Factory Reset");
  await sleep(300);
  let s = await sent(page);
  check("the plain reset sends the word and no full", s.length === 1 && JSON.stringify(s[0]) === '{"confirm":"factory-reset"}', s);
  check("the page then waits for the restart", (await conn(page)).waiting === true && (await page.locator("#modal-root.on").count()) === 0);
  await page.context().close();

  /* 5. the full reset, a card in */
  page = await scene();
  await page.locator("#modal-root.on [data-frfull]").check();
  d = await dialog(page);
  check("ticking the option with a card in says nothing more and leaves the button off", d.ticked && d.nocard === null && d.okOff, [d.ticked, d.nocard, d.okOff]);
  check("ticked, the dialog no longer says that the SD card is kept", !/SD card is kept/.test(d.text) && /backup copy on the flash\.$/.test(d.text), d.text);
  await page.locator("#modal-root.on [data-frfull]").uncheck();
  check("unticked, it says so again", /The SD card is kept\.$/.test((await dialog(page)).text));
  await page.locator("#modal-root.on [data-frfull]").check();
  await type(page, "factory-reset");
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "factory_reset_2_full.png") });
  await press(page, "Factory Reset");
  await sleep(300);
  s = await sent(page);
  check("the full reset sends the word and full: true", s.length === 1 && JSON.stringify(s[0]) === '{"confirm":"factory-reset","full":true}', s);
  await page.context().close();

  /* 6. Cancel, and a click beside the dialog */
  page = await scene();
  await page.locator("#modal-root.on [data-frfull]").check();
  await type(page, "factory-reset");
  await press(page, "Cancel");
  await sleep(200);
  check("Cancel sends nothing and the page does not wait for a restart", (await sent(page)).length === 0 && (await conn(page)).waiting === false && (await page.locator("#modal-root.on").count()) === 0);
  await page.locator("#view button.danger", { hasText: /^Factory Reset$/ }).click();
  await page.waitForSelector("#modal-root.on .modal [data-frword]");
  d = await dialog(page);
  check("the dialog opens fresh the next time: not ticked, the field empty, the button off", d.ticked === false && d.okOff === true
    && (await page.locator("#modal-root.on [data-frword]").inputValue()) === "", [d.ticked, d.okOff]);
  await page.mouse.click(5, 5);
  await sleep(200);
  check("a click beside the dialog closes it and sends nothing", (await page.locator("#modal-root.on").count()) === 0 && (await sent(page)).length === 0);
  await page.context().close();

  /* 7. no card, and a card WiCAN cannot read */
  for (const sd of ["absent", "exfat"]) {
    page = await scene({ sd });
    d = await dialog(page);
    check("no card WiCAN reads (" + sd + "): nothing is said before the option is ticked", d.nocard === null);
    await page.locator("#modal-root.on [data-frfull]").check();
    d = await dialog(page);
    check("ticked (" + sd + "): the dialog says that only the key goes and that a card put in later is not touched",
      !!d.nocard && /only the backup key is erased/.test(d.nocard) && /a card put in later is not touched/.test(d.nocard) && d.fits && d.inside, d.nocard);
    await page.locator("#modal-root.on [data-frfull]").uncheck();
    check("unticked (" + sd + "): the line goes away again", (await dialog(page)).nocard === null);
    await page.context().close();
  }

  /* 8. a phone */
  page = await scene({ sd: "absent", width: 390, height: 800 });
  await page.locator("#modal-root.on [data-frfull]").check();
  d = await dialog(page);
  check("on a phone the dialog with its extra line fits the screen", d.fits && d.inside, [d.fits, d.inside]);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "factory_reset_3_phone.png") });
  await page.context().close();

  /* the Maintenance page asks for its on-demand chunk (web/diag.js), which the one-file preview does not have */
  const real = errors.filter((e) => !/ERR_FILE_NOT_FOUND/.test(e));
  check("no page error and no console error", real.length === 0, real.slice(0, 3));
} catch (e) {
  check("the probe ran to its end", false, String(e && e.stack || e).slice(0, 600));
} finally {
  await browser.close();
}
console.log(fails ? `FACTORY RESET PROBE FAIL (${fails})` : "FACTORY RESET PROBE PASS");
process.exit(fails ? 1 : 0);
