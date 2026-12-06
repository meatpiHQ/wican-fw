# Binary CAN records over BLE

Command: `.\test.ps1 blecanraw` (= `ble_pi_run.py ble_can_raw_pi.py --dut <ip> --stage configure\|ble\|restore`, ON rpi001)

Needs: main fw on DUT (`can_manager.enabled`) + rpi001 (UB500 + bleak) + ECU sim v2 on the bus with `broadcast_enabled`

Moved from the `TESTING.md` test-kinds table on 2026-10-31 (the row's detail cell, whole, as paragraphs). The index row and the other stages: [../TESTING.md](../TESTING.md).

**Binary CAN records over BLE** (`ble_can_raw_pi.py` → `BLE CAN RAW PASS`; ~3 min, 2 planned reboots): the `can <-raw-> ble` bridge on the data pipe FFF1/FFF2, i.e. the compact dialect a phone app should use instead of slcan ASCII (one record per frame, `id u32 LE, flags, dlc, ts_us u32 LE, data`, 10-18 B, the timestamp taken in the CAN RX interrupt; `BLE_API.md` 4.1/4.2). Configure = BLE on + bridge row `br_ble_can` next to the 5 standing bridges (the `can` jack fans out) + `sta_ble_handover` OFF, one reboot; the bench then waits for the STA on the hotspot (a post-reboot resolve can land on the DUT's AP address, which the BLE leg takes the Pi off). BLE leg = pair fresh, subscribe FFF1, parse the record stream by `6 + dlc`: A the live bus (the simulator's broadcast) for 8 s: records/s, bytes/record, records straddling notifications, 0 malformed; B 20 x `7DF 02 01 00 ..` written as records 150 ms apart → 20 answers `7E8 06 41 00 ..`; C a 29-bit record steps the native `/api/can` tx counter; D `br_ble_can` stats.

**Bench 2026-09-21: PASS** (three runs). Pre-timestamp layout: 59 records in 8 s at exactly 14.0 B/record, 0 malformed, 0 straddling, 20/20 answered p50 176 ms. Timestamped layout (final): 698 records in 8 s at exactly 18.0 B/record (ids 730/738/7A0/7A8/7B3/7BB/7C6/7CE), 0 malformed, 0 straddling, timestamps all non-zero and monotonic, device time span 8.08 s vs the Pi's 7.96 s over the same records (the ISR clock is right; a first run read 15.5 s over 8 s because the pipe was draining a backlog, so the check is judged only when records ~= bus rx), bus rx +687 vs 698 records, 20/20 answered p50 364 ms / max 771 ms, the 29-bit write stepped tx 20→21. A middle run on a burstier sim boot (7EC at 44 fps on top) got 16/20 at p50 552 ms: the reply shares the notification pipe's drop budget, so the check is >= 15/20 with 20/20 as a WARN. `send_errors` in the bridge stats are the frames pumped while no BLE client was connected (harmless, noted in the brief).

**2026-10-31 on the Lean Bluetooth memory profile (ble_manager v5, the final image): `BLE CAN RAW PASS` (111 s: 121 records in 8 s from 0C0/1A0, 20/20 answered, the 29-bit write, 0 E lines). The first run that day failed leg A alone, 0 records and the DUT's CAN rx +0: the simulator's `broadcast_enabled` was off (an earlier bench had left it so), nothing to forward; switched on for the run and put back off after. Leg A needs the simulator broadcasting.**

**2026-11-01 01:59 and 02:08 (the NimBLE host task on a 6 KB PSRAM stack, `internal/TASK_ble_host_psram.md`):** the chained run FAILed leg A alone the same way (0 records in 8 s, ids [], every other leg green: 20/20 answered, the 29-bit write, 0 E lines, the restore clean): the simulator's `broadcast_enabled` was off again (the 2026-10-31 run had put it back off, as it says above). Switched on (`PUT /api/settings/ecu_sim` on the simulator + submit, one simulator reboot) and re-run alone: **`BLE CAN RAW PASS`, 113 s: 122 records in 8 s from 0C0/1A0 at 17.3 B/record, 15.25 rec/s, 0 malformed, timestamps monotonic, the device's 8.06 s vs the Pi's 7.94 s, 20/20 answered p50 113 ms, the 29-bit write, 0 E lines, 0 unexpected resets.** Reports `2026-11-01_0159_blecanraw.md` (FAIL, the rig) and `2026-11-01_0208_blecanraw.md` (PASS). A chain that includes this stage should switch the simulator's broadcast on first (the way `can_selftest_bench.py` does with `sim_broadcast()`), or the stage should stage it itself.

**2026-11-02 15:25 (the 4.x parity of Bluetooth, `internal/TASK_ble_address_pairing.md`): the
first run FAIL on leg A alone** (`0 records in 8.0 s`, every other leg green incl. B 20/20
and the 29-bit record; the restore clean): the simulator's `broadcast_enabled` had been PUT
but not submitted, and the simulator, like the WiCAN, applies a setting at its restart
(`bench_bus.sim_set` does the `POST /api/settings/submit`; a bare PUT stages only). The
bench itself now disables the factory `br_ble_obd` while its `br_ble_can` row runs (one
enabled bridge per `ble` end) and restores it: `configure_bridge_slot_free` counted 5
standing bridges. The re-run with the broadcast live is the next record.

**2026-11-02 15:36 (the same image, the simulator's broadcast submitted): BLE CAN RAW PASS**
(111.7 s): leg A 120 records in 8 s (ids 0C0, 1A0), B 20/20 answered, the 29-bit record,
the bridge stats, the restore clean (the factory `br_ble_obd` back enabled, 0 E lines, no
new fault, no unexpected reset). The simulator's broadcast was put back off afterwards.

**2026-12-05, the bench's closing check.** `restore_no_unexpected_resets` compared the unit's count of unexpected resets with zero. That count is one over the unit's whole history, so the check went red on a unit whose history holds a crash that another stage provokes on purpose (the bench unit reads 3 since `fwupdate`'s rollback leg of 2026-12-04). The count at the start of the run is the reference now, as in `blehttp` since 2026-12-04 ([blehttp.md](blehttp.md)).

**2026-12-05 13:19, with that change: `BLE CAN RAW PASS`, 98 s** (the plain build `a00b924c...`, 4,450,416 bytes; `test-reports/2026-12-05_1319_blecanraw.md`). Every check green; the closing check read `unexpected_resets 3 at the start, 3 now` (the three crashes the stage `fwupdate` had made on purpose an hour earlier: with the comparison against zero this run would have been red). 0 E lines, no new fault, the settings as found, the bridge removed.

**2026-12-05 18:12 (the plain build `7c6902ca...`, 4,461,680 bytes, with the Bluetooth pairing window of that day): `BLE CAN RAW PASS`, 99.6 s** (`test-reports/2026-12-05_1812_blecanraw.md`). 29 checks green. The bench stores `pairing_window_min` 0 for its run since that day and puts the found value back, like `blehttp` ([blehttp.md](blehttp.md)). 0 E lines, no new fault, no unexpected reset, the settings as found, the bridge removed.
