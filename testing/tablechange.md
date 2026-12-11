# A reading asked from the tables before is not stored

Command: `.\test.ps1 tablechange` (the bench unit: `-DeviceId 14c19f457fd9`), or by hand `python tools/testbench/obd/table_change_bench.py [--dut localhost:18081] [--rounds 20] [--same-rounds 10] [--out DIR]` behind `ssh -N -L 18081:<the unit's address>:80 rpi001`

Needs: the main firmware on the unit on the bench AP, ECU sim v2 as the car (it answers `010C`), the supply above the sleep voltage. No PCAN, no browser.

The index row and the other stages: [../TESTING.md](../TESTING.md).

## Tools, wiring, procedure

- **Tools:** ECU sim v2 with its HS CAN at 500 kbit/s, 11-bit OBD answers on; Python 3 on the PC (the standard library only).
- **Wiring:** the unit in ECU sim v2's OBD socket (pins 6 and 14 = HS CAN, pin 16 = the supply). Nothing else on the bus is needed; nothing may send the CAN id 0x6F1.
- **Host setup:** the unit reachable through the bench Pi (`rpi001`); `test.ps1` opens the tunnel on port 18081 itself.
- **Procedure:** `.\test.ps1 tablechange -DeviceId <id>`; nothing to prepare on the unit, its tables and autopid settings are saved first and put back at the end.
- **Pass:** the last line is `TABLE CHANGE PASS` (every check `[ok]`, no new E line, no new fault, no unexpected restart). Any `[FAIL]` line names the check and the rounds; every round prints what it saw.

## What it covers

The poller picks a row, copies it with its parameters and asks the chip
outside its lock. Tables that are stored in that time (Apply Configuration,
a profile, a DBC add, another car's tables) clear the stored values. Until
2026-12-11 the answer was stored behind that, at the old row's place in the
value list and judged by the old row's limits (the component's README, "A
reading asked from the tables before"). The stage stores tables while a
request is out and looks at what `GET /api/autopid` shows afterwards.

Table A is one standard PID (`EngineRPM`, `010C`) with Min 100000 in a
group with a 100 ms cycle. A standard PID below its Min is set to the limit,
so the value reads 100000 (a number the car never sends), and a request is
out nearly all the time.

- **t0** the unit answers; its tables and autopid settings are saved;
  Automate on with the standard and the custom switch on (a switch that was
  off is set and the unit restarted, counted as planned).
- **t1 another parameter's place (20 rounds).** Table A, wait for 100000,
  then at a random moment table B: no PID, one CAN filter on 0x6F1 with the
  parameter `GHOST`. Its place in the value list is the one `EngineRPM` had.
  Nobody sends 0x6F1, so `GHOST` must have no value for the 3 s looked at,
  in every round. Also checked: table A was polled in every round.
- **t2 a PID switched off (10 rounds).** Table A, then the same table with
  the PID's own switch off (what a user does who switches a PID off and
  presses Apply Configuration). Nothing asks it any more: `EngineRPM` must
  have no value for the 3 s looked at, in every round.
- **t3 the same place, the old limit (10 rounds).** Table A, then the same
  table without the Min. From the PUT's answer on no value may be 100000,
  and the car's own value arrives within 4 s, in every round. The looks come
  as fast as the unit answers for the first 1.5 s (about 30 of them).
- **t4 the unit's own count.** `stats.late_readings` of `GET /api/autopid`
  rose over the rounds: the unit left readings out, so the rounds did meet
  requests that were out when the tables changed. Without this a green t1
  to t3 could be 40 rounds that all fell between two requests.
- **t5 restore.** The tables and the settings go back and are read back as
  found; no new E line in the unit's log, no restart beyond the planned
  ones, no new fault.

The scheduler's half of the rule (the late answer sets no turn and no fail
streak for a row of the new tables) is the host test `test_table_gen.c`
(`.\test.ps1 host autopid`).

## What it does not cover

- The other ways tables are stored (a profile import, a DBC add, a car
  switched by the detection): they end in the same reload
  (`autopid_reload_config()`), only `PUT /api/autopid/config` is driven
  here.
