# The J2534 driver DLL over Bluetooth, from this PC

Command: `.\test.ps1 blej2534dll` = `python tools\testbench\ble\ble_j2534_dll_pc.py --dut localhost:18081 --dll <built wican_j2534.dll, 1.11 or later> [--rounds 20] [--skip-layout]` (PC; one ssh forward through rpi001: 18081 to the DUT's port 80)

Needs: main fw on the DUT + this PC's own Bluetooth adapter (the stage switches it on and puts it back as found) + the 32-bit Python (`C:\Users\Ali\idf_tmp\py32\python.exe`: the DLL is 32-bit) + the Python that has bleak and the WinRT packages (`C:\Espressif\tools\python\v5.5.3\venv`, named in the stage: the runner's own Python has neither) + a driver DLL from 1.11 (the stage passes `WICAN_J2534_DLL` when set, else `..\..\wican-j2534-driver\build\Release\wican_j2534.dll`) + the ECU simulator answering 7E0

The index row and the other stages: [../TESTING.md](../TESTING.md). The same Bluetooth channel from the Pi, with the wire protocol's own legs: [blej2534.md](blej2534.md). What the driver's open does and why: `wican_ble_open.cpp` in the driver repository (`wican-j2534-driver`). What Windows does with a paired WiCAN: `ble_manager/BLE_API.md` section 6b, "Windows", in the components repository.

## What it covers

The driver's Bluetooth transport (driver 1.11, contributed by Elias Kotlyar as pull request 4 of the driver repository) the way a J2534 application meets it: `wican_j2534.dll` is loaded with ctypes under the 32-bit Python, `WICAN_J2534_BLE` names the unit's Bluetooth address, and this PC's own adapter is the central. The stage prepares the unit the way the WiCAN J2534 Configurator does (the J2534 server and Bluetooth on, `security_request` off), removes a pairing that is there, and pairs with a WinRT custom pairing that gives the unit's passkey.

