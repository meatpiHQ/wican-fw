# WiCAN J2534 PassThru driver (Windows)

`wican_j2534_setup_1.11.0.exe` installs the WiCAN SAE J2534-1 (04.04) PassThru
driver: a 32-bit `wican_j2534.dll` that lets Windows diagnostic and reflash
tools drive a vehicle's bus through a WiCAN PRO, over USB, WiFi or (since
1.11, for diagnostics) Bluetooth LE.

| | |
|---|---|
| Version | 1.11.0 (the DLL reports itself as `WiCAN J2534 1.11`; 2026-11-30: Bluetooth LE is a third connection beside WiFi and the USB cable, and the installer brings the WiCAN J2534 Configurator that sets it up, see below; 1.10, 2026-11-18: the return codes carry SAE J2534-1's numbers and `PassThruReadMsgs` reports lost messages with `ERR_BUFFER_OVERFLOW`, see below; 1.9, 2026-11-17: a tool's `ISO15765_BS` and `ISO15765_STMIN` reach the WiCAN and read back from it, see below; 1.8, the same day: VW TP 2.0 as its own protocol, `TP2_0_PS`, and `PassThruReadMsgs` no longer waits out its timeout once it holds a message, see below; 1.7, 2026-11-14: `READ_VBATT` returns the battery voltage the WiCAN measures instead of a fixed 12.0 V, the driver is under the GNU GPL version 3 and the installer opens with a disclaimer to accept, see below; 1.6, 2026-11-06: `PassThruWriteMsgs` sends every message of a call in one request and, with `Timeout` 0, returns as soon as it is on the link instead of waiting for the WiCAN's answer, see below; 1.5, 2026-10-27: `PassThruGetLastError` explains every device refusal in words; 1.4, the same day: `PassThruReadMsgs` waits on an event instead of a `Sleep(1)` poll, and the driver log is on by default at `C:\Users\Public\Documents\WiCAN\wican_j2534.log` with every message in full both ways; 1.3: accepts the J1850 VPW protocol; 1.2: event-driven ACK wait, GET_CONFIG answers, requests serialized across threads) |
| SHA-256 | `75ee001cf8017dd8b031e5b5062d60fdc7f3d808845539f5166f2c012f54f5f8` |
| Requires | WiCAN PRO on firmware v6 (a build of 2026-10-20 or later for ISO15765 and J1850 VPW, 6.0.0-beta.10 or later for the measured battery voltage, a firmware after 6.0.0-beta.11 for TP 2.0, for the ISO 15765 flow control values and for the report of messages lost inside the WiCAN: see below), Windows 10 or 11 with the Visual C++ x86 redistributable. The WiCAN J2534 Configurator (only needed for Bluetooth) runs on 64-bit Windows with the .NET Desktop Runtime 10 or later |
| Licence | GNU General Public License, version 3. Used at your own risk: the installer shows the disclaimer and installs only when you accept it. |
| Protocols | CAN, ISO15765 (ISO-TP) and VW TP 2.0 (`TP2_0_PS`, SAE J2534-2) on the CAN controller, and J1850 VPW (GM Class 2) on the device's OBD chip. J1850 PWM, ISO9141 and ISO14230 return `ERR_NOT_SUPPORTED`. |

ISO15765 messages are passed to and from the device exactly as SAE J2534-1
lays them out: the 4-byte CAN id first, then the UDS payload, the pad flag
in each message's TxFlags. Firmware before 2026-10-20 expected the bare
payload, so every standard tool (udsoncan, the OEM suites) timed out on
its first request; update the firmware (the message layout is the
device's business, every driver version passes messages through
verbatim). Driver 1.2 adds the faster ACK wait and the debug log on top.

J1850 VPW (protocol id 1, GM Class 2) runs on the WiCAN's OBD chip, not the
CAN controller. A J1850 message is its 3-byte header (priority, target,
source) followed by the payload, placed whole in `PASSTHRU_MSG.Data` with
no CAN-id prefix; the DLL passes it through verbatim like every message.
WiCAN segments large transfers itself, so SPS/DPS-style programming works
as is. Limits: request/response only (no unsolicited
bus capture), and GM 4x programming speed (service `$A1`) is not
implemented, so programming runs at 10.4 kbit/s. Driver 1.3 only adds the
protocol id to the accept list.

Driver 1.4 (2026-10-27) changes two things a flashing tool feels. The read
side no longer polls: `PassThruReadMsgs` wakes on the message itself, where
the 1.2 and 1.3 poll slept one Windows timer period per wait (15.6 ms on a
PC where no application raised the timer resolution), which a tool that
acknowledges every block of a transfer paid at every block end. And the
driver log is on by default: `C:\Users\Public\Documents\WiCAN\wican_j2534.log`
(the Start Menu entry "WiCAN J2534 driver log" opens the folder) holds one
line per call with every byte sent to the ECU and received from it, the
device's timestamp on reads and every status, 16 MB then one rotation to
`.1`; send it with a problem report. `WICAN_J2534_LOG` or the registry
`LogFile` move it, the value `off` disables it. Driver 1.5 (the same day)
makes `PassThruGetLastError` say why the WiCAN refused a call ("the WiCAN
refused: ERR_INVALID_BAUDRATE (0x18): the CAN bus runs at another bit
rate ..."; 0x19 since 1.10, see below); until then a device status left
"no error" behind and a tool's dialog said nothing useful.

Driver 1.6 (2026-11-06) changes the write path, after a field comparison
with a Tactrix Openport 2.0 on a VW TP 2.0 flasher (a 2 MB read in 40 min
against 20). A `PassThruWriteMsgs` call with `Timeout` 0 queues its
messages and returns, as SAE J2534-1 says ("queue and return") and as the
Openport driver does; the queued messages are held for about a millisecond
so the writes that follow join them, and they go to the WiCAN in one
request (a read, or any other call, sends what is held first). Until 1.5
every message was its own request and the call waited for the WiCAN's
answer, so a tool that sends or acknowledges a transfer frame by frame paid
the link's round trip on every frame it wrote: on the bench a 2 MB TP 2.0
write over the WiCAN's own hotspot projects to 3.1 min now against 18.8. A
refusal arrives on the driver's reader thread and is reported by the next
write call, which then sends nothing. A non-zero `Timeout` still waits for
the WiCAN's answer; the registry value `WriteWait` (DWORD 1) or the
environment variable `WICAN_J2534_WRITE_WAIT=1` makes every write wait as
1.5 did. Pairs with the firmware of 2026-11-06 (the J2534 receive pump
wakes on the bus frame and coalesces bursts); either side works with the
other.

Driver 1.7 (2026-11-14) changes two things. `PassThruIoctl(READ_VBATT)`
asks the WiCAN for the battery voltage it measures and returns it in
millivolts; until 1.6 the driver answered a nominal 12,000 mV by itself
and never asked. It needs firmware 6.0.0-beta.10 or later: against older
firmware the call returns `ERR_NOT_SUPPORTED` ("WiCAN returned no result;
update the device firmware") instead of an invented value, and a reading
the WiCAN cannot give is `ERR_FAILED`. The id is the device id of
`PassThruOpen`; a channel id is answered as well, for the tools that pass
one. And the driver is now under the GNU General Public License,
version 3: the installer opens with a disclaimer ("use at your own risk":
the driver forwards whatever the tool sends, ECU reprogramming included,
with no warranty and no liability) and goes on only when you accept it,
then installs `DISCLAIMER.txt` and `LICENSE.txt` next to the DLL. A
silent install (`/SILENT`, `/VERYSILENT`) shows no wizard pages, the
disclaimer page included. Everything else behaves as in 1.6.

Driver 1.8 (2026-11-17) adds VW TP 2.0 as a protocol of its own
(`TP2_0_PS`, protocol id 0x800E, SAE J2534-2 section 19), contributed by
Elias Kotlyar. An application opens a TP 2.0 channel and the WiCAN does
the transport as SAE J2819 describes it: the connection
(`REQUEST_CONNECTION`, `TEARDOWN_CONNECTION`), the telegrams and their
block acknowledgements, what the ECU asks for again, and a connection test
once a second. The application writes and reads whole messages of up to
4092 bytes, and a message passes untouched: the two length bytes a VW ECU
expects in front of a message are the application's, on a write and on a
read. `SET_CONFIG` and `GET_CONFIG` reach the device on such a channel,
`GET_DEVICE_INFO` answers with an SPARAM_LIST, and a write to an id
without a connection returns `ERR_NO_CONNECTION_ESTABLISHED` (0x00010001).
It needs a firmware after 6.0.0-beta.11; on older firmware the connect is
refused. It is tested against a model of an ECU that follows SAE J2819
and against a published exchange of a real engine ECU, not yet on a car.
A tool that does TP 2.0 itself on a raw CAN channel is not affected by
that, but it does get the second change: on CAN, ISO15765 and J1850 VPW,
`PassThruReadMsgs` now returns the messages it has once nothing more
arrived for 4 ms, where it used to wait for the full count until its
timeout. A flasher that asks for a whole TP 2.0 block in one read waited
out that timeout at every block end (35 s of a 66 s read on the
contributor's bench). A read that got nothing still waits its timeout.
The installer also writes a `TP2_0` registry value beside `CAN` and
`ISO15765`. Everything else behaves as in 1.7.

Driver 1.9 (2026-11-17) hands the flow control of an ISO15765 channel to
the tool, contributed by Elias Kotlyar. When an ECU answers in more than
one frame, the interface tells it how many frames to send in a block and
what gap to leave between them; a J2534 tool sets the two with
`SET_CONFIG` (`ISO15765_BS`, `ISO15765_STMIN`). Until 1.8 the driver
acknowledged that, kept the values to itself and answered `GET_CONFIG`
with 8 and 1, and the WiCAN sent BS 8 / STmin 1 ms whatever was set. The
driver now sends the two to the WiCAN and reads them back from it, so
`GET_CONFIG` reports what the bus sees. With BS 0 / STMIN 0 an ECU sends
its whole answer in one go: on the bench a 4095-byte answer was with the
tool 0.16 s after the request, against 0.72 s with 8 / 1. `ISO15765_BS`
takes 0 to 0xFF, `ISO15765_STMIN` 0 to 0x7F (milliseconds) and 0xF1 to
0xF9 (100 to 900 microseconds); another value returns
`ERR_INVALID_IOCTL_VALUE` and nothing of that list is taken. It needs a
firmware after 6.0.0-beta.11. On that firmware a channel opens with
BS 0 / STmin 0, as SAE J2534-1 says, so a tool that sets nothing gets
its long answers in one go too; a tool or an ECU that needs the old pace
gets it with `ISO15765_BS` 8 and `ISO15765_STMIN` 1. On older firmware
the two values are acknowledged without effect, as before: the WiCAN
sends BS 8 / STmin 1 ms and `GET_CONFIG` reads 8 and 1. A tool that
already sets them changes with this driver: udsoncan's J2534 connection
sets BS 0x20 / STMIN 0 and now gets its long answers 32 frames at a time
without a gap. Everything else behaves as in 1.8.

Driver 1.10 (2026-11-18) puts two things right against SAE J2534-1. The
first is the numbers of seven return codes, which were wrong in every
version up to 1.9 and in the WiCAN firmware alike:

| Return code | up to 1.9 | 1.10, SAE J2534-1 |
|---|---|---|
| `ERR_DEVICE_IN_USE` | 0x1A | 0x0E |
| `ERR_MSG_PROTOCOL_ID` | 0x14 | 0x15 |
| `ERR_INVALID_FILTER_ID` | 0x15 | 0x16 |
| `ERR_NO_FLOW_CONTROL` | 0x16 | 0x17 |
| `ERR_NOT_UNIQUE` | 0x17 | 0x18 |
| `ERR_INVALID_BAUDRATE` | 0x18 | 0x19 |
| `ERR_INVALID_DEVICE_ID` | 0x19 | 0x1A |

A tool that follows the standard showed the wrong reason for a refusal
(a wrong bit rate as "not unique", for one); the text of
`PassThruGetLastError` was right all along. With 1.10 a tool gets the
standard's numbers whatever firmware the WiCAN runs: on a firmware after
6.0.0-beta.11 the WiCAN answers them itself to a driver that asks (wire
version 2), and on an older firmware the driver turns the old numbers into
the standard's. The other way round nothing changes either: a driver up
to 1.9 on the new firmware gets the numbers it always got. So the driver
and the firmware can be updated in any order; the one thing to follow is
a program of your own that compares a return value with one of the old
numbers.

The second is lost messages. When the WiCAN receives messages faster than
the PC takes them (the tool does not read for a while, or the link is
slower than the vehicle bus), a queue runs over and the oldest messages
go. Up to 1.9 that was silent. With 1.10 `PassThruReadMsgs` returns
`ERR_BUFFER_OVERFLOW` (0x12) together with the first messages behind the
gap, as the standard says: the messages of that call are valid, and the
ones that are missing were in front of the first of them. A loss in the
driver's own queue (255 messages a channel) is reported with any
firmware; a loss inside the WiCAN (256 bus frames a channel) with a
firmware after 6.0.0-beta.11, which tells the driver how many went. The
driver log has a line for each. `PassThruOpen` on a WiCAN that another
tool holds over USB serial or Bluetooth returns `ERR_DEVICE_IN_USE` with
the reason as text, where it returned `ERR_FAILED`. Everything else
behaves as in 1.9.

Driver 1.11 (2026-11-30) adds Bluetooth LE as a third connection, beside
WiFi and the USB cable, contributed by Elias Kotlyar. With it comes the
**WiCAN J2534 Configurator** (also his), a small program the installer
puts into the Start menu and offers to open when you chose Bluetooth LE
on its connection page. Its three buttons, in order:

1. **Prepare WiCAN for Bluetooth.** It asks for the WiCAN's address on
   WiFi or USB (this step does not go over Bluetooth), says what it will
   change, and then switches the WiCAN's Bluetooth and J2534 server on;
   the WiCAN restarts. One of the changes is felt by phone apps too: the
   WiCAN no longer asks for the pairing by itself when something connects
   (Windows pairs reliably only that way). The dialog says so, and the
   setting can be put back on the WiCAN's web page.
2. **Pair device.** It pairs the WiCAN with this PC, with the WiCAN's own
   Bluetooth passkey (123456 unless you changed it). The driver itself
   does not pair.
3. **Save settings.** It stores the WiCAN's Bluetooth address for the
   driver.

The order matters: the WiCAN offers J2534 over Bluetooth only while its
J2534 server is on, and Windows remembers what a device offered when it
was paired. A PC that paired earlier is told "The WiCAN does not offer
J2534 over Bluetooth" until the pairing is removed and made again (Pair
device does that).

Bluetooth is the slow connection. Measured on a WiCAN PRO from Windows 11
with an Intel adapter: `PassThruOpen` takes 1 to 2 seconds, a UDS request
(`22 F1 90`, a 20-byte answer) is answered 225 ms after
`PassThruWriteMsgs`, where WiFi and USB answer in a few milliseconds,
and requests of 4000 bytes pass at about 2 kB/s. That reads and clears
fault codes and reads data, with a tool whose timeouts allow it (a tool
with a 50 ms UDS P2 needs the registry value `WriteWait` = 1 or a higher
P2). **To reprogram an ECU use the USB cable or WiFi**: Bluetooth is
slow, and a step out of range ends the session. A second program cannot
open the WiCAN while another one has it, and for up to about 20 seconds
after that one closed (Windows keeps the link that long).

When an open over Bluetooth fails, `PassThruOpen` returns
`ERR_DEVICE_NOT_CONNECTED` and `PassThruGetLastError` names the cause
and what to do: Bluetooth switched off on the PC, the WiCAN not paired,
paired but not answering, its J2534 server off or the pairing older than
it, the pairing gone on the WiCAN's side, another program holding the
link. Every step of an open is in the driver log as a `ble:` line.

Two things reach every user of the driver, whatever the connection. With
Bluetooth in it the DLL needs `MSVCP140.dll` beside the `VCRUNTIME140.dll`
it needed before (the Visual C++ x86 redistributable has both), and it
loads on Windows 8 and later only (the manual has always asked for
Windows 10 or 11). And the installer is 6.2 MB instead of 2.4, because it
carries the configurator; the configurator is installed on 64-bit Windows
only, and Windows offers the .NET Desktop Runtime download when it is
missing. Also in 1.11: the `ERR_INVALID_MSG` text of
`PassThruGetLastError` no longer says extended addressing is not
supported, `ERR_EXCEEDED_LIMIT` names the limits of both firmware
generations, and the installer and the manual name the two settings of
the WiCAN's USB page as the page does. The WiCAN needs no new firmware
for Bluetooth: it is measured with 6.0.0-beta.15 and 6.0.0-beta.16.
Everything else behaves as in 1.10.

The installer is not code-signed, so Windows SmartScreen may ask you to
confirm before it runs. The same file is attached to each firmware release.

## Install on the PC

1. Run the setup, accept the UAC prompt, then read the disclaimer and
   accept it (the setup goes no further without that).
2. Pick how the PC reaches the WiCAN: USB cable in network mode
   (recommended, the WiCAN is `192.168.82.1`), USB cable in COM-port mode,
   the WiCAN's own WiFi hotspot (`192.168.80.1`), a custom IP for a WiCAN
   on your network, or Bluetooth LE (then go on in the WiCAN J2534
   Configurator, see "Driver 1.11" above).
3. The DLL is copied to `C:\Program Files (x86)\WiCAN\` and the device is
   registered in both the 32-bit and the 64-bit registry view, so any J2534
   tool lists a device named "WiCAN".

Re-run the installer to change the IP later. Uninstall from Windows
"Apps > Installed apps"; that removes the DLL and the registry keys. The full
user manual (PDF) is installed next to the DLL, with the disclaimer and the
licence.

## On the WiCAN

Open the J2534 page of the web UI (or `PUT /api/settings/j2534_server`) and
enable the server. It listens on TCP port 6809 and is off by default.
Enabling it is the consent: the WiCAN then forwards whatever the tool
sends, reads and reprogramming alike, like a cable (the J2534 page counts
the reprogramming services it saw). One exposure gate defaults to off:

- "Expose on LAN" (`allow_lan`): until enabled, connections are accepted only
  on the WiCAN's own hotspot and the USB network link, because the transport
  is unauthenticated.

Firmware before 2026-10-27 also had an "Allow ECU flashing" gate that
refused UDS 0x34 to 0x37 and, on raw CAN, ordinary frames of tools with
their own framing (`NotSupported (0x01)`, "no error"); on such firmware turn
that switch on for flashing work, or update.

Status: `GET /api/j2534` (its `transport` field says which link the
attached tool came in on). Details in `components/HTTP_API.md`.

J1850 VPW also needs the WiCAN's OBD chip ready; CONNECT returns
`ERR_FAILED` if it is not.

## The wire protocol and the other transports

The DLL, the bench scripts and phone apps all speak the same versioned
wire protocol, specified in one place, in the components repository:
[J2534_WIRE_PROTOCOL.md](https://github.com/meatpiHQ/meatpi-components/blob/main/components/j2534_server/J2534_WIRE_PROTOCOL.md)
(framing, every message, status codes, byte-exact examples, transport
bindings). Besides TCP the WiCAN serves it over the USB COM port (CDC-ACM)
and, since 2026-09-21, over **BLE** for mobile apps (stream channel
FFF5/FFF6, see
[BLE_API.md](https://github.com/meatpiHQ/meatpi-components/blob/main/components/ble_manager/BLE_API.md));
since driver 1.11 this DLL uses that channel too. One tool at a time
across all of them.

## Source and licence

The driver is free software under the GNU General Public License, version 3.
Its source and the installer script are in the
[wican-j2534-driver](https://github.com/meatpiHQ/wican-j2534-driver)
repository; the installer in this folder is built from it, unchanged.

For maintainers: build a new installer there with
`installer\build_installer.ps1 -Version x.y.z`, then replace the exe in this
folder and update the version and SHA-256 above. The repo's `.gitignore`
excludes `*.exe` everywhere except under `drivers/`.
