#!/usr/bin/env python3
"""The Bluetooth pairing window on real hardware (2026-12-05): the legs
that ble_security_test.py runs behind its own (the stage `blesec`).

A new phone pairs only while pairing is open (ble_manager, README "The
pairing window"): for the minutes of `pairing_window_min` after Bluetooth
was switched on, after a new passkey, and after the owner asked (POST
/api/ble/pairing, the device's button). One phone an opening. A phone that
is paired connects at any time. The bench's other legs run without a window
(`pairing_window_min` 0: the central pairs again and again); these set one.

  off     with Bluetooth off the route answers 409, what is no body of it
          400, and a GET nothing
  on      the start that follows "Bluetooth switched on" opens pairing for
          5 minutes by itself: GET /api/ble, the unit's log, a record
          `ble_pairing` by the device in the security log
  closed  the owner closes it; the RIGHT passkey is then turned away before
          it comes into play (the guard counts nothing), on the air a
          disconnect with Authentication Failure, in the security log
          `ble_pair_failed` with `pairing is closed`
  open    POST /api/ble/pairing opens it (filed with the sender's address);
          the right passkey pairs, and that pairing closes the window
  paired  the paired central reconnects with pairing closed, without a
          passkey; a central that lost its bond is turned away, and the
          pairing the unit holds stays (it works again after the next
          opening)
  key     a new passkey and a window of 1 minute: the start opens pairing
          for 60 s, saying why, and the time ends it
  start   an opening does not outlive a restart: a plain start has pairing
          closed

Not shown here: a short press of the device's button (it needs a hand; the
press itself is host-tested, `.\\test.ps1 host button_manager`), the LED,
and a second phone.

Four planned restarts, about six minutes. The caller hands in its own
helpers (the module `t`): api, check, probe, remove_bond, scan_addr,
wait_dut, submit_reboot, put_doc, ble_state, ring_text, air_log.
"""
import time

WINDOW_MIN = 5


def put_ble(t, usb, **keys):
    """The unit's Bluetooth document with `keys` changed."""
    doc = t.api(usb, "/api/settings/ble_manager")[1]
    doc.update(keys)
    return t.put_doc(usb, "ble_manager", doc)


def restart(t, usb, what):
    t.submit_reboot(usb)
    print(f"  {what}, rebooting...")
    time.sleep(10)
    if not t.wait_dut(usb):
        t.check(f"window: the DUT came back ({what})", False)
        return False
    time.sleep(6)
    return True


def window(t, usb):
    s = t.ble_state(usb)
    return s.get("pairing_enabled"), s.get("pairing_left_s"), s.get("pairing_window_s")


def newest(t, usb, cls, event):
    """The newest record of `event` in the security log's class `cls`."""
    st, doc = t.api(usb, f"/api/security/log?class={cls}&limit=12")
    if st != 200 or not isinstance(doc, dict):
        return {}, doc
    return next((e for e in doc.get("events", []) if e.get("event") == event), {}), doc


def ask(t, usb, body):
    st, ans = t.api(usb, "/api/ble/pairing", "POST", body)
    return st, ans


