/* Probe (2026-12-08, the EU cybersecurity list's item C6): the Certificates
   card says how the unit treats a server certificate's dates right now.

   The unit checks the dates of a server's certificate once its clock is set.
   A unit without a clock does not judge them (it would refuse every server
   as "not valid yet"), except that a certificate that ran out before this
   firmware was built is refused all the same. `dates` of GET /api/certs
   says which of the two holds (`judged`) and the day (`floor`).

   Ali's rule for the page: simple and clean. So the card is as it was while
   the dates are judged (the normal state), and carries ONE note while they
   are not.

   Covered, over the mock's /api/certs:
     - the clock set: the card has no note
     - the clock not set: one warn note; it says the dates are not checked
       yet, that connections still work, the day before which a certificate
       is refused, and when the check starts
     - no floor day in the answer: the note without that sentence
     - a firmware that sends no `dates`: the card as it was, no error
     - the Status page's Clock row is the sentence it was (the note lives on
       the Certificates card only)
     - no long dash in the note
   Prints `CERT DATES PROBE PASS`. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function scene(preset, hash = "#/system") {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/" + hash,
    pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = preset;
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
      if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
    },
  });
  await sleep(1800);
  const w = dom.window, d = w.document;
  const card = [...d.querySelectorAll(".section")].find((c) => /^Certificates/.test(((c.querySelector("h3") || {}).textContent || "").trim()));
  const notes = card ? [...card.querySelectorAll(".cert-dates .note")] : [];
  return { w, d, card, notes, errs, close: () => w.close() };
}

(async () => {
  /* ---- the clock set: the card as it was ---- */
  let s = await scene({});
  check("the Certificates card is on the System page", !!s.card);
  check("it lists the certificate set of the mock", !!s.card && /homeca/.test(s.card.textContent));
  check("the clock set: no note on the card", s.notes.length === 0, s.notes.map((n) => n.textContent));
  check("no script error in the page", s.errs.length === 0, s.errs.slice(0, 2));
  s.close();

  /* ---- the clock not set: one note ---- */
  s = await scene({ clockUnset: true });
  const text = s.notes.length ? s.notes[0].textContent.trim() : "";
  check("the clock not set: one note on the card", s.notes.length === 1, s.notes.length);
  check("it is a warning note, not a red one", s.notes.length === 1 && /\bwarn\b/.test(s.notes[0].className), s.notes[0] && s.notes[0].className);
  check("it says the dates are not checked yet and that connections still work",
    /^WiCAN's clock is not set, so it does not check the dates of a server's certificate yet\. Connections still work\./.test(text), text);
  check("it names the day before which a certificate is refused all the same", / A certificate that ran out before 2026-12-07 is refused all the same\./.test(text), text);
  check("it says when the check starts", /The dates are checked as soon as the time is known \(it is set from the internet when WiCAN is online\)\.$/.test(text), text);
  check("no long dash in the note", ![...text].some((c) => c.charCodeAt(0) >= 0x2012 && c.charCodeAt(0) <= 0x2015));
  check("the list of sets is still there under it", !!s.card && /homeca/.test(s.card.textContent));
  check("no script error in the page (no clock)", s.errs.length === 0, s.errs.slice(0, 2));
  s.close();

  /* ---- no floor day in the answer ---- */
  s = await scene({ certDates: { judged: false, floor: "" } });
  check("no floor day: the note without the sentence about it", s.notes.length === 1 && !/ran out before/.test(s.notes[0].textContent) && /Connections still work\. The dates are checked as soon as/.test(s.notes[0].textContent), s.notes[0] && s.notes[0].textContent);
  s.close();

  /* ---- an older firmware: no `dates` ---- */
  s = await scene({ clockUnset: true, certDates: null });
  check("a firmware that sends no `dates`: the card as it was, no note, no error", !!s.card && s.notes.length === 0 && /homeca/.test(s.card.textContent) && s.errs.length === 0, s.errs.slice(0, 2));
  s.close();

  /* ---- the Status page's Clock row is unchanged ---- */
  s = await scene({ clockUnset: true }, "#/status");
  const kv = [...s.d.querySelectorAll("#view dl.kv dt")].map((dt) => [dt.textContent.trim(), (dt.nextElementSibling || {}).textContent || ""]);
  const row = kv.find((x) => x[0] === "Clock");
  check("the Status page's Clock row is the sentence it was", !!row && row[1] === "not set, waiting for an internet time sync (log rows carry the uptime since boot)", row && row[1]);
  s.close();

  console.log(fails ? "CERT DATES PROBE FAIL (" + fails + ")" : "CERT DATES PROBE PASS");
  process.exit(fails ? 1 : 0);
})();