| Leg | What must hold |
|---|---|
| L1 | `PassThruOpen` over Bluetooth, the versions (`WiCAN v6`, the DLL's own, `04.04`), `PassThruClose` |
| L2 | An ISO15765 channel at 500k with a flow control filter 7E8 / 7E0: every one of `--rounds` requests `22 F1 90` answered with the simulator's VIN (a 20-byte answer in several frames). `METRIC request_to_answer_ms` is the time from `PassThruWriteMsgs` to the answer |
| L3 | One program closes and opens again at once, five times |
| L4 | A program that leaves without `PassThruClose` ends. The first Bluetooth build waited in `DllMain` for a thread Windows had already ended: the program stayed in the task list for ever, kept the unit's link, and `Stop-Process` and `taskkill` refused it |
| L5 | Three requests of 4000 bytes written without reading in between, three answers, the unit's receive buffer (9 KB) not run over (`/api/ble`, `rx_overflow`) |
| L6 | The link drops in the middle of a session (this PC's Bluetooth is switched off): the driver's log has `ble: the Bluetooth link dropped`, `PassThruDisconnect` returns `ERR_DEVICE_NOT_CONNECTED`, the program ends |
| L7 | Bluetooth off on the PC: `PassThruGetLastError` says "Bluetooth is switched off on this PC" |
| L8 | The PC paired while the unit's J2534 server was off, the server switched on afterwards: "The WiCAN does not offer J2534 over Bluetooth". Windows remembers the layout of the pairing and the unit does not announce a change, so FFF5 and FFF6 are not there for that PC until it pairs again. Two planned restarts; `--skip-layout` leaves the leg out |
| L9 | The pairing removed: "The WiCAN is not paired with this PC" |
| beside | No E line of `ble_manager`, `ble_j2534` or `j2534_server` in the unit's log, no restart the bench did not ask for |
| restore | The unit's `j2534_server` and `ble_manager` objects as found, this PC unpaired, its Bluetooth radio as found |

Not covered here: the configurator's own window (it asks for administrator rights), the registry values it saves (`Transport`, `BleAddress`), the installer. The WiFi and USB paths of the driver have their own stages (`j2534std`, `j2534session`, `j2534fc`, `j2534ext`, `j2534tp20`, `j2534vbat`).

## The traps

- **The unit's WiFi is suspended while a Bluetooth central is connected** (`interface_manager.sta_ble_handover`), and the tunnel with it. The stage asks the web API between the legs and waits up to 90 s for an answer.
- **Windows may keep the link, and the service for the program that had it, after that program closed**: under 3 s in one state of this PC, about 20 s in another (refused at 6, 10 and 15 s, given at 25 s, 2026-11-29). A second program that opens in that time is answered "Another program on this PC holds the WiCAN's Bluetooth connection". Each leg is a program of its own, so the stage waits 25 s between them. One program closing and opening again is not affected (L3).
- **This PC's Bluetooth is off as found.** WinRT then throws 0x800710DF with an empty message from a scan. The stage reads the radio's state, switches it on, and puts it back in its `finally`.
- **The first pairing try after the unit restarted fails at once now and then** (2 of 14 on 2026-11-29, both with `security_request` true): the stage tries twice, as the configurator does.
- **The unit keeps a bond for this PC.** There is no call that removes one; it holds three and the oldest goes when a fourth pairs.
- **A layout Windows remembers cannot be refreshed from a program**: an uncached lookup by UUID on a paired WiCAN throws 0x80070016. L8 therefore ends with the pairing removed, not repaired.
- The runner's Python (`$script:BenchPy`) has no `winrt` package: `ModuleNotFoundError` at the first line that touches the radio. The stage names the interpreter that has bleak.

## Records

**2026-11-30 02:55, the DLL of installer 1.11.0 (the driver repository's tag `v1.11.0`, a build from scratch, sha256 `4053b47d`) against the release image of 6.0.0-beta.16: `BLE J2534 DLL PASS`** (329 s, 4 planned restarts, `test-reports/2026-11-30_0255_blej2534dll.md`). L1 open in 688 ms, the versions `WiCAN v6 | WiCAN J2534 1.11 | 04.04`. L2 20 of 20 requests answered with the VIN, write to answer min 223 / median 225 / p95 262 / max 263 ms. L3 5 of 5. L4 ended after 1.8 s. L5 3 of 3, the unit's channel at 13708 B received and `rx_overflow` 0. L6 to L9 each with its sentence. The unit's settings as found, this PC unpaired and its Bluetooth off again.

**2026-11-29 08:25, the red record: the DLL of pull request 4 as it was submitted (commit 82949ad, `WICAN_J2534_DLL` at its build): `BLE J2534 DLL FAIL (4)`.** The unit offered the channel, this PC saw it advertise and paired with the passkey; then `BAD: L1 PassThruOpen over Bluetooth [WiCAN is not paired or not in range. Pair it with the WiCAN J2534 Configurator.]`, and the legs behind it left out. The cause, found by hand that night with a copy of the DLL that says what each step gave: its open asks the device for the service again (`GetGattServicesForUuidAsync(FFF0, Uncached)`), and for a paired WiCAN Windows refuses that with 0x80070016, every time; the one text it had for every failure hid it. By hand as well, with the discovery set to `Cached` in that copy: a program that left without `PassThruClose` was still in the task list two minutes later with one thread waiting, kept the unit's link (and so the unit's WiFi suspended), and `Stop-Process` and `taskkill` refused it. The restore clean, 2 planned restarts. Report `2026-11-29_0825_blej2534dll.md`.

**2026-11-29 08:19, the driver with our commit on top (the driver repo's build of that morning, the DLL calls itself 1.11): `BLE J2534 DLL PASS`** (317.5 s, 4 planned restarts, firmware 6.0.0-beta.15, Windows 11 with an Intel adapter). L1 open in 378 ms, the versions `WiCAN v6 | WiCAN J2534 1.11 | 04.04`. L2 20 of 20 requests answered with the VIN, write to answer min 222 / median 225 / p95 228 / max 262 ms (one confirmed packet per 37.5 ms connection interval). L3 5 of 5. L4 ended after 1.8 s. L5 3 of 3, the unit's channel at 13708 B received and `rx_overflow` 0. L6 the log line and `ERR_DEVICE_NOT_CONNECTED`. L7, L8 and L9 each with its own text. No E line of the three components, 0 unexpected restarts, the settings as found, this PC unpaired and its Bluetooth off again. Report `2026-11-29_0819_blej2534dll.md`.

By hand the same night, not legs of the stage: 20 opens by separate programs 3 s apart, 20 of 20 while Windows let the link go within 3 s, and 3 of 20 once it kept the link for about 20 s after a close (the same DLL, and an older build side by side showed the same, so it is a state of this PC; the stage's 25 s between its programs comes from there). A second program while the first holds the unit: "Another program on this PC holds the WiCAN's Bluetooth connection" in 40 ms. A name instead of an address (`WICAN_J2534_BLE=WiC_14c19f457fd9`): opened in 7.8 s; a name nobody has: "No WiCAN with that Bluetooth name answered within 8 seconds". The J2534 server switched off after the pairing: the subscribe answered with ATT error 1 and the open said "does not offer J2534 over Bluetooth". The short connection interval of Windows 11 (`RequestPreferredConnectionParameters`, ThroughputOptimized): 90 ms per request instead of 225 ms, 30 requests twice each way; not in the driver, because the 20 s state was first seen in the run after it went in and could not be cleared to try it alone. The driver's WiFi and USB paths against fake devices with the same DLL: `j2534_voltage_bench.py --driver-only` and `j2534_session_dll_check.py --fake`, both green.