def leg_window(t, usb, bench, addr, passkey):
    """Returns the address the unit advertises with at the end. Leaves
    Bluetooth on with `passkey` and no window, as the caller's other legs
    found it."""
    if "pairing_left_s" not in t.ble_state(usb):
        t.check("window: /api/ble carries the pairing window's fields", False,
                "this firmware has no pairing window")
        return addr

    # ---- off -----------------------------------------------------------------------------
    # the caller's passkey is in force (its bonds leg restarted with it): the start that switches
    # Bluetooth on below is no start with a new passkey
    put_ble(t, usb, enabled=False, pairing_window_min=WINDOW_MIN, passkey=passkey)
    if not restart(t, usb, "Bluetooth off"):
        return addr
    st, ans = ask(t, usb, {"open": True})
    t.check("off: with Bluetooth off the route answers 409 in words",
            st == 409 and "Bluetooth is off" in str(ans), f"{st} {str(ans)[:80]}")
    st, ans = ask(t, usb, {"open": "yes"})
    st2, _ = t.api(usb, "/api/ble/pairing")
    # the route exists for POST only: the server answers another method like an address it does not have
    t.check("off: a body without a true or false is 400, and the route answers no GET",
            st == 400 and st2 in (404, 405), f"{st} {str(ans)[:60]}; GET {st2}")

    # ---- on: the start behind "switched on" -----------------------------------------------
    put_ble(t, usb, enabled=True, pairing_window_min=WINDOW_MIN, passkey=passkey)
    if not restart(t, usb, "Bluetooth on, a window of 5 minutes"):
        return addr
    is_open, left, win = window(t, usb)
    t.check("on: the start behind Bluetooth switched on opens pairing for 5 minutes",
            is_open is True and win == WINDOW_MIN * 60 and 200 <= (left or 0) <= WINDOW_MIN * 60,
            f"pairing_enabled {is_open}, pairing_left_s {left}, pairing_window_s {win}")
    said = [ln for ln in t.ring_text(usb).splitlines() if "pairing is open for" in ln]
    t.check("on: the unit says so in its log, and why",
            bool(said) and "300 s (Bluetooth was switched on)" in said[-1],
            said[-1][-90:] if said else "no line in the log")
    rec, _ = newest(t, usb, "change", "ble_pairing")
    t.check("on: the security log has it as the device's own doing, with the reason",
            rec.get("via") == "device" and rec.get("detail") == "Bluetooth was switched on"
            and rec.get("who") == "", str({k: rec.get(k) for k in ("via", "who", "detail")}))
    addr = t.scan_addr(bench) or addr

    # ---- closed: the right passkey is turned away -------------------------------------------
    st, ans = ask(t, usb, {"open": False})
    is_open, left, _ = window(t, usb)
    t.check("closed: the owner closes pairing",
            st == 200 and isinstance(ans, dict) and ans.get("pairing_enabled") is False
            and is_open is False and left == 0, f"{st} {str(ans)[:80]}; then {is_open}, {left}")
    t.remove_bond(bench, addr)
    t.air_log(bench, True)
    r = t.probe(bench, addr, passkey, "pair")
    reasons = t.air_log(bench, False)
    s = t.ble_state(usb)
    away = [ln for ln in t.ring_text(usb).splitlines() if "turned away: pairing is closed" in ln]
    t.check("closed: the right passkey is turned away, and the unit says why in its log",
            "ok=True" not in r and bool(away), r.strip().splitlines()[0][:90]
            + (f"; {away[-1][-80:]}" if away else "; no line in the log"))
    t.check("closed: the guard counted nothing (the passkey never came into play)",
            s.get("pair_failed") == 0 and s.get("pair_wait_s") == 0,
            f"pair_failed {s.get('pair_failed')}, pair_wait_s {s.get('pair_wait_s')}")
    t.check("closed: on the air the refusal is a disconnect with the reason Authentication Failure (0x05)",
            "(0x05)" in reasons, " | ".join(x.strip() for x in reasons.splitlines())[:160] or "no disconnect seen")
    rec, _ = newest(t, usb, "access", "ble_pair_failed")
    t.check("closed: the security log has the refusal with `pairing is closed`",
            rec.get("via") == "ble" and rec.get("detail") == "pairing is closed",
            str({k: rec.get(k) for k in ("via", "detail", "count")}))

    # ---- open: the owner asks, one phone pairs, the window closes ----------------------------
    st, ans = ask(t, usb, {"open": True})
    is_open, left, _ = window(t, usb)
    t.check("open: POST /api/ble/pairing opens it for 5 minutes",
            st == 200 and isinstance(ans, dict) and ans.get("ok") is True
            and ans.get("pairing_enabled") is True and ans.get("pairing_left_s") == WINDOW_MIN * 60
            and is_open is True and 280 <= (left or 0) <= WINDOW_MIN * 60,
            f"{st} {str(ans)[:90]}; then {is_open}, {left}")
    rec, doc = newest(t, usb, "change", "ble_pairing")
    t.check("open: the security log has it with the sender's address and the time it lasts",
            rec.get("via") == "http" and rec.get("detail") == "5 min" and bool(rec.get("who"))
            and rec.get("who") == (doc.get("you") if isinstance(doc, dict) else None),
            str({k: rec.get(k) for k in ("via", "who", "detail")}))
    t.remove_bond(bench, addr)
    r = t.probe(bench, addr, passkey, "pair")
    t.check("open: the right passkey pairs", "ok=True" in r, r.strip())
    is_open, left, _ = window(t, usb)
    done = [ln for ln in t.ring_text(usb).splitlines() if "a phone paired: pairing is closed again" in ln]
    t.check("open: that pairing closed the window (one phone an opening)",
            is_open is False and left == 0 and bool(done), f"pairing_enabled {is_open}, pairing_left_s {left}, "
            + ("said in the log" if done else "no line in the log"))

    # ---- paired: the bond works with pairing closed; a lost bond does not end it --------------
    r = t.probe(bench, addr, passkey, "reconnect")
    t.check("paired: the paired central reconnects with pairing closed, without the passkey",
            "bond_persisted=True" in r, r.strip())
    t.remove_bond(bench, addr)
    r = t.probe(bench, addr, passkey, "pair")
    s = t.ble_state(usb)
    t.check("paired: a central that lost its bond is turned away while pairing is closed",
            "ok=True" not in r and s.get("pairing_enabled") is False and s.get("pair_failed") == 0,
            r.strip().splitlines()[0][:90] + f"; pair_failed {s.get('pair_failed')}")
    ask(t, usb, {"open": True})
    t.remove_bond(bench, addr)
    r = t.probe(bench, addr, passkey, "pair")
    t.check("paired: after the next opening it pairs again", "ok=True" in r, r.strip())
    t.remove_bond(bench, addr)

    # ---- key: a new passkey opens it, the time ends it --------------------------------------
    other = (passkey + 4409) % 1000000
    if other in (123456, passkey):
        other = (other + 1) % 1000000
    put_ble(t, usb, enabled=True, pairing_window_min=1, passkey=other)
    t0 = time.time()
    if not restart(t, usb, "a new passkey, a window of 1 minute"):
        return addr
    is_open, left, win = window(t, usb)
    said = [ln for ln in t.ring_text(usb).splitlines() if "pairing is open for" in ln]
    t.check("key: the start with a new passkey opens pairing for the minute that is set, and says why",
            is_open is True and win == 60 and 0 < (left or 0) <= 60 and bool(said)
            and "60 s (a new passkey)" in said[-1],
            f"pairing_enabled {is_open}, pairing_left_s {left}, pairing_window_s {win}; "
            + (said[-1][-60:] if said else "no line in the log"))
    time.sleep((left or 0) + 3)
    is_open, left, _ = window(t, usb)
    over = [ln for ln in t.ring_text(usb).splitlines() if "pairing is closed again (its time is over)" in ln]
    t.check("key: the time ends the opening by itself, and the unit says so",
            is_open is False and left == 0 and bool(over),
            f"pairing_enabled {is_open}, pairing_left_s {left}, {int(time.time() - t0)} s after the save; "
            + ("said in the log" if over else "no line in the log"))

    # ---- start: an opening does not outlive a restart ----------------------------------------
    st, ans = ask(t, usb, {"open": True})
    is_open, _, _ = window(t, usb)
    t.api(usb, "/api/restart", "POST")
    print("  rebooting with pairing open...")
    time.sleep(14)
    if not t.wait_dut(usb):
        t.check("start: the DUT came back after the restart", False)
        return addr
    time.sleep(5)
    after, left, _ = window(t, usb)
    said = [ln for ln in t.ring_text(usb).splitlines() if "pairing is closed: a paired phone connects as before" in ln]
    t.check("start: a plain start has pairing closed, whatever was open before it",
            st == 200 and is_open is True and after is False and left == 0 and bool(said),
            f"before {is_open}, after {after}, {left}; " + ("said in the log" if said else "no line in the log"))

    # as the caller's legs found it: the run's passkey, no window (the restore puts the found document back)
    put_ble(t, usb, enabled=True, pairing_window_min=0, passkey=passkey)
    return t.scan_addr(bench) or addr
