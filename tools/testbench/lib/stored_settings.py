"""The settings a bench found, with the values the unit really holds (2026-12-03).

Since 2026-12-03 a settings answer (GET /api/settings/<component>) hides, on
top of the passwords: the Bluetooth passkey (`ble_manager.passkey`, served as
null), the dongle's SIM PIN (`espnetlink.sim_pin`) and the two webhook
addresses (`ha_webhooks.url`, `url2`), served as "". The same value sent back
keeps whatever the unit holds at that moment. So a bench that reads the
answer, sets a value of its own and later puts "what it found" back would
leave its own value on the unit, and a bench that pairs with the unit's
passkey could not read it.

The settings export (GET /api/settings/backup) is the one settings route that
carries everything as stored. `as_stored()` fills the hidden keys of an answer
from it, so the document a bench keeps as "found" restores exactly, as it did
before the keys were hidden. Passwords are not filled in (they never were: no
bench reads one back).

Pure, no dependency: imported by lib/pcbench.py and lib/dp_bench.py (their
Dut.settings()) and by the standalone Bluetooth scripts, on the PC and on the
Pi (the whole testbench tree is synced there).
"""

#: component -> the keys its settings answer hides besides the passwords
HIDDEN = {
    "ble_manager": ("passkey",),
    "espnetlink": ("sim_pin",),
    "ha_webhooks": ("url", "url2"),
}


def hides(component, doc):
    """True when `doc` (a settings answer) carries a hidden key as served:
    worth one more request for the export."""
    return isinstance(doc, dict) and any(
        k in doc and doc[k] in (None, "") for k in HIDDEN.get(component, ()))


def as_stored(doc, component, export):
    """`doc` with its hidden keys as the unit holds them.

    `export` is the JSON of GET /api/settings/backup, or a callable that
    returns it (asked only when the answer hides something). An older
    firmware that still serves the values, an export that did not answer or a
    component it does not carry leave `doc` as it is. Returns `doc`."""
    if not hides(component, doc):
        return doc
    if callable(export):
        try:
            export = export()
        except Exception:        # the bench goes on with the answer as served
            export = None
    if not isinstance(export, dict):
        return doc
    held = ((export.get("components") or {}).get(component) or {}).get("data") or {}
    for key in HIDDEN[component]:
        if key in doc and doc[key] in (None, "") and held.get(key) not in (None, ""):
            doc[key] = held[key]
    return doc


def for_put(doc, component):
    """The PUT body that makes the unit hold `doc`: a hidden key that is to
    be empty is left out. A blank would keep what the unit holds, while a
    key left out takes its default, which is empty for the three text keys.
    (The passkey is a number and never empty: it always goes out.)"""
    names = HIDDEN.get(component, ())
    return {k: v for k, v in doc.items() if not (k in names and v == "")}


#: the factory passkey. Since 2026-12-04 a unit refuses to switch Bluetooth on
#: with it (ble_manager: "Bluetooth needs a passkey of your own")
FACTORY_PASSKEY = 123456
#: the passkey a bench stores when the unit holds the factory one (the one the
#: stages blesec, blehttp, blej2534 and blethru have always used)
BENCH_PASSKEY = 421337


def bench_passkey(doc):
    """The passkey a bench switches Bluetooth on with and pairs with.

    `doc` is the unit's ble_manager settings with the passkey as stored
    (`as_stored()`). The unit's own passkey when it holds one; BENCH_PASSKEY
    when it holds the factory passkey or none could be read. The bench sends
    it with the PUT that switches Bluetooth on (`enabled: true` with the
    factory passkey is refused with 400) and puts `doc` back at the end:
    `enabled: false` with the factory passkey is a state the unit accepts.

    Two things follow from a passkey that changes. The unit forgets every
    stored pairing at the next start of its Bluetooth stack ("a new passkey
    ends the stored pairings"), so a bench never counts on a bond from a run
    under another passkey. And a pairing with a wrong passkey is counted by
    the unit's pairing guard (two free, then a growing wait): a client never
    guesses the passkey, it takes this one or the one it is given."""
    key = doc.get("passkey") if isinstance(doc, dict) else None
    try:
        key = int(key)
    except (TypeError, ValueError):
        key = None
    return BENCH_PASSKEY if key in (None, FACTORY_PASSKEY) else key


def no_pairing_window(doc):
    """`doc` (the ble_manager document a bench is about to store) without a
    pairing window. Returns `doc`.

    Since 2026-12-05 a new central pairs only while pairing is open: for the
    minutes of `pairing_window_min` after Bluetooth was switched on or the
    passkey changed, or after the owner asked, and one central an opening
    (ble_manager, README "The pairing window"). A bench removes its bond and
    pairs again, more than once and for longer than a window lasts, so it
    stores 0 with the document that switches Bluetooth on: pairing is then
    open from every start, with no end, as it was before the window. The
    document the bench found goes back at its end, the found minutes with it.
    A firmware without the key keeps its document as it is. The window itself
    is the business of the stage `blesec` (ble_pairing_window_legs.py)."""
    if isinstance(doc, dict) and "pairing_window_min" in doc:
        doc["pairing_window_min"] = 0
    return doc
