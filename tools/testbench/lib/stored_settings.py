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