- The event rules' memory of a place and the J1939 rows' memory of what
  they published last: both carry the generation since the fix, by reading.
  A late write there needs a rule on the parameter or a J1939 network in
  the same window; no stage builds that.
- A filter fed by WiCAN's CAN interface (`filters_via_can`): it takes its
  filter under the same lock and publishes through the same function, no
  frame is sent here.
- A slow request (a multi-frame reply, a K-line car): the window is longer
  there, the rule is the same.

## Records

**2026-12-11 13:28, `.\test.ps1 tablechange -DeviceId 14c19f457fd9`:
`TABLE CHANGE PASS`, 16 checks, no restart, 225 s** (report
`test-reports/2026-12-11_1328_tablechange.md`), on the build with the fix
(image 4,533,136 bytes, sha256 `a564c45d50fe...`, ELF `a1dde1e1d9875841`,
put on the unit with `upload_confirm_bench.py --no-cut --no-sleep`: `UPLOAD
CONFIRM PASS`). t1: `GHOST` empty in 20 of 20 rounds, table A polled in
every round. t2: `EngineRPM` empty in 10 of 10. t3: 27 to 31 looks with a
value a round, none of them 100000, the car's own value 0.03 to 0.09 s
after the PUT's answer. t4: `stats.late_readings` 0 to 20. t5: the tables
back (`{"ok":true,"pids":29,"params":30}`) and read back as found, no new E
line, no fault, boot count unchanged. The steps by hand that found the
fault (the last record below), on the same build at 14:01: `GHOST` empty in
20 of 20 rounds.

**2026-12-11 13:17, the same stage on the build before the fix (ELF
`2dd1f4e6cf9af59a`): `TABLE CHANGE FAIL`, 4 of 16** (report
`test-reports/2026-12-11_1317_tablechange.md`). t1: `GHOST` read 100000 in
14 of 20 rounds, first seen 0.23 to 0.69 s after the table, one reading (one
time stamp), still there after the 3 s looked at. t2: `EngineRPM` read
100000 in 2 of 10 rounds (0.06 and 0.25 s after the table, kept). t3: the
old limit showed in 1 of 10 rounds (1 of 27 looks). t4: no
`stats.late_readings` in the answer. t5 green: the unit as found.

**2026-12-11 13:13, the first version of the stage on the same build:
`TABLE CHANGE FAIL`, 2 of 15** (report
`test-reports/2026-12-11_1313_tablechange.md`): t1 16 of 20; the leg for the
old limit 0 of 10, because it looked once a second (see the traps). It
became t3 with the fast looks, and t2 was added.

**2026-12-11, by hand before the stage existed** (the steps of t1, 20
rounds): `GHOST` read 100000 in 17 of 20 rounds, 0.03 to 0.68 s after the
PUT, one time stamp, kept for the 3 s watched. Found by a page leg of
`canfilters` that read `EngineRPM` once right after the table without Min
was applied and got 100000 ([canfilters.md](canfilters.md), the record of
12:45).

## Traps

- **At the same place a late reading lives for one poll.** When the new
  table still asks the row, the next answer overwrites the late one: about
  100 ms at this cycle. A look a second finds nothing (the first version:
  0 of 10 on the faulty build). Look as fast as the unit answers (t3), or
  store a table that no longer asks the place (t1, t2): there the late
  reading stays for good.
- **Not every round meets a request that is out.** The PUT falls between
  two requests in some rounds: the faulty build showed 14, 16 and 17 of 20,
  never 20. One round proves nothing in either direction, hence the round
  counts and t4.
- **`null` is the proof, not a missing parameter.** `GET /api/autopid`
  lists a parameter that has no value with `"value": null`. A parameter
  that is not listed at all means the table was not stored: the legs check
  the PUT's 200 first.
- **A standard PID is not dropped by its limit.** It is set to the limit;
  every other row's reading outside its limits is dropped. The stage needs
  the first kind to get a value the car never sends.
