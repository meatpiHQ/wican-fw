# WiCAN test runner - one entry point for every test kind (see TESTING.md).
#
#   .\test.ps1 list                        # show every runnable suite/check
#   .\test.ps1 host                        # all host unit suites on rpi001
#   .\test.ps1 host wifi_manager           # one component's host suite
#   .\test.ps1 target settings_manager     # build+flash+verify a self-contained test app
#   .\test.ps1 hil                         # WiFi HIL pytest (bench Pi + DUT)
#   .\test.ps1 hil -Flash                  # rebuild+flash the HIL app first
#   .\test.ps1 live                        # live checks vs the composed main (cli_ws, ws_live)
#   .\test.ps1 perf                        # performance battery (mqtt/ws/ble) vs the composed main
#   .\test.ps1 all                         # host + every target app + hil
#
# Every run (except `list`) writes a dated summary report to test-reports\
# (results table + performance numbers + DUT conditions); raw per-stage logs
# land in test-reports\logs\<run>\ (gitignored).
#
param(
    [Parameter(Mandatory = $true, Position = 0)][ValidateSet('check', 'host', 'target', 'hil', 'live', 'perf', 'usbeth', 'espnetlink', 'blesec', 'blehttp', 'blej2534', 'blej2534dll', 'blecanraw', 'bleoverload', 'blephy', 'blethru', 'bleram', 'sleep', 'sleepmatrix', 'conserve', 'autobaud', 'profilee2e', 'slcan', 'canmax', 'mqttbatch', 'mqttstatus', 'sleepapi', 'flashlock', 'canbusoff', 'logtail', 'usbobd', 'httpauth', 'firstpw', 'factory', 'fullreset', 'fwsign', 'seclog', 'routes', 'reach', 'https', 'nesting', 'uploadconfirm', 'j2534auto', 'j2534canoff', 'j2534std', 'j2534vbat', 'j2534vpw', 'j2534tp20', 'j2534fc', 'j2534session', 'j2534ext', 'multibus', 'cansend', 'groupdefault', 'contactonce', 'twoecus', 'longreply', 'appchip', 'udsconsole', 'kline', 'precan', 'wwh', 'eutruck', 'j1939', 'crashnote', 'vpnpause', 'vpnroutes', 'wgcycle', 'tspublic', 'tlschain', 'tlsbyip', 'pushfail', 'keepopen', 'tlsout', 'rulepost', 'pushreply', 'habackfill', 'hadrive', 'hapassword', 'hatls', 'hasleep', 'garage', 'espnleasy', 'espnlapn', 'usbgps', 'cargps', 'dtcdb', 'grouprules', 'usbdetach', 'abrp', 'backup', 'fwupdate', 'espnlota', 'logclock', 'lognames', 'logexport', 'logburst', 'logsleep', 'logrestart', 'sleepclock', 'sleepalert', 'sleeprules', 'logdbfile', 'sdformat', 'obdfw', 'chipprompt', 'chipguard', 'carname', 'canfilters', 'tablechange', 'destnets', 'destrules', 'imushake', 'imulive', 'bleimu', 'canselftest', 'attpstore', 'obdbringup', 'sleepword', 'sleeptrig', 'chipwake', 'connections', 'stackaudit', 'dwc2', 'logsinks', 'release', 'all', 'list')]
    [string]$What,
    [Parameter(Position = 1)][string]$Component,
    [ValidateSet('6.0.2', '6.1', '6.1.1')][string]$Idf = '6.1',  # the ESP-IDF the build stages use (6.1 since 6.0.0-beta.5, 2026-10-27; 6.0.2 stays installed, 6.1.1 is installed beside them since 2026-12-05; build.ps1 -Idf has the same table)
    [string]$Port = 'COM10',  # UART0 external USB-serial = console/flash
                              # ('auto' = whatever the preflight detects);
                              # works in EVERY USB-connector mode. COM numbers
                              # drift on every re-plug, so the preflight falls
                              # back BY PnP NAME: the CH344 quad-UART channel B
                              # (the rig's WiCAN UART0: 2 Mbaud console, 460800
                              # flash), then CH342 A (the DUT's own connector
                              # cabled to the PC, device role; gone when it
                              # hosts the USB-Ethernet adapter / a dongle).
    [string]$BenchHost = 'rpi001',
    [string]$DutIp = '',      # '' = resolve the DUT on the Pi: its hotspot DHCP
                              # lease (hostname wican_<DeviceId>), then mDNS;
                              # pass an address to pin it
    [string]$DeviceId = '68ee8f5a653d',   # the bench unit (2026-09-19)
    [string]$FwRepo,          # wican-fw checkout; default: WICAN_FW_PATH env,
                              # then known sibling locations (see below)
    [switch]$Flash,
    [switch]$NoReport,
    [switch]$SkipBenchCheck,  # bypass the physical-bench preflight
    [switch]$BreakBenchLock,  # take the bench over from the run that holds its
                              # lock (one run on the bench at a time, see "the
                              # bench lock" below; a lock whose run is gone is
                              # taken over without this)
    [switch]$SkipTidy,        # chipwake stage: the plain wake only, the leg that
                              # fills the OBD chip's store first is dropped
    [switch]$UartSilence,     # sleeptrig stage: add the 25 min UART-silence leg
                              # (longer than the chip's stored 1200 s timeout)
    [switch]$ProvisionLeg,    # sleeptrig stage: add the provisioning leg (a
                              # hidden setting change provisions nothing, a
                              # control switched on provisions the controls
                              # off; 3 planned restarts, ~5 EEPROM writes)
    [switch]$OnlyProvision,   # sleeptrig stage: that leg alone, the voltage
                              # legs skipped (no PPSW writes, no PSU moves)
    [switch]$Detect,          # kline stage: add "Detect my vehicle" on the
                              # K-line car (the car's protocol is saved in
                              # the OBD chip: one write, and one more when
                              # the bench's own car is detected again);
                              # precan stage: a car never seen stored at
                              # start-up, the detection on an ISO 14230-4
                              # car, and the way back (three writes)
    [switch]$Untrusted,       # pushreply stage: add the leg with the station's
                              # network marked untrusted (the DUT's USB-C
                              # cabled to this PC: the leg talks to the DUT
                              # over its USB network link while the gate
                              # closes the station; three more restarts)
    [switch]$NoConsole,       # PC bench stages: do not open the DUT's console
                              # port beside the run (Start-ConsoleTail)
    [ValidateRange(1, 120)][int]$SoakMinutes = 3, # tspublic: final continuous soak
    [string]$PcanChannel = $(if ($env:WICAN_PCAN_DUT) { $env:WICAN_PCAN_DUT } else { 'PCAN_USBBUS1' }), # j2534std: the PCAN channel on the DUT's bus (the variable is the one the CAN benches read: the adapter's plugs may be swapped)
    [switch]$Factory,         # backup stage: run b9 too, a REAL factory reset of
                              # the DUT (the full wipe since 2026-10-26) and the
                              # undo from its SD copy; the reset DUT is reached
                              # on its own AP through the Pi (a second forward
                              # and the bench's --join-ap)
    [switch]$SdFormat,        # sdformat stage: really format the card WiCAN
                              # cannot read (it erases the card)
    [switch]$NoHandover,      # blephy stage: keep the station up across the BLE
                              # link (the bench's --no-handover) on a DUT in
                              # station-only mode, where the bench cannot fall
                              # back to the DUT's own AP after a flaky
                              # re-association (2026-10-31)
    [switch]$SkipPrecan,      # cansend stage: drop the leg on a car before CAN
    [switch]$SkipCap,         # appchip stage: drop the two minute cap leg
    [switch]$SkipChip,        # udsconsole stage: drop the OBD chip leg (no restart)
                              # (the simulator a J1850 VPW car, then an ISO
                              # 9141-2 car; three planned restarts fewer)
    [switch]$SkipSleep,       # obdfw stage: drop the sleep-waits leg (no
                              # sleep/wake cycle of the DUT)
    [string]$DriveArgs = ''   # hadrive stage: arguments for the drive bench in
                              # one string, e.g. '--drive-min 90 --trips 2
                              # --park-min 8' (testing/hadrive.md lists them);
                              # habackfill, hapassword and hatls stages: the
                              # bench's own arguments, e.g. '--integration
                              # C:\path\to\wican';
                              # https stage: '--only T,X' runs those legs alone
)

# 'Continue', not 'Stop': PS 5.1 turns redirected native stderr into
# terminating errors under Stop, which swallows tool output; failures are
# detected via $LASTEXITCODE checks instead.
$ErrorActionPreference = 'Continue'
# ---- repo roots (Phase 3 split, 2026-07-26) --------------------------------
# $repo   = THIS repo (the wican-fw checkout): testbench, reports.
# $fwRepo = the wican-fw firmware checkout (build/flash subject + report
#           header). The wican-fw shim passes -FwRepo explicitly; direct
#           runs resolve via WICAN_FW_PATH, then known sibling locations.
$repo = $PSScriptRoot
$script:fwRepo = $null
# in-tree first: the bench now ships inside the firmware repo itself
foreach ($cand in @($FwRepo, $env:WICAN_FW_PATH, $repo,
                    "$repo\..\wican-fw")) {
    if ($cand -and (Test-Path "$cand\main\main.c") -and (Test-Path "$cand\CMakeLists.txt")) {
        $script:fwRepo = (Resolve-Path $cand).Path; break
    }
}
if (-not $script:fwRepo) {
    throw 'wican-fw checkout not found - pass -FwRepo <path> or set WICAN_FW_PATH'
}
$fwRepo = $script:fwRepo
$script:compRootShown = $false   # Get-ComponentRoots prints its pick once
# benches locate fw-side tools (wdl_dump.py, stack_audit.py) through this
$env:WICAN_FW_PATH = $fwRepo

# Component sources live in the meatpi-components repos (2026-07-22 split).
# One resolution for host-sync overlays, target apps and the HIL suite.
function Get-ComponentRoots {
    $roots = @()
    if ($env:MEATPI_COMPONENTS_PATH) {
        if (-not (Test-Path "$env:MEATPI_COMPONENTS_PATH\bridge_manager")) {
            throw "MEATPI_COMPONENTS_PATH is not a components tree: $env:MEATPI_COMPONENTS_PATH"
        }
        $roots += (Split-Path $env:MEATPI_COMPONENTS_PATH -Parent)
    } else {
        # the root CMakeLists' order (2026-10-29): the dev layout's live tree
        # (the one build.ps1 builds), a clone beside the checkout, the clone
        # inside it LAST, so a stale in-tree copy never shadows the live tree
        # (the 2026-10-29 02:21 host run synced the September clone to the Pi
        # and ran its old suite). Nothing found = stop, never guess.
        foreach ($cand in @("$fwRepo\..\..\components\meatpi-components",
                            "$fwRepo\..\meatpi-components",
                            "$fwRepo\components\meatpi")) {
            if (Test-Path "$cand\components\bridge_manager") { $roots += (Resolve-Path $cand).Path; break }
        }
        if (-not $roots) {
            throw "no components tree found (looked for components\meatpi-components two levels up, meatpi-components beside the checkout, components\meatpi inside it): set MEATPI_COMPONENTS_PATH"
        }
    }
    if (-not $script:compRootShown) {
        Write-Host "components: $($roots[0])\components" -ForegroundColor DarkGray
        $script:compRootShown = $true
    }
    # optional component-overlay roots (later roots override), the same
    # neutral hook the firmware build exposes
    if ($env:MEATPI_COMPONENT_OVERLAYS) {
        foreach ($cand in @($env:MEATPI_COMPONENT_OVERLAYS)) {
            if (Test-Path "$cand") { $roots += (Resolve-Path "$cand\..").Path }
        }
    }
    return $roots
}

# Absolute dir of components/<relPath> across the component roots
# (later roots override, same precedence as the build's overlays).
function Get-CompDir { param([string]$RelPath)
    $hit = $null
    foreach ($root in Get-ComponentRoots) {
        if (Test-Path "$root\components\$RelPath") { $hit = "$root\components\$RelPath" }
    }
    if (-not $hit) { throw "components\$RelPath not found in any component root" }
    return $hit
}

$targets = @('settings_manager', 'filesystem', 'http_server_manager', 'wifi_manager',
              'log_manager', 'dev_status_manager', 'restart_tracker', 'obd_chip',
              'api_http', 'socket_manager', 'bridge_manager', 'ble_manager',
              'imu_manager')

# ---------------------------------------------------------------- reporting
$script:stages = @()
$script:metrics = @()
$script:conditions = @()
$script:anyFail = $false
$script:runName = (Get-Date -Format 'yyyy-MM-dd_HHmm') + "_$What" + $(if ($Component) { "_$Component" } else { '' })
$script:logDir = Join-Path $repo "test-reports\logs\$($script:runName)"

# The bench's python: the IDF v6.0.2 venv (esptool v5 spelling, the bench
# modules). 2026-10-19: its base interpreter vanished from
# C:\Espressif\tools\python (the venv launcher prints "No Python at ..." and
# exits without running anything), so the first interpreter that runs is
# used: the v5.5.3 venv (3.10; requests, pyserial and websocket present;
# esptool 4.x, so the flash stages want the v6 venv back), then python on
# PATH. The bench scripts themselves need the standard library only.
function Resolve-BenchPython {
    $cands = @('C:\Espressif\tools\python\v6.0.2\venv\Scripts\python.exe',
               'C:\Espressif\tools\python_env\idf6.0_py3.10_env\Scripts\python.exe',  # the stand-in made 2026-10-19 (esptool 5)
               'C:\Espressif\tools\python\v5.5.3\venv\Scripts\python.exe',
               'python')
    foreach ($c in $cands) {
        try {
            $v = & $c -c 'import sys; print(sys.version.split()[0])' 2>$null
            if ($LASTEXITCODE -eq 0 -and $v) {
                if ($c -notlike '*v6.0.2*') { Write-Host "bench: python = $c ($v); the IDF v6.0.2 venv does not run (its base interpreter is missing)" -ForegroundColor Yellow }
                return $c
            }
        } catch {}
    }
    throw 'no python interpreter runs on this PC'
}
$script:BenchPy = Resolve-BenchPython

function Save-StageLog { param([string]$Name, $Text)
    if (-not (Test-Path $script:logDir)) { New-Item -ItemType Directory -Force $script:logDir | Out-Null }
    $safe = $Name -replace '[^\w.-]', '_'
    ($Text | Out-String) | Set-Content -Encoding utf8 (Join-Path $script:logDir "$safe.log")
}

# The DUT's console beside a PC bench stage. A reset nobody asked for says why
# on the console only (the panic handler does not write into the log ring),
# and a bench that runs over HTTP has nobody watching it: the EU truck bench's
# first run (2026-10-03) lost the device to such a reset, and the reason with
# it. DTR/RTS stay off, so the open does not reset the DUT. No console port,
# or a port somebody else holds: no capture, the stage runs all the same.
# -NoConsole leaves the port alone.
function Start-ConsoleTail { param([string]$Name)
    try {
        if ($NoConsole -or -not ($script:Port -match '^COM\d+$')) { return $null }
        if (-not (Test-Path $script:logDir)) { New-Item -ItemType Directory -Force $script:logDir | Out-Null }
        $safe = $Name -replace '[^\w.-]', '_'
        $log = Join-Path $script:logDir "console_$safe.log"
        $stop = "$log.stop"
        if (Test-Path $stop) { Remove-Item $stop -Force -Confirm:$false }
        $p = Start-Process -FilePath $script:BenchPy -PassThru -WindowStyle Hidden `
            -ArgumentList @('-u', "`"$repo\tools\testbench\lib\console_tail.py`"", $script:Port, "`"$log`"", '--stop-file', "`"$stop`"") `
            -RedirectStandardOutput "$log.keys"
        return [pscustomobject]@{ Proc = $p; Log = $log; Stop = $stop; Keys = "$log.keys" }
    } catch {
        Write-Host "console: no capture ($($_.Exception.Message))" -ForegroundColor Yellow
        return $null
    }
}

function Stop-ConsoleTail { param($Tail)
    if ($null -eq $Tail) { return }
    try {
        New-Item -ItemType File -Path $Tail.Stop -Force | Out-Null
        if (-not $Tail.Proc.WaitForExit(6000)) { Stop-Process -Id $Tail.Proc.Id -Force -Confirm:$false }
        Remove-Item $Tail.Stop -Force -Confirm:$false -ErrorAction SilentlyContinue
        $keys = @(Get-Content $Tail.Keys -ErrorAction SilentlyContinue)
        $crash = @($keys | Where-Object { $_ -match 'Guru Meditation|wdt timeout|Task watchdog|Backtrace:|abort\(\) was called|assert failed|stack overflow|CORRUPT HEAP' })
        if ($crash.Count -gt 0) {
            Write-Host "console: the DUT crashed during this stage (the whole console: $($Tail.Log)):" -ForegroundColor Red
            $crash | Select-Object -First 16 | ForEach-Object { Write-Host "  $_" }
        }
        # The crash park (2026-10-05): three runs in a row that crash within ten
        # minutes of their start, and the firmware sleeps instead of starting a
        # fourth time. A bench over HTTP only sees a DUT that stopped answering,
        # and the DUT prints its one line and is silent from then on: say it here.
        $parkAt = -1
        for ($i = 0; $i -lt $keys.Count; $i++) { if ($keys[$i] -match 'WICAN PARK') { $parkAt = $i } }
        if ($parkAt -ge 0) {
            $back = @($keys | Select-Object -Skip ($parkAt + 1) | Where-Object { $_ -match 'restart_tracker: boot' }).Count -gt 0
            if ($back) {
                Write-Host "console: the DUT PARKED ITSELF during this stage (three crashes in a row) and started again later:" -ForegroundColor Red
            } else {
                Write-Host "console: THE DUT PARKED ITSELF during this stage and is still parked: three runs in a row crashed before any had been up ten minutes, so the firmware sleeps instead of starting again (LED breathing red, about 47 mA, no network)." -ForegroundColor Red
            }
            Write-Host "  $($keys[$parkAt])"
            $keys | Where-Object { $_ -match 'previous run crashed' } | Select-Object -Last 3 | ForEach-Object { Write-Host "  $_" }
            if (-not $back) {
                Write-Host "  bring it back:  python tools\testbench\lib\bench_psu.py cycle   (or hold its button until the LED turns sky blue: one try, and the history keeps every note)" -ForegroundColor Red
            }
            Write-Host "  then the cause: GET /api/restart/report (the crash that parked it, kept in flash), python tools\crash_decode.py --url http://<device>; TESTING.md, 'When the DUT disappears in the middle of a test'" -ForegroundColor Red
        }
        Remove-Item $Tail.Keys -Force -Confirm:$false -ErrorAction SilentlyContinue
    } catch {
        Write-Host "console: capture not closed cleanly ($($_.Exception.Message))" -ForegroundColor Yellow
    }
}

function Add-Metric { param([string]$Label, [string]$Line)
    $script:metrics += [pscustomobject]@{ Label = $Label; Line = $Line }
}

# Runs one report row. The body streams its output to the console; it can set
# $script:note for the report's notes column. A throw = FAIL (run continues -
# the report records it).
# ECU sim v2's own reboot forensics (GET /api/restart/history on its firmware
# of 2026-11-09 on; the same shape as the DUT's): $null when it does not
# answer or its firmware predates the tracker.
function Get-SimRestartState { param([string]$Url)
    if (-not $Url) { return $null }
    try {
        $r = Invoke-RestMethod -Uri "$Url/api/restart/history" -TimeoutSec 4 -ErrorAction Stop
    } catch { return $null }
    if ($null -eq $r.boot_count) { return $null }
    $top = $null
    if ($r.records -and @($r.records).Count -gt 0) { $top = @($r.records)[0] }
    $crash = ''
    if ($top -and $top.crash -and $top.crash.summary) { $crash = [string]$top.crash.summary }
    $parked = $false
    if ($r.brake -and $r.brake.verdict -and $r.brake.verdict -ne 'normal') { $parked = $true }
    $dump = $false
    if ($r.coredump -and $r.coredump.present) { $dump = $true }
    $reason = ''
    if ($top) { $reason = [string]$top.reason }
    # the newest crash still on record: a boot of its history ring, else the
    # report it keeps in flash (the ring holds eight boots)
    $lastCrash = ''
    foreach ($rec in @($r.records)) {
        if ($rec.crash -and $rec.crash.summary) { $lastCrash = "boot $($rec.seq), $($rec.crash.summary)"; break }
    }
    if (-not $lastCrash -and $r.report -and $r.report.crash -and $r.report.crash.summary) {
        $lastCrash = "its stored report, $($r.report.crash.summary)"
    }
    # Unexpected = every reset nobody asked for since its power-on: its
    # counter plus what an acknowledge took off it (POST
    # /api/restart/acknowledge, its firmware of 2026-11-19 on). The sum never
    # goes down, so a difference of two readings cannot hide a crash behind
    # an acknowledge. Counter is what a person sees on it now.
    $ack = 0
    if ($null -ne $r.unexpected_acknowledged) { $ack = [int]$r.unexpected_acknowledged }
    return [pscustomobject]@{ BootCount = [int]$r.boot_count; Unexpected = [int]$r.unexpected_resets + $ack;
        Counter = [int]$r.unexpected_resets; Acknowledged = $ack;
        Reason = $reason; Parked = $parked; Coredump = $dump; Crash = $crash; LastCrash = $lastCrash }
}

# What the bench last saw of ECU sim v2's unexpected-reset counter, kept in
# test-reports\ecu_sim_seen.json. The counter lives until the simulator's
# next power-on, and the simulator's own restart tracker bench crashes it on
# purpose, so the number alone is no news: until 2026-11-10 the preflight
# warned "crashed since its power-on" at every stage for crashes that were
# days old and deliberate. Returns how many were ADDED since the last look
# and when that look was; the first look only takes the baseline.
function Update-SimSeen { param([string]$Url, $State)
    $file = Join-Path $repo 'test-reports\ecu_sim_seen.json'
    $seen = $null
    try { if (Test-Path $file) { $seen = Get-Content $file -Raw | ConvertFrom-Json } } catch { $seen = $null }
    $new = 0
    $since = ''
    if ($seen -and $seen.url -eq $Url) {
        $since = [string]$seen.seen
        # fewer boots than last time = it was power-cycled: the counter began at 0 again
        if ($State.BootCount -lt [int]$seen.boot_count) { $new = $State.Unexpected }
        else { $new = $State.Unexpected - [int]$seen.unexpected }
        if ($new -lt 0) { $new = 0 }
    }
    try {
        $dir = Split-Path $file
        if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }
        [pscustomobject]@{ url = $Url; boot_count = $State.BootCount; unexpected = $State.Unexpected
            seen = (Get-Date -Format 'yyyy-MM-dd HH:mm') } | ConvertTo-Json | Set-Content -Path $file -Encoding utf8
    } catch {}
    return [pscustomobject]@{ New = $new; Since = $since }
}

function Invoke-Stage { param([string]$Name, [scriptblock]$Body)
    Write-Host "== $Name ==" -ForegroundColor Cyan
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $script:note = ''
    $script:skipStage = $false   # a body sets this when its FIXTURE is absent
    $status = 'PASS'
    # the simulator before and after the body: a reset of ECU sim v2 that
    # nobody asked for, a park of its crash-loop brake or a crash dump left
    # in its flash is a BENCH fault and fails the stage as such, so the DUT
    # is never blamed for it (2026-11-09); its planned reboots are noted
    $simUrl = ''
    if ($script:bench -and $script:bench.SimTracker) { $simUrl = $script:bench.SimUrl }
    $simBefore = Get-SimRestartState $simUrl
    try { & $Body | Out-Host }
    catch { $status = 'FAIL'; $script:note = $_.Exception.Message; $script:anyFail = $true }
    $simAfter = Get-SimRestartState $simUrl
    if ($simBefore -and $simAfter) {
        $boots = $simAfter.BootCount - $simBefore.BootCount
        $unexp = $simAfter.Unexpected - $simBefore.Unexpected
        $newDump = $simAfter.Coredump -and -not $simBefore.Coredump
        $simNote = ''
        if ($boots -lt 0) { $simNote = "ECU SIM V2 POWER-CYCLED (boot_count $($simBefore.BootCount) -> $($simAfter.BootCount)): a bench fault, not the DUT's" }
        elseif ($unexp -gt 0) {
            $simNote = "ECU SIM V2 RESET x $unexp nobody asked for (reason $($simAfter.Reason)"
            if ($simAfter.Crash) { $simNote += "; $($simAfter.Crash)" }
            $simNote += "): a bench fault, not the DUT's"
        }
        elseif ($boots -gt 0) { $simNote = "ecu_sim rebooted $boots x (planned)" }
        if ($simAfter.Parked) { $simNote += "; ECU SIM V2 PARKED by its crash-loop brake (POST /api/restart on it)" }
        if ($newDump) { $simNote += "; ECU SIM V2 left a crash dump (GET /api/restart/coredump/raw, then DELETE)" }
        $simFault = ($boots -lt 0) -or ($unexp -gt 0) -or $simAfter.Parked -or $newDump
        $simNote = $simNote.TrimStart(';', ' ')
        if ($simNote) {
            if ($script:note) { $script:note += '; ' }
            $script:note += $simNote
            if ($simFault) {
                Write-Host "bench: $simNote" -ForegroundColor Yellow
                if ($status -eq 'PASS') { $status = 'FAIL' }
                $script:anyFail = $true
            }
        }
    }
    if ($script:skipStage -and $status -eq 'PASS') { $status = 'SKIP' }
    $sw.Stop()
    $secs = [math]::Round($sw.Elapsed.TotalSeconds, 1)
    $script:stages += [pscustomobject]@{ Stage = $Name; Result = $status; Seconds = $secs; Notes = "$($script:note)" }
    $color = 'Green'
    if ($status -eq 'FAIL') { $color = 'Red' } elseif ($status -eq 'SKIP') { $color = 'Yellow' }
    Write-Host "[$status] $Name (${secs}s)" -ForegroundColor $color
}

# ---------------------------------------------------------------- bench preflight
# Quick physical-bench check BEFORE any run (~10 s). The bench has moving
# parts that tests silently depend on:
#   - the DUT's USB connector is EITHER cabled to this PC (CH342 device role,
#     COM7/COM6, needed for usb_obd/port-B legs) OR hosting a device (the
#     USB-Ethernet adapter / a dongle, needed for the usbeth leg). Never both.
#   - console/flash always works via the UART0 external adapter (COM10).
#   - live/perf need the composed main ON the DUT + the Pi fixtures.
# The selected kind FAILS FAST on hard requirements; optional legs consult
# $script:bench and SKIP themselves instead of failing.
function Invoke-BenchCheck {
    $b = [pscustomobject]@{
        Ports    = @([System.IO.Ports.SerialPort]::GetPortNames())
        Serial   = $null     # usable console/flash port for target/hil
        Ch342    = @()       # CH342 COM names => connector is in DEVICE role
        Ch344B   = @()       # the quad UART's channel B = the rig's WiCAN UART0
        Ftdi     = @()       # FTDI 'USB Serial Port' (a legacy OWON, absent since 2026-11-09)
        EcuSim   = @()       # ECU sim v2's debug console port (its USB-C marked debug)
        SimUrl   = ''        # ECU sim v2's REST over the PC's USB network link
        Supply   = ''        # the DUT's supply as the simulator reads it at pin 16
        SimTracker = $false  # the simulator's firmware has the restart tracker (2026-11-09 on)
        SimBoots = 0         # its boot count since its power-on
        SimUnexpected = 0    # its resets nobody asked for, since its power-on (acknowledged ones included)
        SimAcknowledged = 0  # how many of those were acknowledged off its counter
        SimNew = 0           # how many of those are new since the bench last looked
        SimSeen = ''         # when the bench last looked (Update-SimSeen)
        SimLastCrash = ''    # the newest crash it still has on record
        SimParked = $false   # its crash-loop brake left its ECU engines off
        SimCoredump = $false # a crash dump sits in its flash
        PiOk     = $false
        DutOnline = $false
        DutVersion = ''
        UsbEth   = $false    # connector hosts a USB-Ethernet adapter (asix/...)
        Espnetlink = $false  # connector hosts the espnetlink LTE dongle (rndis + ACM)
        UsbDriver = ''
        UsbDevicePresent = $false
        Broker   = $false    # mosquitto :1883 on the Pi (perf mqtt legs)
        UsbNcm   = $false    # DUT mgmt link 192.168.82.1 (NCM device role)
        P4Serves = $false    # wican-bench-usb active on the Pi = the P4 is the bench AP
        TwinActive = @()     # Pi hotspot profiles ALSO on the air as WICAN_TEST_AP
    }
    $script:bench = $b

    # every serial fixture by WHAT it is: tools/testbench/detect_ports.py, the
    # one detector the manual benches share (COM numbers drift on each re-plug:
    # CH342 7/6 today, 2029/30 historically; the CH344 quad-UART went COM12-15
    # -> COM252-255 on 2026-09-19). Enumeration only: nothing is opened, because
    # opening the WiCAN console resets the DUT. The run refreshes
    # tools/testbench/bench_ports.json for the scripts that read it.
    $det = $null
    try {
        $raw = & python "$repo\tools\testbench\detect_ports.py" --json 2>$null
        if ($raw) { $det = ($raw | Out-String | ConvertFrom-Json) }
    } catch {}
    if ($det) {
        $r = $det.roles
        if ($r.wican_console) { $b.Ch344B = @($r.wican_console.port) }
        if ($r.ch342_console) { $b.Ch342 = @($r.ch342_console.port) }
        if ($r.ch342_obd)     { $b.Ch342 += @($r.ch342_obd.port) }
        if ($r.psu)           { $b.Ftdi = @($r.psu.port) }
        elseif ($det.candidates.psu) { $b.Ftdi = @($det.candidates.psu | ForEach-Object { $_.port }) }
        if ($r.ecu_sim_console) { $b.EcuSim = @($r.ecu_sim_console.port) }
    } else {
        # no python/pyserial: the same classification by PnP name, inline
        try {
            $pnp = @(Get-CimInstance Win32_PnPEntity -ErrorAction Stop |
                Where-Object { $_.Name -match '\(COM\d+\)' })
            $com = { param($e) ($e.Name -replace '.*\((COM\d+)\).*', '$1') }
            $b.Ch342  = @($pnp | Where-Object { $_.Name -match 'CH342' } | ForEach-Object { & $com $_ })
            $b.Ch344B = @($pnp | Where-Object { $_.Name -match 'SERIAL-B.*CH344|MeatPi USB-UART B' } | ForEach-Object { & $com $_ })
            $b.Ftdi   = @($pnp | Where-Object { $_.Name -match '^USB Serial Port' } | ForEach-Object { & $com $_ })
            $b.EcuSim = @($pnp | Where-Object { $_.PNPDeviceID -match 'VID_303A&PID_1001' -and $_.Name -match '\(COM' } | ForEach-Object { & $com $_ })
        } catch {}
    }
    # ECU sim v2 over its USB network link: the OBD-II car on the DUT's bus
    # and, since 2026-11-09, the DUT's supply (its OBD pin 16, read at the
    # pin). One python call reports both; the supply line keeps the OWON
    # helper's shape ("measured 13.87 V, 49 mA").
    try {
        $sup = & python "$repo\tools\testbench\lib\bench_psu.py" status 2>$null
        $supTxt = ($sup | Out-String)
        if ($supTxt -match 'at (http://[\w\.:]+)') { $b.SimUrl = $Matches[1] }
        if ($supTxt -match 'measured ([\d\.]+) V, (\d+) mA') { $b.Supply = "$($Matches[1]) V $($Matches[2]) mA" }
        if ($supTxt -match 'output OFF') { $b.Supply += ' OUTPUT OFF' }
    } catch {}
    # the simulator's own reboot forensics (its restart tracker, 2026-11-09
    # on): a crash of the simulator is a bench fault, and a dump left in its
    # flash is evidence to fetch before the next crash overwrites it. What
    # counts as news is what was ADDED since the bench last looked.
    if ($b.SimUrl) {
        $sr = Get-SimRestartState $b.SimUrl
        if ($sr) {
            $b.SimTracker = $true; $b.SimBoots = $sr.BootCount; $b.SimUnexpected = $sr.Unexpected
            $b.SimAcknowledged = $sr.Acknowledged
            $b.SimParked = $sr.Parked; $b.SimCoredump = $sr.Coredump; $b.SimLastCrash = $sr.LastCrash
            $seen = Update-SimSeen $b.SimUrl $sr
            $b.SimNew = $seen.New; $b.SimSeen = $seen.Since
        }
    }

    # console/flash port: the requested -Port, else the UART0 adapter, else the
    # CH344 channel B, else CH342 A
    foreach ($cand in (@($Port, 'COM10') + $b.Ch344B + $b.Ch342)) {
        if ($b.Ports -contains $cand) { $b.Serial = $cand; break }
    }
    if ($b.Serial -and $b.Serial -ne $Port -and $Port -ne 'auto') {
        Write-Host "bench: -Port $Port not present, using $($b.Serial)" -ForegroundColor Yellow
        $script:Port = $b.Serial
    }

    # one ssh round-trip: Pi alive, DUT status, USB state, broker port, the
    # Pi's active NetworkManager profiles (which radio serves WICAN_TEST_AP)
    $probe = & ssh -o BatchMode=yes -o ConnectTimeout=8 $BenchHost `
        "echo PI_OK; curl -s -m 5 http://$DutIp/api/status; echo; echo --USB--; curl -s -m 5 http://$DutIp/api/usb; echo; echo --ACM--; curl -s -m 5 http://$DutIp/api/usb/acm; echo; echo --BROKER--; (ss -tln 2>/dev/null || netstat -tln) | grep -c ':1883 '; echo --NMACTIVE--; nmcli -t -f NAME con show --active 2>/dev/null | tr '\n' ' '; echo" 2>$null
    $text = ($probe | Out-String)
    if ($text -match 'PI_OK') { $b.PiOk = $true }
    # Two radios with the SSID WICAN_TEST_AP make the DUT roam: the Pi's own
    # hotspot profiles (wican-bench on the USB stick, wican-bench-w0 on the
    # internal radio) must stay parked while the P4 (wican-bench-usb) serves.
    # The 2026-10-27 release run found the twin back after a Pi reboot and
    # its watchdog bouncing it under the DUT (two WiFi drops = MQTT errors).
    if ($text -match '--NMACTIVE--\s*([^\r\n]*)') {
        $active = @($Matches[1] -split '\s+' | Where-Object { $_ })
        if ($active -contains 'wican-bench-usb') { $b.P4Serves = $true }
        $b.TwinActive = @($active | Where-Object { $_ -in @('wican-bench', 'wican-bench-w0') })
    }
    if ($text -match '"uptime"') {
        $b.DutOnline = $true
        if ($text -match '"version":"([^"]+)"') { $b.DutVersion = $Matches[1] }
    }
    if ($text -match '"device_present":true') { $b.UsbDevicePresent = $true }
    if ($text -match '"driver":"([a-z0-9_]+)"') { $b.UsbDriver = $Matches[1] }
    # RNDIS + an ACM console => the espnetlink LTE dongle; other eth drivers => a USB-Ethernet adapter
    if ($b.UsbDriver -eq 'rndis' -and $text -match '--ACM--\s*\{[^}]*"connected":\s*true') { $b.Espnetlink = $true }
    elseif ($text -match '"eth_connected":true[^}]*"driver"' -and $b.UsbDriver -ne 'rndis') { $b.UsbEth = $true }
    if ($text -match '--BROKER--\s*[1-9]') { $b.Broker = $true }

    # USB-NCM mgmt link: several live legs drive the DUT through
    # 192.168.82.1. Probe it in 2 s here so an absent link becomes clean
    # stage SKIPs, not silent minutes of connect timeouts (looked like a
    # hang and got Ctrl-C'd, 2026-07-26).
    try {
        $tcp = New-Object Net.Sockets.TcpClient
        if ($tcp.ConnectAsync('192.168.82.1', 80).Wait(2000) -and $tcp.Connected) { $b.UsbNcm = $true }
        $tcp.Close()
    } catch {}

    # summary
    $wiring = 'connector state UNKNOWN'
    if ($b.Ch342.Count -gt 0) { $wiring = "connector -> PC (CH342 $($b.Ch342 -join '/'))" }
    elseif ($b.Espnetlink) { $wiring = 'connector -> espnetlink LTE dongle (RNDIS + ACM console)' }
    elseif ($b.UsbEth) { $wiring = 'connector -> USB-Ethernet adapter (host mode)' }
    elseif ($b.UsbDevicePresent) { $wiring = 'connector -> a USB device (host mode, not eth)' }
    $how = ''
    if ($b.Serial -and $b.Ch344B -contains $b.Serial) { $how = ' (CH344 B)' }
    elseif ($b.Serial -and $b.Ch342 -contains $b.Serial) { $how = ' (CH342 A)' }
    $serialTxt = if ($b.Serial) { "$($b.Serial)$how" } else { 'NONE' }
    $dutTxt = if ($b.DutOnline) { "$($b.DutVersion) @ $DutIp" } else { "OFFLINE @ $DutIp" }
    $ecuTxt = if ($b.EcuSim) { $b.EcuSim -join '/' } else { 'none' }
    $simTxt = if ($b.SimUrl) { $b.SimUrl } else { 'NO ANSWER' }
    if ($b.SimTracker) {
        $simTxt += "; boots $($b.SimBoots), unexpected $($b.SimUnexpected) since its power-on"
        if ($b.SimAcknowledged -gt 0) { $simTxt += " ($($b.SimAcknowledged) of them acknowledged)" }
        if ($b.SimNew -gt 0) { $simTxt += " ($($b.SimNew) NEW)" }
        if ($b.SimParked) { $simTxt += ', PARKED' }
        if ($b.SimCoredump) { $simTxt += ', CRASH DUMP STORED' }
    } elseif ($b.SimUrl) { $simTxt += '; no restart tracker (its firmware predates 2026-11-09)' }
    $supplyTxt = if ($b.Supply) { $b.Supply } elseif ($b.Ftdi) { "no answer from the simulator; FTDI $($b.Ftdi -join '/') (a legacy OWON?)" } else { 'NO ANSWER' }
    $apTxt = if ($b.P4Serves) { 'P4 (wican-bench-usb)' } elseif ($b.PiOk) { 'Pi radio' } else { 'unknown' }
    if ($b.TwinActive.Count -gt 0) { $apTxt += " + TWIN $($b.TwinActive -join '/')" }
    Write-Host "bench: serial=$serialTxt  pi=$($b.PiOk)  dut=$dutTxt  broker=$($b.Broker)  ncm=$($b.UsbNcm)  ap=$apTxt" -ForegroundColor Cyan
    Write-Host "bench: $wiring; ecu_sim=$simTxt (console $ecuTxt)  supply=$supplyTxt" -ForegroundColor Cyan
    if (-not $b.Supply -and $What -in @('sleep', 'sleepmatrix', 'mqttstatus', 'sleepapi', 'hasleep', 'crashnote', 'logclock', 'sleeptrig', 'release', 'usbdetach', 'habackfill', 'attpstore', 'logsleep', 'contactonce', 'sleepalert', 'sleeprules')) {
        Write-Host "bench: WARNING the DUT's supply (ECU sim v2 /api/power) did not answer: this stage moves or reads it" -ForegroundColor Yellow
    }
    # a warning for what needs a look: resets added since the last look, a
    # park, a dump waiting in its flash. Not for the counter as such.
    if ($b.SimNew -gt 0 -or $b.SimParked -or $b.SimCoredump) {
        $why = @()
        if ($b.SimNew -gt 0) { $why += "$($b.SimNew) reset(s) nobody asked for since the bench last looked ($($b.SimSeen))" }
        if ($b.SimParked) { $why += 'its crash-loop brake has PARKED it (POST /api/restart on it)' }
        if ($b.SimCoredump) { $why += 'a crash dump is in its flash (GET /api/restart/coredump/raw, then DELETE /api/restart/coredump)' }
        $warn = "bench: WARNING ECU sim v2: $($why -join '; ')"
        if ($b.SimLastCrash) { $warn += ". The newest crash on record: $($b.SimLastCrash)" }
        Write-Host $warn -ForegroundColor Yellow
    }
    $script:conditions += "preflight: $wiring; serial=$serialTxt; dut=$(if ($b.DutOnline) { $b.DutVersion } else { 'offline' }) @ $DutIp; broker=$($b.Broker); ncm=$($b.UsbNcm); ap=$apTxt; ecu_sim=$simTxt (console $ecuTxt); supply=$supplyTxt"

    # hard requirements per kind
    if (-not $b.PiOk) { throw "bench: $BenchHost unreachable - every kind needs the Pi" }
    if ($b.P4Serves -and $b.TwinActive.Count -gt 0) {
        $h = $b.TwinActive[0]
        throw "bench: a second WICAN_TEST_AP is on the air from the Pi ($($b.TwinActive -join ', ')) beside the P4: the DUT roams between them and drops its connections. Park it: ssh $BenchHost `"sudo -n nmcli con modify $h connection.autoconnect no; sudo -n nmcli con down $h`" (bench_ap_net.sh up does both), then rerun."
    }
    if ($What -in @('target', 'hil', 'all') -and -not $b.Serial) {
        throw "bench: no console/flash COM port (tried $Port, COM10, CH344 channel B, CH342). Plug the UART0 adapter / the CH344 or cable the connector to the PC."
    }
    if ($What -in @('live', 'perf', 'usbeth', 'espnetlink') -and -not $b.DutOnline) {
        throw "bench: DUT $DutIp offline via the Pi (composed main flashed? hotspot up?)"
    }
    if ($What -eq 'perf' -and -not $b.Broker) {
        Write-Host 'bench: WARNING mosquitto not listening on the Pi - mqtt legs will fail' -ForegroundColor Yellow
    }
    if ($What -eq 'usbeth' -and -not $b.UsbEth) {
        throw "bench: USB-Ethernet adapter not detected on the DUT ($wiring). Plug it into the WiCAN USB connector + cable to Pi eth0."
    }
    if ($What -in @('espnetlink', 'espnlapn') -and -not $b.Espnetlink) {
        throw "bench: espnetlink not detected ($wiring). Plug the LTE dongle into the WiCAN USB connector + enable usb_host_manager & usb_acm_cli."
    }
}

# The DUT's hotspot lease moves; resolve it by device id on the Pi: the
# newest dnsmasq lease with hostname wican_<id> (the STA side, on the
# hotspot - what every bench leg wants), then the mDNS _wican._tcp record
# (avahi-browse; `getent hosts` returns ONE of the DUT's addresses at random)
# minus the DUT's own AP subnet 192.168.0.x, which avahi also advertises
# and which the Pi can reach only through the radio parked on that AP.
# Falls back to the historical bench address so URLs stay well-formed
# when the Pi is down (the preflight then reports pi=False).
function Resolve-DutIp {
    # no double quotes in the remote command: PowerShell 5.1 mangles them on the way to ssh
    $remote = ('ip=$(sudo sh -c ''cat /var/lib/NetworkManager/dnsmasq-*.leases 2>/dev/null'' | awk -v h=wican_{0} ''$4==h{{print $3}}'' | tail -1); ' +
               'if [ x$ip = x ]; then ip=$(timeout 8 avahi-browse -rtp _wican._tcp 2>/dev/null | awk -F'';'' -v h=wican_{0}.local ''length($1)==1 && $7==h && $8 !~ /^192.168.0./ {{print $8}}'' | head -1); fi; ' +
               'echo DUT_IP=$ip') -f $DeviceId
    $out = & ssh -o BatchMode=yes -o ConnectTimeout=8 $BenchHost $remote 2>$null
    if (($out | Out-String) -match 'DUT_IP=(\d+\.\d+\.\d+\.\d+)') {
        Write-Host "bench: DUT wican_$DeviceId resolved to $($Matches[1]) via $BenchHost" -ForegroundColor DarkGray
        return $Matches[1]
    }
    Write-Host "bench: could not resolve wican_$DeviceId on $BenchHost - using 10.42.0.62 (pass -DutIp to pin)" -ForegroundColor Yellow
    return '10.42.0.62'
}

# Legs that drive the DUT over the USB-NCM mgmt link call this first and
# SKIP (yellow) when the link is down, same fixture-absent pattern as
# usbeth/espnetlink. Returns $true when the stage should bail.
function Skip-IfNoUsbNcm {
    if ($script:bench -and -not $script:bench.UsbNcm) {
        $script:skipStage = $true
        $script:note = "USB-NCM 192.168.82.1 not up - usb_host_manager {enabled:true, role:'device', device_class:'ncm'} + submit"
        return $true
    }
    return $false
}

function Get-DutConditions {
    # Snapshot what the DUT was running - performance numbers are meaningless
    # without the conditions they were measured under.
    $st = & ssh -o BatchMode=yes $BenchHost "curl -s -m 5 http://$DutIp/api/status"
    if (-not $st) { $script:conditions += 'DUT /api/status unreachable'; return }
    Save-StageLog 'dut_api_status' $st
    try {
        $j = ($st | Out-String | ConvertFrom-Json)
        $bits = @(); foreach ($p in $j.bits.PSObject.Properties) { if ($p.Value) { $bits += $p.Name } }
        $script:conditions += "status bits: $($bits -join ', ')"
        $script:conditions += "fw $($j.version) on $($j.partition), uptime $($j.uptime)"
        if ($j.memory) { $script:conditions += "internal free $($j.memory.internal.free), largest $($j.memory.internal.largest_block)" }
    } catch { $script:conditions += 'status parse failed (raw in logs)' }
    $wifi = & ssh -o BatchMode=yes $BenchHost "curl -s -m 5 http://$DutIp/api/settings/wifi_manager"
    if ($wifi) { $script:conditions += "wifi: $wifi" }
    $ble = & ssh -o BatchMode=yes $BenchHost "curl -s -m 5 http://$DutIp/api/settings/ble_manager"
    if ($ble) { $script:conditions += "ble: $ble" }
}

function Write-Report {
    if ($NoReport -or $What -eq 'list' -or $script:stages.Count -eq 0) { return }
    $dir = Join-Path $repo 'test-reports'
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }
    $file = Join-Path $dir "$($script:runName).md"
    $branch = (& git -C $fwRepo rev-parse --abbrev-ref HEAD)
    $commit = (& git -C $fwRepo rev-parse --short HEAD)
    $dirty = ''; if (& git -C $fwRepo status --porcelain) { $dirty = ' +uncommitted' }
    $failed = @($script:stages | Where-Object { $_.Result -ne 'PASS' }).Count
    $overall = 'PASS'; if ($failed -gt 0) { $overall = "FAIL ($failed stage(s))" }

    $md = @()
    $md += "# WiCAN test report - $(Get-Date -Format 'yyyy-MM-dd HH:mm') - ``$What$(if ($Component) { " $Component" })`` - **$overall**"
    $md += ''
    $md += "- firmware: ``$branch`` @ ``$commit``$dirty"
    $md += "- bench: $BenchHost, DUT $DutIp ($Port), device id $DeviceId"
    foreach ($c in $script:conditions) { $md += "- DUT: $c" }
    $md += ''
    $md += '| stage | result | secs | notes |'
    $md += '|---|---|---|---|'
    foreach ($s in $script:stages) {
        $n = "$($s.Notes)" -replace '\|', '\|' -replace "`r?`n", ' '
        $md += "| $($s.Stage) | $($s.Result) | $($s.Seconds) | $n |"
    }
    if ($script:metrics.Count -gt 0) {
        $md += ''
        $md += '## Performance numbers'
        $md += ''
        foreach ($m in $script:metrics) { $md += "- **$($m.Label)**: ``$($m.Line)``" }
    }
    $md += ''
    $md += "Raw stage logs: ``test-reports/logs/$($script:runName)/`` (local only)."
    $md -join "`n" | Set-Content -Encoding utf8 $file
    Write-Host "report: $file" -ForegroundColor Cyan
}

# ---------------------------------------------------------------- idf env
function Use-IdfEnv {
    # -Idf picks the install (2026-10-27: 6.1 beside 6.0.2; build.ps1 carries
    # the same table): they share the tool versions below, only the IDF tree,
    # its python environment and the ROM file set differ (6.1.1, installed
    # 2026-12-05, asks for the set of 20260528). The 6.0.2 venv's base
    # interpreter vanished on 2026-10-19, so its stand-in is taken when the
    # venv is dead. Ver is what ESP_IDF_VERSION gets: ESP-IDF's own activation
    # sets major.minor ("6.1" for 6.1.1); the two older rows keep the word
    # they always had.
    $idfEnvs = @{
        '6.0.2' = @{ Path = 'C:\esp\v6.0.2\esp-idf'; Venv = 'C:\Espressif\tools\python\v6.0.2\venv'; Alt = 'C:\Espressif\tools\python_env\idf6.0_py3.10_env'; Rom = '20241011'; Ver = '6.0.2' }
        '6.1'   = @{ Path = 'C:\esp\v6.1\esp-idf';   Venv = 'C:\Espressif\tools\python\v6.1\venv';   Alt = ''; Rom = '20241011'; Ver = '6.1' }
        '6.1.1' = @{ Path = 'C:\esp\v6.1.1\esp-idf'; Venv = 'C:\Espressif\tools\python\v6.1.1\venv'; Alt = ''; Rom = '20260528'; Ver = '6.1' }
    }
    $e = $idfEnvs[$Idf]
    $venv = $e.Venv
    $runs = $false
    try { $null = & "$venv\Scripts\python.exe" -c 'pass' 2>$null; $runs = ($LASTEXITCODE -eq 0) } catch { $runs = $false }
    if (-not $runs -and $e.Alt -and (Test-Path "$($e.Alt)\Scripts\python.exe")) { $venv = $e.Alt }
    $env:IDF_PATH = $e.Path
    $env:IDF_TOOLS_PATH = 'C:\Espressif'
    $env:IDF_PYTHON_ENV_PATH = $venv
    $env:IDF_PYTHON_CHECK_CONSTRAINTS = 'no'
    $env:ESP_IDF_VERSION = $e.Ver
    # gdbinit generation needs this or ninja aborts BEFORE the app image
    # (the stale-bin trap, CHECKLIST 2026-07-05)
    $env:ESP_ROM_ELF_DIR = "C:\Espressif\tools\esp-rom-elfs\$($e.Rom)\"
    # ccache MUST be on PATH: build dirs configured from a ccache-enabled
    # shell bake `ccache gcc` into build.ninja, without it every compile
    # dies with "CreateProcess failed" (the 2026-07-05 `all` build failures)
    $env:PATH = "$venv\Scripts;" +
                'C:\Espressif\tools\ninja\1.12.1;C:\Espressif\tools\cmake\4.0.3\bin;' +
                'C:\Espressif\tools\xtensa-esp-elf\esp-15.2.0_20251204\xtensa-esp-elf\bin;' +
                'C:\Espressif\tools\ccache\4.12.1\ccache-4.12.1-windows-x86_64;' +
                'C:\Espressif\tools\idf-git\2.34.2\cmd;' + $env:PATH
}

function Invoke-Idf { param([string]$Dir, [string[]]$IdfArgs)
    Push-Location $Dir
    try { & python "$env:IDF_PATH\tools\idf.py" @IdfArgs; if ($LASTEXITCODE -ne 0) { throw "idf.py $IdfArgs failed" } }
    finally { Pop-Location }
}

function Invoke-BuildFlash { param([string]$AppDir)
    Use-IdfEnv
    # upstream espressif/mqtt bug: mqtt5_client.c is registered UNCONDITIONALLY
    # (and again conditionally) -> compile error whenever MQTT_PROTOCOL_5 is
    # off. Every managed copy in this repo is patched; a fresh re-download
    # (new managed_components) regresses - self-heal here (2026-07-06).
    $mqttCmake = "$AppDir\managed_components\espressif__mqtt\CMakeLists.txt"
    if (Test-Path $mqttCmake) {
        $content = Get-Content $mqttCmake -Raw
        if ($content -match [regex]::Escape('idf_component_register(SRCS "mqtt5_client.c" "${srcs}"')) {
            $content = $content.Replace('idf_component_register(SRCS "mqtt5_client.c" "${srcs}"',
                                        'idf_component_register(SRCS "${srcs}"')
            Set-Content -Path $mqttCmake -Value $content -Encoding utf8 -NoNewline
            Write-Host "patched upstream mqtt5 SRCS bug in $mqttCmake" -ForegroundColor Yellow
        }
    }
    # A build folder made with another ESP-IDF cannot be continued: its
    # bootloader subproject names the old source tree, ninja stops at "does
    # not match the source ... used to generate cache" and idf.py asks for a
    # fullclean. Start such an app again, with its generated sdkconfig
    # (2026-12-05: the filesystem and restart_tracker apps had last been built
    # with 6.0.2 and both went red after 44 s; neither file is tracked).
    $cache = "$AppDir\build\CMakeCache.txt"
    if (Test-Path $cache) {
        $tc = Select-String -Path $cache -Pattern '^CMAKE_TOOLCHAIN_FILE:FILEPATH=(.+)$' | Select-Object -First 1
        $idfNow = ($env:IDF_PATH -replace '\\', '/').TrimEnd('/')
        if ($tc -and -not $tc.Matches[0].Groups[1].Value.StartsWith("$idfNow/", [StringComparison]::OrdinalIgnoreCase)) {
            Write-Host "the build folder of $AppDir was made with another ESP-IDF ($($tc.Matches[0].Groups[1].Value)): starting it again" -ForegroundColor Yellow
            Remove-Item "$AppDir\build" -Recurse -Force
            Remove-Item "$AppDir\sdkconfig" -Force -ErrorAction SilentlyContinue
        }
    }
    if (-not (Test-Path "$AppDir\build\flash_args")) { Invoke-Idf $AppDir @('set-target', 'esp32s3') }
    & ninja -C "$AppDir\build"
    if ($LASTEXITCODE -ne 0) { Invoke-Idf $AppDir @('build') }  # first build via idf.py
    Push-Location "$AppDir\build"
    try {
        & python -m esptool --chip esp32s3 -p $Port -b 460800 --before default-reset --after hard-reset write-flash "@flash_args"
        if ($LASTEXITCODE -ne 0) { throw "flash failed" }
    } finally { Pop-Location }
}

# ---------------------------------------------------------------- bench sync
$script:benchSynced = $false
function Sync-BenchTools {
    if ($script:benchSynced) { return }
    $tar = Join-Path $env:TEMP 'wican_sync.tar'
    # stale-tar guard: a failed pack/copy must FAIL the sync, not silently
    # ship the previous archive (burned 2026-07-08: edited test never ran)
    if (Test-Path $tar) { Remove-Item $tar -Force }
    # Pin Windows bsdtar explicitly: when this script is launched from a
    # Git-Bash shell, GNU tar shadows it on PATH and treats the "C:\..."
    # temp path as a REMOTE host ("C:"), silently producing no local file.
    $tarExe = Join-Path $env:SystemRoot 'System32\tar.exe'
    if (-not (Test-Path $tarExe)) { $tarExe = 'tar' } # pre-1809 fallback
    # components live in the meatpi-components repos since the 2026-07-22
    # split; the dev tooling lives HERE since the 2026-07-26 Phase 3 move.
    # OVERLAY each repo's components/ into the same archive path, else the
    # Pi keeps running the pre-split sources as phantom suites (caught
    # 2026-07-26: Pi autopid was 4 days stale).
    $compRoots = Get-ComponentRoots
    Push-Location $repo
    try {
        & $tarExe -cf $tar --exclude '*/build' --exclude '*/build/*' `
            --exclude '*/managed_components' --exclude '*/managed_components/*' `
            --exclude '*/sdkconfig' tools
        foreach ($cr in $compRoots) {
            & $tarExe -rf $tar --exclude '*/build' --exclude '*/build/*' `
                --exclude '*/managed_components' --exclude '*/managed_components/*' `
                --exclude '*/sdkconfig' -C $cr components
        }
        # verify the ARTIFACT, not tar's exit code: bsdtar returns 1 on
        # benign warnings while still producing a valid archive. A missing
        # or trivially small file is the real failure (the old tar was
        # deleted above, so we can't silently ship a stale one).
        if (-not (Test-Path $tar) -or (Get-Item $tar).Length -lt 1MB) {
            throw 'bench sync: tar produced no usable archive'
        }
    } finally { Pop-Location }
    & scp -q $tar "${BenchHost}:/tmp/wican_sync.tar"
    if ($LASTEXITCODE -ne 0) { throw 'bench sync: scp failed' }
    & ssh -o BatchMode=yes $BenchHost "mkdir -p ~/wican && cd ~/wican && tar -xf /tmp/wican_sync.tar && sed -i 's/\r$//' tools/testbench/run_host_tests.sh && chmod +x tools/testbench/run_host_tests.sh"
    if ($LASTEXITCODE -ne 0) { throw 'bench sync failed' }
    $script:benchSynced = $true
}

# Run a command on the Pi, stream its lines to the console AND return them.
function Invoke-Bench { param([string]$Cmd)
    Sync-BenchTools
    return & ssh -o BatchMode=yes $BenchHost $Cmd | ForEach-Object { Write-Host $_; $_ }
}

# ---------------------------------------------------------------- test kinds
function Invoke-HostSuites { param([string]$Only)
    $filter = ''; if ($Only) { $filter = " $Only" }
    $out = Invoke-Bench "~/wican/tools/testbench/run_host_tests.sh$filter"
    $rc = $LASTEXITCODE
    Save-StageLog "host_suites$(if ($Only) { "_$Only" })" $out
    # per-suite rows straight from the script's summary block
    $inSummary = $false
    $totalNote = ''
    foreach ($line in $out) {
        if ($line -match '^=== SUMMARY ===') { $inSummary = $true; continue }
        if ($inSummary -and $line -match '^TOTAL: (.+)$') { $totalNote = $Matches[1]; continue }
        if ($inSummary -and $line -match '^(\S+): (.+)$') {
            $suite = $Matches[1]; $verdict = $Matches[2]   # -notmatch below clobbers $Matches
            $r = 'PASS'; if ($verdict -notmatch '^PASS') { $r = 'FAIL'; $script:anyFail = $true }
            $script:stages += [pscustomobject]@{ Stage = "host $suite"; Result = $r; Seconds = ''; Notes = $verdict }
        }
    }
    if ($rc -ne 0) { throw "host suites FAILED ($totalNote)" }
    $script:note = $totalNote
}

# Test apps inherit the MAIN firmware's sdkconfig.defaults and partition
# table through ..\..\.. of their directory (standard 7). Since the
# components live in their own repository that is the components repo's
# root, where neither file exists and CMake stops. Stage copies for the
# build and take them away again (2026-10-05: no target app had been built
# since the split).
function Add-TargetAppDefaults { param([string]$AppDir)
    $root = (Resolve-Path "$AppDir\..\..\..").Path
    $staged = @()
    foreach ($f in 'sdkconfig.defaults', 'wican_pro_partitions_table.csv') {
        if (-not (Test-Path "$root\$f")) {
            Copy-Item "$repo\$f" "$root\$f"
            $staged += "$root\$f"
        }
    }
    return , $staged
}

function Invoke-TargetApp { param([string]$Comp)
    $appDir = Get-CompDir "$Comp\test_apps"
    $staged = Add-TargetAppDefaults $appDir
    try { Invoke-BuildFlash $appDir }
    finally { foreach ($f in $staged) { Remove-Item $f -ErrorAction SilentlyContinue } }
    if ($Comp -eq 'restart_tracker') {
        # the app crashes on purpose, step by step: its own checker judges
        # every crash note against IDF's panic text of the same crash
        $out = & python "$repo\tools\testbench\system\rt_target_check.py" $Port "$env:TEMP\wican_$Comp.log" 2>&1 | ForEach-Object { Write-Host $_; "$_" }
        Save-StageLog 'target_restart_tracker' $out
        $verdict = $out | Select-String -Pattern '^RT TARGET PASS' | Select-Object -Last 1
        if (-not $verdict) { throw "restart_tracker target run FAILED (console: $env:TEMP\wican_$Comp.log)" }
        $script:note = $verdict.Line
        return
    }
    if ($Comp -eq 'ble_manager') {
        # app idles after BLE READY; the pass verdict comes from the Pi's
        # BLE controller driving it (tools/testbench/ble/ble_bench.py)
        & python "$repo\tools\testbench\lib\serial_capture.py" $Port 115200 60 "$env:TEMP\wican_$Comp.log" 'BLE READY'
        if ($LASTEXITCODE -ne 0) { throw "ble_manager app never printed BLE READY (log: $env:TEMP\wican_$Comp.log)" }
        $out = Invoke-Bench "for d in `$(bluetoothctl devices | awk '{print `$2}'); do bluetoothctl remove `$d > /dev/null 2>&1; done; cd ~/wican && sudo PYTHONPATH=/home/meatpi/.local/lib/python3.11/site-packages timeout 120 python3 -u tools/testbench/ble/ble_bench.py"
        Save-StageLog 'target_ble_manager_bench' $out
        if (-not ($out | Select-String -Quiet 'BLE BENCH PASS')) { throw 'ble_bench.py did not print BLE BENCH PASS' }
        $script:note = 'BLE BENCH PASS (driven from rpi001)'
        return
    }
    & python "$repo\tools\testbench\lib\serial_capture.py" $Port 115200 90 "$env:TEMP\wican_$Comp.log"
    if ($LASTEXITCODE -ne 0) { throw "$Comp target test FAILED (log: $env:TEMP\wican_$Comp.log)" }
    $script:note = 'TEST DONE, no crash signatures'
}

# The WiFi hardware suite predates the P4 bench access point (2026-10-02). Its
# fixtures (tools\testbench\lib\bench.py) delete every wican-* NetworkManager
# profile on the Pi except the two old hotspots, so wican-bench-usb, the DUT's
# only network today, would go with four more; they start hotspots on the Pi's
# parked radios and set those to autoconnect again at the end, and the suite
# leaves the DUT's stored WiFi settings on its own test network. It refuses to
# run until it has been reworked for the P4 rig (Ali, 2026-11-18).
$script:HilRefusal = 'the WiFi hardware suite predates the P4 bench access point: run on this rig it would delete the bench network profiles on the Pi (wican-bench-usb among them) and switch the old hotspots back on. Not run until it has been reworked for the P4 rig (TESTING.md, the hil row)'
function Invoke-HilSuite {
    throw "hil: $script:HilRefusal"
    Use-IdfEnv
    $hilDir = Get-CompDir 'wifi_manager\test_apps_hil'
    if ($Flash) { Invoke-BuildFlash $hilDir }
    # run from THIS repo root so pytest.ini + conftest.py (the HIL
    # fixtures) apply regardless of where the suite dir lives
    Push-Location $repo
    try {
        & python -m pytest $hilDir -v --dut-port $Port --bench-host $BenchHost
        if ($LASTEXITCODE -ne 0) { throw 'HIL suite FAILED' }
    } finally { Pop-Location }
    $script:note = 'pytest green'
}

# Live checks: the COMPOSED main firmware must be on the DUT, reachable at
# $DutIp, with the required channels/bridges enabled in settings (TESTING.md).
function Invoke-LiveChecks {
    Get-DutConditions
    Invoke-Stage 'live cli_ws (CLI over WebSocket)' {
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/wifi/cli_ws_test.py $DutIp"
        Save-StageLog 'live_cli_ws' $out
        if (-not ($out | Select-String -Quiet 'CLI WS PASS')) { throw 'no CLI WS PASS (ws_cli channel + cli<->ws_cli bridge enabled?)' }
        $script:note = 'CLI WS PASS'
    }
    Invoke-Stage 'live ws_obd (OBD over WebSocket)' {
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/wifi/ws_live_test.py $DutIp"
        Save-StageLog 'live_ws_obd' $out
        if (-not ($out | Select-String -Quiet 'WS LIVE PASS')) { throw 'no WS LIVE PASS (ws_obd channel + obd<->ws_obd bridge enabled?)' }
        $script:note = 'WS LIVE PASS'
    }
    Invoke-Stage 'live dbc_real (real-DBC parser cross-check)' {
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/can/dbc_real_test.py $DutIp"
        Save-StageLog 'live_dbc_real' $out
        if (-not ($out | Select-String -Quiet 'DBC REAL PASS')) { throw 'no DBC REAL PASS (fixtures/dbc synced? /api/autopid/dbc reachable?)' }
        $script:note = 'DBC REAL PASS'
    }
    # stack + memory audit: every task's stack_hw (PSRAM stacks corrupt
    # silently on overflow: 2026-07-22 lesson), the ephemeral job tasks
    # via their exit log line, and internal/PSRAM heap floors.
    Invoke-Stage 'live stack_audit (task watermarks + heap floors)' {
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/system/stack_audit_test.py $DutIp"
        Save-StageLog 'live_stack_audit' $out
        if (-not ($out | Select-String -Quiet 'STACK AUDIT PASS')) { throw 'no STACK AUDIT PASS (see watermark table in the log)' }
        $script:note = ($out | Select-String 'STACK AUDIT PASS' | Select-Object -Last 1).Line
    }
    # event_manager integration: discovery + validation + timer->mqtt.publish
    # (template render) + cooldown. Runs ON the Pi (broker + DUT reachable).
    Invoke-Stage 'live event_manager (rules/timers/templates/cooldown)' {
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/system/event_manager_bench.py $DutIp $DeviceId"
        Save-StageLog 'live_event_manager' $out
        if (-not ($out | Select-String -Quiet 'EVENT MGR PASS')) { throw 'no EVENT MGR PASS (mqtt enabled + broker reachable?)' }
        $script:note = 'EVENT MGR PASS'
    }
    # event_manager worker pool: a slow http.post must not stall the dispatcher
    Invoke-Stage 'live em_worker (non-blocking action pool)' {
        if (Skip-IfNoUsbNcm) { return }
        $py = $script:BenchPy
        $out = & $py -u "$repo\tools\testbench\system\em_worker_bench.py" 192.168.82.1 $BenchHost | ForEach-Object { Write-Host $_; $_ }
        Save-StageLog 'live_em_worker' $out
        if (-not ($out | Select-String -Quiet 'EM WORKER PASS')) { throw 'no EM WORKER PASS' }
        $script:note = 'EM WORKER PASS'
    }
    # HA integration: mock HA receiver on the Pi, register via /api/webhook,
    # assert {status+device_id, autopid_data, config} telemetry + failover +
    # stats. Runs on the PC (USB mgmt + ssh receiver on the Pi AP).
    Invoke-Stage 'live ha_webhook (Home Assistant telemetry)' {
        if (Skip-IfNoUsbNcm) { return }
        $py = $script:BenchPy
        # the receiver's address is the Pi as the DUT reaches it on the bench AP (10.42.1.1,
        # as the other stages name it); the bench's own default is the Pi's old hotspot
        # 10.42.0.1, gone since the P4 bench AP: every push failed on it (seen 2026-12-03,
        # the first run of this check with the USB link up since then)
        $out = & $py -u "$repo\tools\testbench\ha\ha_webhook_bench.py" 192.168.82.1 $BenchHost 10.42.1.1 | ForEach-Object { Write-Host $_; $_ }
        Save-StageLog 'live_ha_webhook' $out
        if (-not ($out | Select-String -Quiet 'HA WEBHOOK PASS')) { throw 'no HA WEBHOOK PASS (autopid enabled? the Pi at 10.42.1.1 reachable from the DUT station?)' }
        $script:note = 'HA WEBHOOK PASS'
    }
    # data_logger two-stream matrix (formats x params/CAN, rotation,
    # retention, gate) + the CAN-rate benchmark. Runs on the PC (USB
    # mgmt + ws_cli + PCAN); CAN legs self-skip without a PCAN.
    Invoke-Stage 'live datalog (data_logger streams + formats)' {
        if (Skip-IfNoUsbNcm) { return }
        $py = $script:BenchPy
        $out = & $py -u "$repo\tools\testbench\system\data_logger_bench.py" 192.168.82.1 | ForEach-Object { Write-Host $_; $_ }
        Save-StageLog 'live_datalog' $out
        if (-not ($out | Select-String -Quiet 'DATALOG PASS')) { throw 'no DATALOG PASS (SD card in? PCAN plugged? ws_cli enabled?)' }
        foreach ($m in ($out | Select-String '^METRIC (.+) = (.+)$')) {
            Add-Metric "DL $($m.Matches[0].Groups[1].Value)" $m.Matches[0].Groups[2].Value
        }
        $script:note = 'DATALOG PASS'
    }
    # bus-off recovery fault injection: PCAN 50k storm + DUT id-0 TX
    # forces a REAL bus-off (TEC 256), asserts the automatic recovery
    # (can_core_recovery). Self-skips without a PCAN.
    Invoke-Stage 'live canrec (bus-off auto-recovery)' {
        if (Skip-IfNoUsbNcm) { return }
        $py = $script:BenchPy
        $out = & $py -u "$repo\tools\testbench\can\can_recovery_bench.py" 192.168.82.1 | ForEach-Object { Write-Host $_; $_ }
        Save-StageLog 'live_canrec' $out
        if ($out | Select-String -Quiet 'SKIP: python-can') { $script:note = 'SKIP (no python-can)'; return }
        if (-not ($out | Select-String -Quiet 'CANREC PASS')) { throw 'no CANREC PASS (PCAN plugged? can_manager enabled?)' }
        foreach ($m in ($out | Select-String '^METRIC (.+) = (.+)$')) {
            Add-Metric "CANREC $($m.Matches[0].Groups[1].Value)" $m.Matches[0].Groups[2].Value
        }
        $script:note = 'CANREC PASS'
    }
    # external log sinks: TCP tail / UDP collector / ws_log / SD file
    # conservation with the `logsinks emit` known generator. Runs ON the
    # Pi (it binds the collector). Reboots the DUT 3x, restores settings.
    Invoke-Stage 'live logsinks (external log sinks conservation)' {
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/system/log_sinks_bench_test.py $DutIp"
        Save-StageLog 'live_logsinks' $out
        if (-not ($out | Select-String -Quiet 'LOG SINKS BENCH PASS')) { throw 'no LOG SINKS BENCH PASS (SD card in? ws_cli enabled?)' }
        $script:note = 'LOG SINKS BENCH PASS'
    }
    # auto-SKIP when the USB connector isn't hosting that device
    Invoke-Stage 'live usb-eth' { Invoke-UsbEthBench }
    Invoke-Stage 'live espnetlink' { Invoke-EspnetlinkBench }
    # BLE CLI wedge regression: enables BLE (WiFi stays on), drives the
    # CLI characteristics from the Pi's UB500 while GATT reads run
    # concurrently, restores BLE off. Reboots the DUT twice.
    Invoke-Stage 'live blecli (BLE CLI wedge regression)' {
        if (Skip-IfNoUsbNcm) { return }
        $py = $script:BenchPy
        $out = & $py -u "$repo\tools\testbench\ble\ble_cli_wedge_test.py" --usb 192.168.82.1 --bench $BenchHost | ForEach-Object { Write-Host $_; $_ }
        Save-StageLog 'live_blecli' $out
        if (-not ($out | Select-String -Quiet 'BLE CLI WEDGE PASS')) { throw 'no BLE CLI WEDGE PASS (UB500 on the Pi? BLE toggle failed?)' }
        $script:note = 'BLE CLI WEDGE PASS'
    }
    # LAST: reboots the DUT twice (settings flips); runs on the PC (USB
    # mgmt link + ssh probes from the Pi)
    Invoke-Stage 'live wifi_gate (network-trust lockdown)' {
        if (Skip-IfNoUsbNcm) { return }
        $py = $script:BenchPy
        $out = & $py -u "$repo\tools\testbench\wifi\wifi_gate_live_test.py" 192.168.82.1 $DutIp $BenchHost | ForEach-Object { Write-Host $_; $_ }
        Save-StageLog 'live_wifi_gate' $out
        if (-not ($out | Select-String -Quiet 'WIFI GATE PASS')) { throw 'no WIFI GATE PASS (USB link up? sta_trusted schema present?)' }
        $script:note = 'WIFI GATE PASS'
    }
}

# USB-Ethernet bench: needs the adapter physically on the WiCAN USB connector
# (host mode) + Pi eth-bench profile. SKIPs itself when the fixture is absent
# (e.g. the connector is cabled to the PC for usb_obd work).
function Invoke-UsbEthBench {
    if ($script:bench -and -not $script:bench.UsbEth) {
        $script:skipStage = $true
        $script:note = 'USB-Ethernet adapter not present (connector not in host-eth mode)'
        return
    }
    $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/usb/usb_eth_bench.py $DutIp"
    Save-StageLog 'usbeth_bench' $out
    if (-not ($out | Select-String -Quiet 'USB ETH TARGET PASS')) { throw 'no USB ETH TARGET PASS' }
    $script:note = 'USB ETH TARGET PASS'
}

# ESPNetLink (LTE dongle) bench: RNDIS data path + CDC-ACM modem console.
# SKIPs itself when the dongle isn't present.
function Invoke-EspnetlinkBench {
    if ($script:bench -and -not $script:bench.Espnetlink) {
        $script:skipStage = $true
        $script:note = 'espnetlink not present (no RNDIS + ACM console)'
        return
    }
    $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/usb/espnetlink_bench.py $DutIp"
    Save-StageLog 'espnetlink_bench' $out
    if (-not ($out | Select-String -Quiet 'ESPNETLINK TARGET PASS')) { throw 'no ESPNETLINK TARGET PASS' }
    $script:note = 'ESPNETLINK TARGET PASS (RNDIS data + ACM modem status)'
}

# Performance battery vs the composed main. WiFi-path benches run FIRST -
# a BLE client connect makes interface_manager suspend WiFi, so ble_ab goes
# last. Every scenario's summary line lands in the report's numbers section.
function Invoke-PerfBattery {
    Get-DutConditions
    Invoke-Stage 'perf mqtt rtt' {
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/wifi/mqtt_bench.py --device-id $DeviceId --scenario rtt --n 200 --size 512"
        Save-StageLog 'perf_mqtt_rtt' $out
        # a released image has no MQTT bench surface since 2026-12-03 (build.ps1 -Bench makes one that has)
        if ($out | Select-String -Quiet '^NO BENCH SURFACE') { $script:skipStage = $true; $script:note = 'SKIP (no MQTT bench surface: a release build, or MQTT not on the Pi broker)'; return }
        $line = $out | Select-String '^rtt size=' | Select-Object -Last 1
        if (-not $line) { throw 'no rtt summary (mqtt enabled + broker on the Pi?)' }
        Add-Metric 'MQTT RTT 512B' $line.Line
        $script:note = $line.Line
    }
    Invoke-Stage 'perf mqtt drain 4000B paced' {
        # size cap is BENCH_MAX_SIZE=4000 (main_bench.c) - a larger size is
        # silently ignored by the device
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/wifi/mqtt_bench.py --device-id $DeviceId --scenario throughput --n 300 --size 4000 --gap-ms 4"
        Save-StageLog 'perf_mqtt_drain' $out
        if ($out | Select-String -Quiet '^NO BENCH SURFACE') { $script:skipStage = $true; $script:note = 'SKIP (no MQTT bench surface: a release build, or MQTT not on the Pi broker)'; return }
        $line = $out | Select-String '^throughput size=' | Select-Object -Last 1
        if (-not $line) { throw 'no throughput summary' }
        if ($line.Line -match 'broker rx 0 msgs') { throw "device never published: $($line.Line)" }
        Add-Metric 'MQTT drain 4000B gap 4ms' $line.Line
        $script:note = $line.Line
    }
    Invoke-Stage 'perf ws latency (echo via /ws/can)' {
        # the scenario needs the channel ws_can on and a bridge ws_can <-> obd0; the
        # bench unit keeps both otherwise (the stage was red on that from 2026-11-16
        # on), so ws_echo_fixture.py sets them, runs the scenario and puts the two
        # settings documents back (two planned restarts; none on a unit that has them)
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/wifi/ws_echo_fixture.py --dut $DutIp --scenario latency"
        Save-StageLog 'perf_ws_latency' $out
        $line = $out | Select-String '^latency n=' | Select-Object -Last 1
        if (-not $line) { throw 'no latency summary (see the FIXTURE lines of the stage log)' }
        if (-not ($out | Select-String -Quiet '^WS ECHO FIXTURE PASS')) { throw 'the unit is not as found after the scenario (see the FIXTURE lines of the stage log)' }
        Add-Metric 'WS latency (ws_can<->obd0)' $line.Line
        $script:note = $line.Line
    }
    Invoke-Stage 'perf ws obd_poll' {
        $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/wifi/ws_bench.py --host $DutIp --scenario obd_poll --secs 30"
        Save-StageLog 'perf_ws_obd_poll' $out
        $line = $out | Select-String '^obd_poll n=' | Select-Object -Last 1
        if (-not $line) { throw 'no obd_poll summary' }
        Add-Metric 'WS OBD poll 30s' $line.Line
        $script:note = $line.Line
    }
    Invoke-Stage 'perf ble A/B (suspends WiFi while connected)' {
        # SKIPs when BLE is off in the DUT's settings (the canonical bench set
        # ships it off; 2026-10-28 the leg failed with SCAN FAILED on it):
        # the fixture-absent pattern, the scan finds nobody by design
        $stj = & ssh -o BatchMode=yes $BenchHost "curl -s -m 5 http://$DutIp/api/status"
        try { $bleOn = [bool](($stj | Out-String | ConvertFrom-Json).bits.ble_enabled) } catch { $bleOn = $true }
        if (-not $bleOn) { $script:skipStage = $true; $script:note = 'SKIP (BLE disabled in the DUT settings)'; return }
        $out = Invoke-Bench "for d in `$(bluetoothctl devices | awk '{print `$2}'); do bluetoothctl remove `$d > /dev/null 2>&1; done; cd ~/wican && sudo PYTHONPATH=/home/meatpi/.local/lib/python3.11/site-packages timeout 180 python3 -u tools/testbench/ble/ble_ab.py --dut $DutIp"
        Save-StageLog 'perf_ble_ab' $out
        $line = $out | Select-String 'BLE AB DONE' | Select-Object -Last 1
        if (-not $line) { throw 'no BLE AB DONE summary' }
        Add-Metric 'BLE A/B (RTT + TX/RX pipes)' $line.Line
        $script:note = 'BLE AB DONE (numbers in perf section)'
    }
}

function Show-Inventory {
    Write-Host "host suites (.\test.ps1 host [component]):" -ForegroundColor Cyan
    $seen = @{}
    foreach ($root in Get-ComponentRoots) {
        Get-ChildItem "$root\components\*\host_test\CMakeLists.txt" -ErrorAction SilentlyContinue | ForEach-Object {
            $seen[$_.Directory.Parent.Name] = $true }
    }
    $seen.Keys | Sort-Object | ForEach-Object { Write-Host "  $_" }
    Write-Host "target apps (.\test.ps1 target <component>):" -ForegroundColor Cyan
    foreach ($t in $targets) { Write-Host "  $t" }
    Write-Host 'other kinds:' -ForegroundColor Cyan
    Write-Host '  check  - the bench preflight alone (~10 s): serial fixtures by PnP name, DUT address, Pi, broker'
    Write-Host '  hil    - WiFi hardware-in-the-loop pytest (add -Flash the first time)'
    Write-Host '  live   - cli_ws + ws_obd + dbc_real + stack_audit + usb-eth (auto-skip) vs the composed main'
    Write-Host '  stackaudit - static frame-vs-stack audit (tools/stack_audit.py) + live task watermarks/heap floors'
    Write-Host '  dwc2       - DWC2 kill-vs-ISR race hammer (espnetlink dongle on the USB host port)'
    Write-Host '  perf   - mqtt rtt/drain, ws latency/obd_poll, ble A/B'
    Write-Host '  usbeth - USB-Ethernet bench (needs the adapter on the USB connector)'
    Write-Host '  espnetlink - LTE dongle bench: RNDIS data path + CDC-ACM modem console'
    Write-Host '  blesec     - BLE bonding + security (gate / pair / persist) on the Pi UB500'
    Write-Host '  blehttp    - the HTTP API over BLE: storage (/data + /sd), settings, UDS, errors (BLE API PASS + BLE STORAGE PASS)'
    Write-Host '  blej2534   - J2534 PassThru over BLE: CAN, filters, ISO15765, reflash gate, second tester refused'
    Write-Host '  blej2534dll - the J2534 driver DLL over Bluetooth, called like an application from this PC''s own Bluetooth adapter (2026-11-29, driver 1.11): the unit prepared and paired as the WiCAN J2534 Configurator does it, PassThruOpen and the versions, 20 UDS requests each answered with the time from write to answer, close and reopen in one program, a program that leaves without PassThruClose and still ends, three 4000-byte requests, the link dropped mid-session, and what PassThruOpen says when Bluetooth is off on the PC, when the pairing is older than the J2534 server, and when there is no pairing; this PC''s Bluetooth and the unit''s settings put back (4 planned restarts, ~7 min)'
    Write-Host '  blecanraw  - binary CAN records over BLE (can <-raw-> ble bridge): live bus, answered requests, 29-bit'
    Write-Host '  bleoverload - the Bluetooth data pipe under overload (2026-11-18), slcan over BLE: a bus that makes three times what the link carries (what arrives is whole lines only, every byte that does not arrive is counted, a write during it is answered within 2 s), then writes while the unit cannot send (a write it accepts reaches the bus, one it cannot hold is refused with an ATT error and counted), the link up all through (needs: rpi001 with its Bluetooth adapter, the PCAN on the unit''s bus (WICAN_PCAN_DUT), ECU sim v2; prints BLE OVERLOAD PASS; about 3 min, two planned restarts)'
    Write-Host '  blephy     - BLE 5 settings: 1M vs 2M PHY throughput/RTT, legacy + extended advertising sets (-NoHandover keeps the station up across the link: needed on a DUT in station-only mode; the PC legs need this PC''s Bluetooth radio on and no stale Windows pairing record for the DUT)'
    Write-Host '  blethru    - BLE throughput with the ECU simulator as the central (notify/write/read/tunnel vs the esp-idf reference); the DUT must arrive with BLE on, passkey 421337, phy auto on the Full profile, and on this rig sta_ble_handover off (2026-10-31)'
    Write-Host '  bleram     - the Bluetooth memory profile (ble_manager v5, 2026-10-31): one boot per profile (off, full, lean), the internal heap at a fixed uptime, the Pi scanning for the DUT as the on-air witness, /api/ble echoing the sizing, Lean refusing the BLE 5 words, the found settings put back (4 planned reboots, ~8 min; the knob rows: the bench --measure)'
    Write-Host '  autobaud   - CAN listen-before-talk, auto bit rate and the autopid bus guard: PCAN keeps the bus alive and counts error frames (~10 min, 21 planned restarts and 2 power-ons)'
    Write-Host '  profilee2e - a published vehicle profile end to end (2026-10-21): the Leaf ZE1 profile imported the way the web UI imports it (index shift, renames, passive filters) and polled against an ECU played FROM THE PROFILE on the PCAN (every reply and every filter frame with bytes the bench chose); the values the device publishes must be what the profile''s expressions mean, every request answered, the filters decoded, the rows re-read, restore (2 planned restarts, ~5 min; by hand --profiles <checkout>\vehicle_profiles.json tests a profile before it is pushed)'
    Write-Host '  slcan      - slcan over TCP 3333 (2026-10-16): first the trap (the server on with no connection row: client connected, nothing arrives, the W line and bridge:null say why), then the bridged path: python-can on the PC and on rpi001, slcand + SocketCAN, the /ws/can monitor beside the TCP client, exactly-N with PCAN as the generator, TX both ways, restore (2 to 3 planned restarts, ~3 min)'
    Write-Host '  canmax     - the most frames a CAN bus can carry (2026-11-18): the bus kept full (one frame after the other) at 500 and 1000 kbit/s with three frame shapes (8 data bytes, no data = the most frames, 29-bit), exactly N frames each; the CAN driver must count every one and a slcan client on TCP 3333 must get every one, once and in order; the most classic CAN can carry (20,833 frames a second at 1000 kbit/s) is above what the unit takes, and there every lost frame must be in a counter (needs: PCAN on the DUT bus (WICAN_PCAN_DUT) + ECU sim v2 + rpi001; prints CAN MAX RATE PASS; about 3 min, three planned restarts)'
    Write-Host '  mqttbatch  - CAN over MQTT with a small batch on a busy bus (2026-11-18): every MQTT message is one JSON object, every frame once and in order, and a loss on this path is on /api/bridges (losses) (needs: the PCAN on the unit''s bus, rpi001 with mosquitto; prints MQTT CAN BATCH PASS; ~2 min, four planned restarts)'
    Write-Host '  sleepapi   - a client''s sleep requests (2026-12-01, Ali: apps and Home Assistant keep the device awake, put it to sleep, put it to sleep with a wake time, and hear that it is going to sleep): what is refused (a sleep without a wake time above the wake voltage, times out of range); a keep-awake lease asked for ahead holds the 1 min sleep delay, is renewed shorter and runs out by itself; one ended by its owner; under the critical floor a lease of an hour does not move the floor''s 5 min; a sleep with a wake time asked for above the wake voltage sleeps at 14 V and comes back at its time (timer_wake), or earlier once the battery dropped and rose; a sleep without a wake time with sleep mode off; and in every leg the last push to a stand-in for Home Assistant says sleeping with the cause and the wake time; a stand-in that answers that push late: asleep when the push''s own 6 s are over, no E line; a keep-awake keeps the car polled under the sleep voltage unless it says poll false (needs: the ECU sim v2 supply, rpi001 with python3; prints SLEEP API PASS; ~16 min, ten planned restarts; -DriveArgs ''--skip-floor'' drops the floor leg, ''--only A,E'' picks legs)'
    Write-Host '  mqttstatus - the MQTT status topic says offline when the unit ends its broker session itself (2026-11-30, GitHub issue 1111: the topic kept online through a sleep): offline then online across a planned restart, a retained offline by the sleep entry and while the unit sleeps, online after the wake, and with the broker frozen for 7 s a restart that waits its 2 s, says so at W and logs no E line (needs: the ECU sim v2 supply, rpi001 with mosquitto and sudo -n, the unit''s mqtt_manager on that broker; prints MQTT STATUS PASS; ~3 min, four planned restarts)'
    Write-Host '  flashlock  - the script engine''s ECU flash lock on the device (2026-11-30, meatpi-components pull request 18 and our four points on top): a committed run refuses changes with 423 and other senders at the transmit gate and the chip''s bus lock, the chip''s own words still pass; a failed flash keeps the bus locked and the device manageable; the chip is put to sleep by its word under a held lock; a restart comes back in recovery; release with the acknowledgement; Stop inside a 20 s wait ends the run within 1.5 s; a recovery run opens the lock; a sleep entry waits while a flash is being written (needs: the unit''s own CAN node on, the simulator answering 7E0 01 00; prints FLASH LOCK PASS; ~1.5 min, four planned restarts, two test sleeps of 8 s; -SkipSleep leaves those out)'
    Write-Host '  canbusoff  - the CAN transmitter after bus-off, again and again (2026-11-18): 18 real bus-offs made with the PCAN, every frame sent or counted lost after each, 20 frames on the bus after the last, no reset of the unit (needs: the PCAN on the unit''s bus; prints CAN BUSOFF SLOTS PASS; ~40 s; it logs one E line per bus-off on purpose)'
    Write-Host '  logtail    - the TCP log tail and a client whose link stalls (2026-11-18): ACKs late by 2 s cost nothing, by 8 s cost lines that are counted, a client that keeps up is not held back, a client that takes nothing for 10 s is closed with a line in the log (needs: rpi001 with sudo, tc netem, nft; prints LOG TAIL STALL PASS; ~3.5 min, two planned restarts)'
    Write-Host '  usbobd     - the usb_obd jack as a pipe (2026-11-18): a short write from the PC is on its way in 2 ms, every byte of a stream arrives, the bytes the UART loses during a flash write are counted (rx_overruns) (needs: the unit''s USB-C cabled to this PC; prints USB OBD PIPE PASS, or SKIP without the cable; ~50 s, two planned restarts)'
    Write-Host '  httpauth   - the admin password (2026-11-18; a stored hash, logins, a delay and a cross-site rule since 2026-12-04): the bench switches it on and sets a password of its own by the route (no setting any more, holds without a restart), then: a request without it is 401 with the Basic prompt, with Basic or Bearer 200, a wrong one 401, the old wican_auth cookie 401; a WebSocket handshake without it is refused; a WebSocket session opened with it stays a WebSocket (the data frames used to be answered with an HTTP 401 written into the stream); a login gets the cookie wican_session, a logout ends it; a request made by another site''s page is 403; three wrong passwords are judged at once, then the address waits (429 with Retry-After), a login and a token do not; the app tokens (issue #1106, 2026-11-29): one handed out for the password and accepted as Bearer and Basic, the list without a secret, a token cannot create tokens, the same name again replaces its token, a restart asked for with the token, eight names and the ninth refused, a token revokes only itself; a change of the password by the route revokes them all and ends every other login; the password removed again (needs: rpi001; prints HTTP AUTH PASS; 49 checks, three planned restarts; a run that died leaves the password on: python tools\testbench\wifi\http_auth_bench.py --restore-only)'
    Write-Host '  routes     - which route answers a request (2026-12-03): the web server holds the WebSocket routes and one wildcard, http_server_manager matches the request against its own table. Every kind of answer is asked for: a route with and without a query, a specific route before the wildcard of its family, an exact path, the asset server behind the table (the page, 404), 405 for a method no route has and the session ended after it, an absolute target, three requests on one session, a WebSocket handshake with frames, 300 requests in a row; the route table as found, no restart, no new E line (needs: rpi001; prints HTTP ROUTES PASS; about 40 s; the bench only asks, it writes nothing)'
    Write-Host '  reach      - who a server without a password answers (2026-12-04, the EU cybersecurity list): a TCP or UDP server and the log tail answer the unit''s own access point and nobody else unless allow_lan / tcp_allow_lan is on. A client on the home network is closed at once, counted (refused_lan) and named in the log; a packet for the access point''s address that comes in through the station is not taken as local; a client on the unit''s own access point is answered; with the switch on the home network is answered; a version 1 settings document keeps a server that was on open and gives one that was off the new default (needs: rpi001 with sudo for ip route and nmcli, a free radio on it for the unit''s access point; prints REACH PASS; ~5 min, four planned restarts). See testing/reach.md'
    Write-Host '  https      - HTTPS on the web server (2026-12-05, the EU cybersecurity list): the unit also answers at https:// (port 443) with a certificate it made for itself and keeps. The handshake (TLS 1.3) and the certificate as OpenSSL reads it (ECDSA P-256, its names, its fingerprint the same as the state route shows, a client that trusts only it verifies the unit); the routes and the page over https as in clear; four TLS sessions and a fifth, both servers under load, a client that says nothing, plain http on port 443, a session the client resets; a WebSocket over wss (a console command, the close frame answered, a client torn away); what four sessions cost in RAM; the firmware image through TLS (refused for a wrong digest, then installed when the build folder''s image is the very build the unit runs); since 2026-12-06 a client that stops in the middle of an upload (given up after 30 s of silence, neither server held longer), a client that is only slow (waited for on both servers alike) and a restart under open HTTPS sessions (no E line on the console); the stacks; then with a password and "plain http sent on": 307 with the https address before anything is judged, the unit''s own access point still answered in clear, the login cookie over https, 300 log lines over wss, a wss client that stops reading dropped after 10 s; the certificate the same after each restart; the unit as found, no E line (needs: rpi001 with OpenSSL and curl, sudo and a free radio there for the access point leg; the unit open; prints HTTPS PASS; ~10 min, four planned restarts; a run that died leaves the password on and plain http sent on: python tools\testbench\wifi\https_bench.py --dut-ip <ip> --restore-only through the two tunnels). See testing/https.md'
    Write-Host '  firstpw    - a firmware that makes the admin password mandatory (2026-12-04, the EU cybersecurity list): the build with the first-use rules arrives as an update on a unit that was open; the page asks for the first password and every other request is 401 until it is set; the password can be changed, not removed; the plain build back the same way (needs: .\build.ps1 AND .\build.ps1 -SetupRequired, rpi001; the unit open and on the plain build; prints FIRST PASSWORD PASS; ~3 min, three planned restarts). See testing/firstpw.md'
    Write-Host '  factory    - the factory default mode (2026-12-04, the EU cybersecurity list): after a FACTORY RESET the build with the first-use rules brings up no radio; `setup open` on the console (the button held 5 s) opens a WPA3-only access point for one device and 3 minutes, the page takes the two passwords, `setup press` (the button) stores them; then normal use. Every part of the unit is restored from the card''s copy and the plain build put back (needs: both builds, a card in the unit, the unit''s serial console with -Port COMn, rpi001 with its two spare radios; prints FACTORY SETUP PASS; ~12 min; the reset erases the unit''s NVS). See testing/factory.md'
    Write-Host '  fwsign     - signed firmware and developer mode (2026-12-04, the EU cybersecurity list): a build that trusts the bench PC''s own signing key arrives as an update; without a signature, with another key''s, with a byte changed or with the sector cut off an upload is 403 with its own sentence and nothing is activated; a signed file is taken; with developer mode on an unsigned upload is taken and named in the log, and an update from the release list is still refused without the signature; the plain build back as a signed upload (needs: .\build.ps1 AND .\build.ps1 -BenchKey, the unit''s serial console with -Port COMn, rpi001 serving a release list on 8446; prints FW SIGN PASS; ~15 min, nine planned restarts). See testing/fwsign.md'
    Write-Host '  fullreset  - the full factory reset (2026-12-04, the EU cybersecurity list): the reset that also drops the backup key and removes what WiCAN wrote to the SD card (its logs, tracks, CAN logs, device logs and backup copies) at the start behind it, before anything is started; the owner''s own files on the card stay; the note for the card survives a power cut; the security log starts with the reset. THE STAGE ERASES THOSE FOLDERS ON THE BENCH UNIT''S CARD and resets the unit; its settings and files come back from the document it downloads first (needs: .\build.ps1, a card in the unit, the unit''s serial console with -Port COMn, the Pi''s spare radio, the unit''s supply for one power cut; prints FULL RESET PASS; ~8 min). See testing/fullreset.md'
    Write-Host '  seclog     - the security log (2026-12-04, the EU cybersecurity list): who got in, who was turned away, what was changed and who read the recorded data, kept in three files that no route reads or deletes. One record each for a settings change, the password, wrong passwords (one record with a count), a login, a logout, an app token made, revoked and refused, another site''s request, a backup download, a file that is no firmware and a firmware upload, each with the sender''s address; the views of the route, nothing erases it, the console command, the recorded data (2026-12-05: a log file downloaded, the logged values and a GPS track read and the logger making room are records of the class data, a log file replaced or removed is a change), a planned restart half a second after an event, a power cut, 140 refusals that leave the change records and the data records alone (needs: .\build.ps1, the unit''s serial console with -Port COMn, the unit''s supply for one power cut, an SD card in the unit; prints SECURITY LOG PASS; ~4 min, seven planned restarts and one power cut; the logger is on for one leg and put back; its records stay in the unit''s log). See testing/seclog.md'
    Write-Host '  nesting    - a JSON text that nests too deep (2026-12-03): the parser reads 24 levels at most (1000 before, 64 bytes of the web server task''s stack per level), a settings document may nest 12 (deeper ones made the library''s compare take twice as long per level). A 13-level document refused, texts of 25 to 15000 levels refused without costing stack, a 12-level document taken, compared at once and kept over a restart, a backup with a 13-level document refused, restore (2 planned restarts, ~2 min)'
    Write-Host '  uploadconfirm - a firmware file installed by upload is confirmed at its first start, before the OBD chip is brought up, and nothing puts the device to sleep while it is received (2026-11-21, GitHub issue #1075; it was "once it has settled" since 2026-11-18): the bench uploads build\wican-fw_obd_pro.bin to POST /api/ota/upload, reads the new slot as valid at the first status read, finds the confirm ahead of the chip''s first word in the log ring, cuts the supply inside the first minute (the same slot comes back), then lets the sleep countdown run to 22 s from its end and uploads again (the upload ends well, the unit restarts into the image) (needs: rpi001, the simulator''s supply, a unit whose bootloader can fall back; prints UPLOAD CONFIRM PASS; about 9 min with a 5 min sleep delay)'
    Write-Host '  j2534auto  - a tester states the bit rate on a silent bus (2026-10-17): with Automatic and a bus that only answers when asked, a J2534 CONNECT at a rate the node does not know is refused and said so (tx_refused, the W lines), a CONNECT at 500k is taken (adopted, writes and the ISO15765 reply flow, frames then prove it), after a restart an slcan client''s S6 does the same through the bridge, restore (3 planned restarts, ~4 min)'
    Write-Host '  j2534canoff - a J2534 tool with the CAN interface switched off (2026-12-15): CONNECT was answered 0x07 and the tool gave up; now the CAN node comes up for the tool and goes down with it, quiet bus and live bus, CAN / ISO15765 / TP2_0_PS, a wrong bit rate refused, the rest of the unit finds the interface off, the tool vanishing, Automate after it, 40 times in a row with files being written, listen only, restore (3 planned restarts, ~2.5 min)'
    Write-Host '  j2534std   - a standard J2534 tool through the PassThru server (2026-10-19): udsoncan''s byte stream through the DLL replayed byte-exact (the 4-byte id first, the pad flag per message, TxDone and START_OF_MESSAGE indications, a multi-frame VIN, two ECUs on one channel, functional 7DF through a PASS filter, the reflash gate behind the id), then the installed wican_j2534.dll driven by udsoncan under the 32-bit Python; restore (2 planned restarts, ~1 min)'
    Write-Host '  j2534vbat  - READ_VBATT on the wire and through the DLL at 13.5/14.5 V; fake-device error cases; restore. Optional component driver runs only the fake-device checks.'
    Write-Host '  j2534vpw   - J1850 VPW through the PassThru server (2026-11-11): ECU sim v2 on VPW alone, the J2534 server switched on for the run, CONNECT J1850VPW, a PASS filter on the functional reply target 6B, 01 00 and 01 0C each answered 48 6B 10 41 ..; the chip''s memory compared before and after (nothing written); the simulator and the settings restored (2 planned restarts, 2 simulator restarts, ~1 min). Until that day the channel''s init sent ATD behind ATTP2 and three ST pass filters, and never heard a VPW node'
    Write-Host '  j2534tp20  - TP2.0 as its own J2534 protocol (TP2_0_PS) against an ECU that follows SAE J2819, played by the PCAN (2026-11-16): the channel setup, data both ways (a 601-byte request in blocks), the connection test once a second answered with a connection acknowledge and the connection kept, the broadcast key 55 55 / AA AA, the re-triggered broadcast (five, then one per period), ERR_NO_CONNECTION_ESTABLISHED 0x10001, GET_DEVICE_INFO with a parameter list, a request nobody answers, the teardown; an exchange published from a real car byte for byte, four connections at once, 4092-byte messages at full speed with every byte and the CAN counters checked, an ISO15765 channel beside it, a lost telegram / receiver not ready / a break injected by the ECU; then the built driver DLL called like an application; restore (2 planned restarts, ~1 min)'
    Write-Host '  j2534fc    - ISO 15765 flow control as a J2534 tool sets it (2026-11-17): an ECU played by the PCAN the way ISO 15765-2 writes it, every flow control read off the bus; a channel opens with ISO15765_BS 0 / ISO15765_STMIN 0 (SAE J2534-1), SET_CONFIG changes an open session and GET_CONFIG reads the values back, each value alone, STMIN in microseconds, the scope (a later filter, a second channel, a channel opened again), BS 0 over 585 consecutive frames with one flow control, values out of range refused with nothing changed, a list with DATA_RATE and LOOPBACK beside them, the id alone as drivers up to 1.8 send it; 100 answers of 4095 bytes at the full line rate with every byte, the CAN loss counters and the ISO-TP provider''s counters checked (the unit''s flash at rest), then the same rate with three files written to the unit''s flash meanwhile and nothing lost; the device''s own UDS client still at BS 8 / STmin 1 ms; then the built driver DLL called like an application; restore (2 planned restarts, ~1.5 min)'
    Write-Host '  j2534session - a J2534 session when something goes wrong beside it (2026-11-18): the PC vanishes without closing (keepalive and a send timeout free the one session: about 25 s idle, about 6 s while sending), a second connection is still not served while a session lives, a receive queue that runs over is reported (EVENT RX_LOST on the wire, ERR_BUFFER_OVERFLOW from the DLL), a 2 s ISO 15765 write beside 500 received frames and two periodic messages (nothing lost, nothing late, nothing piled up), a periodic message ends with its channel, the return codes by wire version (SAE J2534-1''s numbers for a client that asks for version 2), the driver DLL against fake devices and the unit; PCAN as the ECU and the traffic, a helper on the Pi as the client that vanishes; restore (2 planned restarts, ~2.5 min)'
    Write-Host '  j2534ext   - ISO 15765 extended addressing through the J2534 server (2026-11-20, ISO15765_ADDR_TYPE): a gateway played by the PCAN with two ECUs behind one pair of ids, told apart by the address extension in front of every frame; two FLOW_CONTROL filters on those ids share one subscription, single frames of six bytes, messages in several frames both ways with every frame read off the bus (4095 bytes each way), two answers frame by frame in turn, a frame for nobody left alone, five TxDone for five messages of one write, an acknowledgement read before the START_OF_MESSAGE that followed it, a normal filter taking the place of the extended sessions, ten sessions on a channel and the device''s twelve with what they cost, a busy bus beside it with no loss told; then the built driver DLL called like an application; restore (2 planned restarts, ~1.5 min)'
    Write-Host '  multibus   - Automate rows on MS, single-wire and CH CAN beside the car''s OBD protocol (2026-11-11): the Test route on each bus and its refusals, a bus at another speed than its usual one, the words the chip stores (STP nn, VTP nnn, ATLNK) refused in a row that is on, in a test and in a car''s own init, a type init with one kept as typed, never sent and its rows on the car''s protocol not asked, seven rows polled over four buses (every row answered, about four changes of bus a round, the chip on the car''s protocol between the rounds), the rows of the other buses with the HS bus off, a bus that ends in CAN ERROR rested, nothing asked on any bus under the voltage pause, an ELM app in the middle of it; the chip''s memory compared before and after (nothing written); ECU sim v2 with its four CAN buses, which is the unit''s supply too (3 planned restarts, ~8 min)'
    Write-Host '  cansend    - can.send, a raw frame on any bus of the OBD connector (2026-11-21, issue #1072): POST /api/can/send, the rule action and the script binding; one frame on each bus through the OBD chip with 11 and 29 bit ids, read by ECU sim v2 on that bus exactly as given, WiCAN''s own CAN controller, a sequence with gaps, nobody on the bus, the single-wire wake mode against the simulator''s sleeping transceiver, an app on the chip, a car before CAN (J1850 VPW, ISO 9141-2; -SkipPrecan drops it), sends in the middle of the polling; the chip''s store the same before and after (needs: ECU sim v2 with every bus; prints CAN SEND PASS; about 5 min, up to six planned restarts, three with -SkipPrecan; the settings and the simulator are put back)'
    Write-Host '  groupdefault - an Automate group stored off stays off (2026-11-25, GitHub issue #1058, meatpi-components pull request #17): four groups with one row each, "enabled_default": false (what the web UI''s word is), "enabled": false, "enabled_default": true and neither word; the groups'' state and which rows were asked after a PUT of the tables, after a switch at runtime and the same PUT again, and from the first answer after a restart; no E line (~2.5 min, 1 planned restart; needs the ECU simulator answering 7DF)'
    Write-Host '  contactonce - first contact looks for the car once per power-on (issue #1126, 2026-12-10): two groups stored off, one row each; a power-on (the supply cut for 5 s) looks for the car (a request of the unit''s own at the simulator, the identity check); a restart behind it does not: for 100 s from the boot no frame reaches the simulator (its receive log is the witness; the probe that stands in for a poll used to ask 0100 every 10 to 80 s) and the unit says once that the car is taken as the car on the plug; a group switched on is polled and nothing else is asked; a sleep by request and its wake: no frame either; a second power-on looks again; the tables, the settings, the store and the supply back as found (~6 min, 5 planned starts, two of them power-ons and one a wake; needs the ECU sim v2 on the connector as the bus and the supply, and a current car in the store; prints CONTACT ONCE PASS)'
    Write-Host '  twoecus    - a request two ECUs answer (2026-11-27, a field report: an odometer that read FFFFFF = 16777215 km about half of the time on v6, never on 4.5x): two ECUs played on the PCAN answer one identifier; a custom or vehicle row reads the first ECU that answers the request (the real value ahead of a lower id with FF FF FF, a refusal passed over, 29-bit ids, the poller on a row of the table), a standard row keeps the lowest id; the table and the simulator put back (~2.5 min, no restart, no setting changed)'
    Write-Host '  longreply  - a reply longer than 32 frames (2026-12-02, GitHub issue #1114: a 483-byte record, 70 frames, gave values for its first 32 frames and nothing for the rest, without a word): one ECU played on the PCAN with real ISO-TP; 70 frames whole through the test route on 11-bit and 29-bit ids, 160 frames whole (what a row reads to), 161 and 215 frames answered with "cut" and the sentence while the front stays good; the poller publishes behind frame 31, counts a cut reply (stats.replies_cut) and names its row once in the log; a slow ECU (70 frames with 25 ms between them, 1.8 s) read whole, since a request waits while the chip keeps printing; a reply the chip ends early (ATAT0;ATST19 in the row, 300 ms between the frames) reported with "cut" and how many bytes came; AUTOPID LONG REPLY PASS; PC, PCAN on the DUT bus; ~2.5 min, no restart, no setting changed'
    Write-Host '  appchip    - an app on the OBD chip beside AutoPID (2026-11-25, GitHub issue #1078, meatpi-components pull request #14): a table of rows that set a header and a receive filter, asked back to back; an app''s first command on TCP 35000 is answered and costs the poller no poll, ATZ and ATD as the first command clean the chip (every marked frame in the monitor behind them, the car''s protocol, 0100 from 7E8), 25 s of ATMA with no STOPPED while can.send through the chip and the test route answer 409, the app that closes in the middle of its monitor on TCP and on /ws/obd (the poller back in seconds, not at the two minutes), a connected and silent app that receives nothing of the poller''s, the two minute cap; no E line (~6 min, -SkipCap leaves the cap out: ~3.5 min; no restart; needs the ECU simulator answering 7E0 and 7E2 and the unit''s CAN controller on the bus)'
    Write-Host '  udsconsole - a long UDS answer whole, on every path (2026-11-26, the report "the uds command cuts the response at about 80 bytes"): the same request through POST /api/uds/request and the uds console command over /ws/cli, answers of 7 to 4095 bytes from the simulator''s memory compared to the byte, the line''s [transport, ms] end and the console''s output counters; the request as typed (7 and 64 bytes with every byte a word, 0x words, one : word; 65 bytes and a 70-byte word refused with nothing sent); the OBD chip behind a row whose init moved the flow control (ATFCSH7E4;ATFCSD300000;ATFCSM1, polled every 250 ms): 20 multi-frame reads with the poller writing to the chip in front of each, answers of 20 to 4095 bytes at the start of a conversation, the console command (~3 min, 2 planned restarts, 4 when Automate was off; -SkipChip leaves the chip leg out: no restart; needs the ECU simulator answering 7E0 with UDS on and the unit''s cli bridge to /ws/cli)'
    Write-Host '  kline      - a K-line car through the firmware''s own paths (GitHub issue #1045, 2026-11-12): ECU sim v2 as an ISO 9141-2 car alone; the Test call with ATSP3 as its init on a unit whose own car is CAN (the bus started once for three calls, the protocol''s own request header behind the init, 800 rpm from the three byte header, a call behind 6.5 s of silence starts the bus again), std_protocol takes 3, three rows polled with it pinned and no restart of the bus between two requests, the ignition off and on under the poll, a ten second period kept alive by the poller''s one short request, the same rows with std_protocol 2 on a J1850 VPW car, and the same Test call on ISO 14230-4 (fast and 5 baud init) and SAE J1850 VPW and PWM; the chip''s memory compared before and after (nothing written). -Detect adds Detect my vehicle on the K-line car and the way back (the car''s protocol is saved in the OBD chip: one write there, one back, one more restart) (3 planned restarts, ~6 min)'
    Write-Host '  precan     - a pre-CAN car found without being asked for (2026-11-13): ECU sim v2 as an ISO 9141-2 car alone at start-up (the stored CAN protocol stays silent, the walk goes on behind CAN and finds the car on protocol 3, the rows are answered), a CAN vehicle that answers nothing standard (traffic on the CAN pins: SAE J1850 and the K-line are left alone), nobody there at all (the walk goes round with a growing gap), a J1850 VPW car that turns up in that boot (found on protocol 2), a CAN car on 250 kbit/s that says nothing until asked (ten requests of the Test route with Automate off, and found on protocol 8 when it wakes up behind a boot with nobody there: the chip''s own requests, which the unit''s own CAN node acknowledges, do not name the bus), and the unit''s own CAN car again; the chip''s memory compared before and after (nothing written). -Detect adds a car never seen (a J1850 VPW one, found and stored at start-up by a detection nobody asked for), Detect my vehicle on an ISO 14230-4 car and the way back (the car''s protocol is saved in the OBD chip: three writes, three more restarts) (3 planned restarts and 6 power-ons, ~10 min: the boots in which the unit looks for the car are cuts of the bench supply since 2026-12-10)'
    Write-Host '  vpnpause   - the VPN pauses on networks marked Pause VPN (issue #976): the bench AP marked / unmarked, away on the dongle AP, home again; wg-bench on the Pi, the console for the away leg (~12 min)'
    Write-Host '  vpnroutes  - the split tunnel (issue #975): a request to a routed network leaves through wg-bench on the Pi, one to any other address through the station, judged at the receiver by the source address (~6 min)'
    Write-Host '  wgcycle    - WireGuard torn down while MQTT runs through it, N times (the beta.5 vpn_state crashes, 2026-11-02): wg-bench on the Pi, the broker at its tunnel address, a station trial to a network that does not exist drops the uplink each cycle; connects grows, MQTT returns, no reboot (~30 s per cycle, 10 cycles)'
    Write-Host '  tspublic   - Tailscale on Betty: six DUT-initiated subnet requests over pure relay through rekey (direct UDP blocked), no false direct endpoint, a second peer that opens its session itself and takes five requests to its OWN address, both peers away 200 s until every session key expired and the request to the peer''s own address again (2026-11-09), direct DISCO/ICMP/HTTP recovery, PSRAM stacks, flat RAM, zero errors/faults, exact settings restoration and scoped teardown (~15 min; needs betty and the DUT on the Pi''s internet path). Optional component stop-dial (2026-11-13): the same fixture, then Tailscale stopped while its relay misbehaves: the DUT''s TCP/443 reset and its new dials dropped on the Pi, a Wi-Fi trial takes the uplink away during the relay''s retry (nothing crashes in the 40 s behind it), then the uplink taken away twice with the relay up, then the control connection reset twice with the relay up (a stop that finds the relay connected: the relay task closes its own connection and says how much stack it never used, PSRAM and internal RAM flat over those stops). Judged from the console capture: the client is never destroyed, and no task of a new client started, while a task of the old one still runs; a stop that misses its 30 s deadline is counted and must keep the client; prints TS DERP STOP PASS (~15 min)'
    Write-Host '  tlschain   - An HTTPS chain ending in a cross-signed root (Cloudflare under GTS Root R4 as signed by GlobalSign Root CA, 2026-11-03) accepted by the built-in certificate bundle: the HA webhook pointed at such a host must get an HTTP answer, never a transport error; restored afterwards (~40 s; needs internet for the DUT)'
    Write-Host '  tlsbyip    - HTTPS to an address by IP (2026-11-14, a Home Assistant on SSL): the webhook at https://<the Pi''s address>:8444 with a certificate that names a host only delivers (the chain verified through a certificate set, the name not compared) and no esp-tls warning comes with the pushes; the quieting holds across a wildcard log level and the tag can still be raised by name; restored afterwards (~3 min, 2 planned restarts; the receiver on rpi001 over ssh)'
    Write-Host '  keepopen   - A connection that stays open between two pushes (2026-12-16, GitHub issue 1042: a push every second over https arrived every 3 s): the Home Assistant webhook every second over http and https on one connection, two data destinations beside it, and everything a server or the network can do to that connection (closed when idle, Connection: close, a request taken and dropped, a late answer, a connection the network forgets, 12 s without a way through, a changed address or certificate set): no push lost, none sent twice but where no bench could tell; switched off it is as before (prints KEEP OPEN PASS, ~25 min, planned restarts)'
    Write-Host '  pushfail   - A push to Home Assistant that fails says WHY, per address (2026-11-22, a field report whose unit said "failed" and esp_err=ESP_ERR_HTTP_CONNECT while the far end closed the TLS handshake): one far end on the Pi per way a push can be turned away (a name that does not exist, a port nothing listens on, an address nobody has, a close after the hello, an alert, plain http on an https address, a certificate under an unknown root, one for another name, a server that never answers, a 400, a 404, a 502); GET /api/webhook carries the reason word and the code per failed address, the cycle''s W line names them, two addresses give two entries and the unit''s own page in Chrome says both in plain words; restored afterwards (~9 min, 2 planned restarts; the far ends on rpi001 over ssh, Chrome on the PC)'
    Write-Host '  tlsout     - Outgoing TLS (2026-12-08, the EU cybersecurity list''s C6): the unit''s hello offers no cipher suite with static RSA key exchange and no protocol below TLS 1.2, a server that takes static RSA only is refused, a server that asks for a second handshake gets none; a certificate''s dates are checked with the clock set (cert_expired, cert_future) and, with the clock manager off for the legs, not judged except for a certificate that ran out before the firmware was built (GET /api/certs dates.judged / dates.floor, one W line a boot); the name and the root are checked either way, the MQTT broker''s log line and the update check''s result name the reason, and a broker with a good certificate connects without a clock; a certificate set whose CA cannot be read refuses its servers (never the built-in bundle in its place), a broker under no root of the bundle is named as such, and the unit''s own update server passes through the built-in bundle with and without a clock; restored afterwards (~5 min, 4 planned restarts; the far ends on rpi001 over ssh, with python3, cryptography and pyOpenSSL)'
    Write-Host '  rulepost   - A rule''s http.post, plain and over https, on the event manager''s workers (GitHub issue #1067, 2026-11-16): two rules on mqtt.rx fired by one message each from the Pi''s broker; the plain post reaches a receiver on the Pi with the rendered body, the https posts (an ECDSA chain and an RSA chain) get the server''s answer, two at once put a handshake on each worker, the unit does not restart and each worker keeps 4 KB of stack; restored afterwards (~3 min, 2 planned restarts; needs internet for the DUT, the receiver on rpi001 over ssh)'
    Write-Host '  pushreply  - Settings in the reply to a push (2026-11-14): a stand-in for Home Assistant on the Pi answers the DUT''s pushes with webhook settings; taken and reported as the new revision, the same again without a flash write, refused when not JSON, too long, a bad field, pinned, or from a server a registration would not be taken from (plain http or https by IP to a public address); the revision gone after a change through the settings route; restored afterwards (~7 min, 3 planned restarts; -Untrusted adds the station''s network marked untrusted, the DUT''s USB-C on this PC, 3 more restarts)'
    Write-Host '  habackfill - Store and forward (2026-11-06): a drive recorded on the SD card as JSON lines reaches the bench Home Assistant''s long-term statistics once the pushes return, through the export route and its cursor; the Catch up history button, nothing imported twice, the sleep countdown pushed out while the log is read (the supply at 12.5 V), everything restored (~12 min, 2 planned restarts; needs the bench HA on rpi001, the simulator answering 010C, internal/bench_ha_credentials.json; -DriveArgs ''--integration <folder>'' runs it on a copy of the integration under test, which the bench HA''s own copy of 2026-11-06 needs: it drops the pull at the return)'
    Write-Host '  hadrive    - A drive in real time, start to finish (2026-11-22, the users'' reports of holes after a drive): at home on the bench AP, the AP off for the drive while ECU sim v2 plays a drive profile, home again, the integration''s pull, the follow-up past the hour; then every value set in the simulator against what the WiCAN recorded against what Home Assistant holds (hourly statistics, states), per parameter and per period, with a chart per parameter in report.html; -DriveArgs takes the bench''s own arguments (drive length, trips, a park with the supply down, the settle, Home Assistant''s unit system); prints HA DRIVE PASS (the default: 3 min at home, 20 min away, then up to an hour for the hour to end; 2 planned restarts; needs the P4 bench AP, ECU sim v2, the fresh Home Assistant on rpi001)'
    Write-Host '  hasleep    - Home Assistant and the sleep requests (2026-12-01, Ali: Home Assistant keeps the device awake, puts it to sleep, puts it to sleep with a wake time, and knows that it goes to sleep): on a real Home Assistant on rpi001 and the bench unit, the integration''s Keep awake switch holds a 15 min lease on the device, the unit under the sleep voltage stays awake under it and Home Assistant says countdown; switched off, the unit sleeps within seconds and Home Assistant says asleep and not connected within seconds of that, with one info line and nothing at warning or error; the wake; wican.sleep with a wake time at 14 V comes back as timer_wake; the Sleep now button at 14 V is refused in plain words; a keep-awake asked for while the unit sleeps is set after its first push (needs: the ECU sim v2 supply, a Home Assistant on rpi001, -DriveArgs ''--integration <folder>'' for the integration under test; prints HA SLEEP PASS; ~6 min, two planned restarts and three wakes)'
    Write-Host '  hapassword - Home Assistant and a device with its admin password on (issue #1106, 2026-11-29): the bench switches the password on, adds the device to the Home Assistant on rpi001 (the config flow asks for the password, a wrong one is refused, the right one is exchanged for an app token: the entry keeps the token and no password), the probe finds firmware 6, the webhook registers, the Catch up history button imports a seeded hour exactly; then the token is revoked on the device: ONE re-authentication flow, the capabilities kept, no unreachable repair, the pushes go on, the dialog takes the password and the catch-up runs again; removing the entry gives the token back; -DriveArgs takes the bench''s arguments (--integration <folder> runs a copy of the integration under test, --ha-install bench|fresh); prints HA PASSWORD PASS (2 planned restarts, ~8 min; needs ECU sim v2 answering 010C and a Home Assistant on rpi001)'
    Write-Host '  hatls      - Home Assistant and a device with its encrypted connection (2026-12-05, item C5 of the EU cybersecurity list): on a real Home Assistant on rpi001 and the bench unit, with a real TLS handshake on both sides: adding the device keeps the SHA-256 of the unit''s certificate (the diagnostics show it) and nobody is asked; with "plain http: Redirected" on the unit a request in clear is 307, and the button, the probe, the webhook registration, the removal and a new config flow all still work, so they went over https; a fingerprint the unit never had, written into the stopped Home Assistant''s entry, opens ONE re-authentication flow that shows the kept and the shown fingerprint and raises no "unreachable" repair, Submit keeps the shown one; HTTPS switched off on the unit asks once (certificate_off), Submit drops the certificate and the entry speaks plain http; switched on again, the same certificate is kept again without a question; no E line on the unit''s console (~3 min, 4 planned restarts of the unit, the Home Assistant started twice; -DriveArgs ''--integration <folder>'' runs it on a copy of the integration under test; testing/hatls.md)'
    Write-Host '  espnleasy  - the ESPNetLink easy-setup surfaces on the DUT (2026-10-13): the usb summary on /api/status against /api/espnetlink, the sim_pin key (a no-op PUT, no restart), the UI doors in the served page, the GPS hint counting away from home (ap off on the P4 for 100 s, home again) (~6 min; needs the P4 daemon)'
    Write-Host '  espnlapn   - the carrier settings relay in the USB modes (2026-10-28): a bench APN set on the WiCAN reaches the dongle through the share pass (one planned dongle restart), a plain WiCAN restart writes nothing, the APN restored as found and the LTE back (~8 min, 3 to 4 planned WiCAN restarts, 2 dongle restarts; the dongle on the connector in a USB mode with its console on; its LTE is down while the bench APN is on it)'
    Write-Host '  garage     - the garage story with the ESPNetLink (2026-10-12): home WiFi on the P4, away on the dongle LTE with the VPN to betty, home again, flaps, a dongle reboot away, sleep/wake both ways; the data path judged at a receiver on betty by the source address of every POST; the default legs in usb_rndis with VPN variant A (~35 min; wifi_modem, variant B, g9 and g11 by hand)'
    Write-Host '  usbgps     - a USB GPS receiver is read by default (issue #978): the console switch off, the receiver read as NMEA from boot, the fix when the sky allows, gps_ in autopid and the HA push, the USB GPS receiver switch off = ignored, back on; then the USB page card, the switches and the Status row in Chrome (3 to 4 planned restarts, ~6 min)'
    Write-Host '  sdformat   - the SD card format from the API (2026-10-25): the slot as found, an unreadable card named by what it holds with a quiet log (W line, no E line), the refusals (no phrase, a wrong phrase, a mounted card), the format behind the phrase and the mount after it with a file round trip, the boot after, then the real page in Chrome; the format legs need a card WiCAN cannot read in the slot and the switch -SdFormat (it erases the card), PARTIAL otherwise (0 to 1 planned restart, ~3 min)'
    Write-Host '  obdfw      - the OBD chip firmware update (issue #1023, 2026-10-28; no forced rewrite since 2026-11-01): the packaged image and the current list on /api/obd_chip, the console command, force refused (400, the console), a POST on a chip at the packaged version = nothing to do, the same image and an older image from a file = nothing to do, the .22 image uploaded as V2.3.99.txt written (the version is the file name: the chip on .22, fw.outdated), a restart whose start-up update leaves the .22 chip alone, the packaged update lifting it (3557 records, the fresh bring-up, the version), a file stream cut by a restart recovered by the next boot (the chip answers at 115200 in download mode), and a sleep test typed mid-stream that waits for the update (3 planned restarts + 1 sleep/wake, ~8 min; -SkipSleep drops the sleep leg)'
    Write-Host '  logburst   - the data logger under a burst of CAN frames right after a restart (2026-12-03): 8 rounds of a planned restart and three bursts of 20000 frames from the console (`logger frametest`); every burst is queued, the unit stays on its boot, nothing is dropped, and the round''s files hold all 60000 frames once and in the order they were queued (6.0.0-beta.15 to beta.17 restarted in about half of such boots: a cache line written to the PSRAM chip while the other core used it). No car, no simulator, no PCAN. Ten planned restarts; the settings and the files go back. Prints LOG BURST PASS, ~4 min. Needs the DUT on the bench AP through rpi001 and an SD card in the slot'
    Write-Host '  logsleep   - the data logger and a sleep (issue #1128, 2026-12-10): the unit does not log while it sleeps. Rules write 14 rows a second (asleep they no longer fire: none has `asleep`, see sleeprules); a sleep by request and one by voltage: the row a rule writes at sleeping is on the card with every row before it when the unit goes down, NO row is stamped inside the sleep (not the one of wake_pending either), nothing is dropped, no marker, and the rows go on after the wake; with the queue of 2048 rows full awake (filled behind the logger''s gate) a restart comes back with the count of the boot before on /api/logger (dropped_last_boot) and in the log, and the file holds ONE row logger.dropped with the number of rows missing in front of the first row kept, as large as the hole is long (needs: the ECU sim v2 supply, an SD card in the slot; five planned restarts, two of them wakes; the settings, the files and the supply back as found; prints LOG SLEEP GAP PASS; ~13 min; -DriveArgs ''--only L2,L3'' picks legs)'
    Write-Host '  logrestart: the last log lines before a planned restart (2026-12-10): the log manager only queues a line and a task of low priority writes it, so a restart that came at once took the queue with it; restart_tracker_restart() now has the log written first (log_manager_flush(), 250 ms at the most). Two restarts by request and three sleeps by request with a wake time: after each one the lines of the boot before, in the log ring, hold `restarting: <reason>/<source>`, and for a wake the sleep manager''s `waking by reboot (...)` in front of it (no setting changes, no supply moves; five planned restarts, three of them wakes; prints LOG RESTART PASS; ~4 min; -DriveArgs ''--wakes 5'')'
    Write-Host '  sleepclock - the system clock across the first nap of a boot (issue #1127, 2026-12-10): the wall clock against the uptime, read before a sleep by request and again inside it (the wake''s restart record), has not moved, and the step the boot after the wake takes from the RTC chip is the chip''s own lag, back (the oscillator''s error would be a step forward); the stage begins with a sleep of its own, so that the boot under test starts as a wake does (a warm restart has next to no error to show), then the unit is awake for 10 minutes (the error that was there grew with the uptime: 5.3 s after 8 minutes); no setting changes, two planned restarts (two wakes); prints SLEEP CLOCK PASS; about 13 min; -DriveArgs ''--min-uptime 900'''
    Write-Host '  sleepalert - the battery alerts (2026-12-10, Ali): "Warn me when the battery is low" and the battery protection''s notice, to MQTT and Home Assistant (the bench''s stand-in on the Pi). Awake: one message a minute under the level, once per fall, the push within seconds. Asleep: a short wake that sends and sleeps again within 45 s; under the floor one wake, then silence; a wake that cannot deliver lasts the limit and the warning goes out one gap later with the reading and the time of when it happened; with the switch off no wake, the note written all the same. No car. About 45 minutes; the settings and the supply go back. -DriveArgs "--only A,BC,D,E". testing/sleepalert.md'
    Write-Host '  sleeprules - rules while the unit sleeps (2026-12-10, Ali): a rule runs asleep only with its switch (`asleep`), and wakes the car only with the second (`wake_car`); the PUT refuses what makes no sense. Asleep a logger rule writes a row a minute without a wake; a rule that sends wakes the unit at once for the first of a sleep, then once per gap, the newest firing only; under the floor no wake but the one of a rule on `battery.protect`; a rule that may wake the car gets a wake in which the OBD chip answers (ATRV: no car needed), none under `car_wake_mv`. About 40 minutes; the settings, the files and the supply go back. -DriveArgs "--only S23,S4". testing/sleeprules.md'
    Write-Host '  logdbfile  - the data logger and a database file that is not its own (2026-12-03, the EN 18031 list''s item G2): the logger''s own file is gone on in (200 frames, the writer parked and started, 200 more, the same file holds the 400), and four files uploaded as the newest of the CAN stream are set aside as <name>.corrupt, byte for byte as they came, with the fault logger_file_corrupt, the 200 frames in a file of the logger''s own and no row written by the file''s own SQL: one with a trigger, one whose trigger calls an SQL function of the SQLite port, one with a view in a table''s place, one that asks for the write-ahead log; the rows of the first two are copied into a file of the old name (up to 6.0.0-beta.17 the trigger ran with every frame, the function was callable, and the view stopped the stream). Last, a file written by 6.0.0-beta.17 (a fixture) is gone on in: the guard on the schema''s wording. No car, no simulator, no PCAN. Two planned restarts; the settings, the files and the fault go back. Prints LOG DBFILE PASS, ~3 min. Needs the DUT on the bench AP through rpi001, an SD card in the slot and a valid clock on the unit'
    Write-Host '  chipprompt - the OBD chip firmware prompt of Quick Setup''s vehicle step (2026-11-08): the chip put on V2.3.22 (the image under a higher file name), the step in Chrome through the bench''s own tunnel: the popup with both versions and one button, Detect disabled, Update and continue, the progress popup with the records written while the API sees the stream, Done, the chip on the packaged version; then the closed-popup banner leg with Update now (two chip writes, ~4 min; node + Playwright + Chrome on this PC)'
    Write-Host '  chipguard  - the OBD chip''s firmware update, guarded (2026-11-21, GitHub issue #1075): the chip put on V2.3.22, a planned restart (fw.power_on false, POST /api/obd_chip/update {} refused with 409 and power_cycle, nothing written), the supply off for a minute and on again (a power-on reset, fw.power_on true), then the page''s request: 202, a second one 409, AutoPID paused for the whole job with no failed poll, a test request and a wire probe in the middle refused, the chip back on the packaged version; the log ring in order (the pause, the warm start and the closed protocol, the write, the bring-up, the resume), no reset pulse, no fault, no E line (two chip writes, ~4 min; from this PC: the tunnel, the simulator''s supply); CHIP GUARD PASS'
    Write-Host '  carname    - the car''s name in the header (2026-11-10): the page in Chrome through the bench''s own tunnel shows the current car''s stored name in the pill and on the tab; a rename from the popover sends nothing until Submit, then one rename and one planned restart; the name goes back the same way (two planned restarts, ~1.5 min); CAR NAME PASS'
    Write-Host '  logexport  - the export route and a card with many log files (2026-12-15, a user''s Store and forward that stopped after a few days): 80 parameter log files are uploaded beside the logger''s own, then the export is walked from the start and from a kept cursor: every file on the card is served in the order of the names, every seeded row exactly once, the walk ends in the file being written and the next pull gets the rows written since; the same after the oldest files were removed and newer ones took their places in the folder; /api/logger export{} counts the files and keeps the last requests (until 6.0.0-beta.18 a request listed the first 64 files of the folder: the file being written was not among them, and the pull answered "no rows, nothing more" for ever); no car; two planned restarts, the settings and the files back as found (~4 min); LOG EXPORT PASS'
    Write-Host '  lognames   - the data logger''s name table (issue #1107, 2026-11-29): 400 new names are all held and written (the report: 351 parameters, 256 logged, 118 dropped without a word), names up to the cap of 2304 and 50 beyond (exactly 50 refused and counted on /api/logger, one W line with the first name, the fault logger_names_full), a plain restart frees the names while 5 records queued behind the paused gate keep theirs; the names come from the console (logger names), no car; three planned restarts, the settings, the files and the fault list back as found (~4 min); LOG NAMES PASS'
    Write-Host '  canfilters - the CAN filters of Automate (2026-11-14): frames from the PCAN on the unit''s bus; a table of filters alone across a restart (a frame whose first byte looks like a length arrives whole), Test for a filter (the frame, a multiplexed message, an ID nobody sends, the refusals), a standard PID beside the windows, the unit''s own page in Chrome (the list, Add CAN filter, Test, Apply, a filter added on Vehicle Specific; since 2026-12-11 Class, Min and Max of a parameter: a reading above Max is dropped, a standard PID is set to its limit), the two switches (each rests its own tab''s filters); the tables and the settings go back; four planned restarts; prints CAN FILTERS PASS'
    Write-Host '  tablechange - a reading asked from the tables before is not stored once the tables were replaced (2026-12-11): 20 rounds from a table with one standard PID that reads its limit to a table with one CAN filter nobody sends (the filter''s parameter stays empty), 10 rounds to the same table with the PID switched off (it stays empty), 10 rounds to the same table without the limit (the old limit never shows again), the unit''s own count of dropped readings (stats.late_readings); the tables and the settings go back; prints TABLE CHANGE PASS'
    Write-Host '  destnets   - the networks a sender is active on (2026-11-08): one HTTP destination and the Home Assistant webhook restricted to another network wait (on_network false, the laps counted as network skips, nothing at the Pi''s receiver, the ring''s line), restricted to the station''s own network they deliver; five planned restarts, the settings back as found (~5 min; the receiver on rpi001 over ssh)'
    Write-Host '  destrules  - data destinations: when to send (2026-12-14): four HTTP rows at once (no rule, only while the car answers, only when a value changed, both) against the Pi''s receiver while the simulator answers, one value moves, it goes silent and answers again: the row without rules keeps sending, the car rule stops within 30 s of the last answer and resumes, the change rule sends one message per change, the laps counted as skips, never failures, Test never held back; two planned restarts, the simulator and the settings back as found (~5 min; the receiver on rpi001 over ssh, ECU sim v2 on its USB link)'
    Write-Host '  imushake   - the motion sensor against a motor that shakes the unit on command (2026-12-15): the IMU shaker (a XIAO ESP32-S3 with an LRA motor fixed to the unit''s case, on its own USB port) plays and keeps a record; quiet (no event), coupling (the unit''s own accelerometer sees a buzz), single knocks (one imu.bump each, none lost, none doubled, no imu.motion), a burst (the 500 ms gate), five effects of different strength (a note), 20 s of vibration (bumps, throttled, none behind it; imu.motion active, held while it lasts, stationary after stationary_s when the unit reports sustained motion, a must with --expect-motion), then the gate over the whole run, no restart, no E line; -DriveArgs takes the bench''s own arguments (--threshold, --stationary, --drive-as rumble, --expect-motion, --skip-drive, --full for the WoM off leg); prints IMU SHAKE PASS (2 to 4 min, two planned restarts, the settings back as found; the shaker alone, no unit: python tools\testbench\imu\imu_shaker_check.py). No PASS on a unit yet (the first run, 2026-12-15, failed with the motor''s mount rattling). See testing/imushake.md'
    Write-Host '  imulive    - the motion sensor''s live data on a unit that lies still (2026-12-16): off as shipped (no gyro in /api/imu, the gyro without power, /ws/imu silent), then 50 and 200 samples a second: what a client gets is what the unit counted, 1 g and no rotation at rest in both ranges, two clients, level measured, kept over a restart and forgotten; prints IMU LIVE PASS (~4 min, three planned restarts, the settings back as found). See testing/imulive.md'
    Write-Host '  bleimu     - the same live data over Bluetooth (2026-12-16): the characteristic FFF9 there only with live data on, 50 and 200 samples a second counted against the unit, the setup through FFFA; prints BLE IMU PASS (runs on the Pi, UB500 + bleak; two planned restarts). See testing/bleimu.md'
    Write-Host '  canselftest - the CAN self-test and the chip diagnostics (issue #1023, 2026-10-28): the OBD chip asks 010C and the ESP32 answers as ECU 7EF over the shared bus, PASS with the simulator broadcast as found and flipped, the chip configuration report, the wire tools on a healthy chip, the cached version on /api/obd_chip, and with obd_chip_manager/obd_fw/V2.3.22.txt in the components tree the chip written to V2.3.22 (the image uploaded as V2.3.99.txt) and lifted back by the packaged update, force refused (fw.outdated, the warning a chip left on .22 gets), then with AutoPID polling the simulator car a self-test and the proof that polling, the CAN node and the chip carry on as before, the chip without echo (0 to 2 planned DUT restarts: AutoPID switched on for that leg when it is off and put back; 1 to 2 simulator restarts, ~6 min)'
    Write-Host '  attpstore  - the OBD chip''s protocol store (issue #1023, 2026-11-01): the chip memorises every protocol switch a request answers on into its EEPROM-backed store, RAM-only ATTP or not, and the Audi MEB profile flipped it seven times per poll cycle; the driver now sends ATM0 at the bring-up and ahead of every switch on the request path. The store read back through an ATZ: as found after a test-a-PID switch with an answer (the engine), after a planned restart and an app-path switch (the bring-up''s ATM0), the app''s ATZ answered as a warm start with the ATM0 hidden behind it (one prompt, nothing shifted, a second sooner) and the app path''s own switch after its ATZ no longer writing (the canary) (1 planned restart; the simulator flipped between 11-bit and 29-bit ids, 2 to 6 simulator restarts, ~3 min; on an image without the fix the two legs read the other protocol: the reproduction)'
    Write-Host '  obdbringup - the OBD chip''s bring-up (2026-11-02, Ali): the warm start (chip_soft_reset sends ATWS instead of ATZ: the MIC3624''s ATZ answer began with junk bytes in 5 of 16 probes and a NUL among them made every third software restart log "soft reset not confirmed" and pay a reset pulse plus 1.5 s; ATWS answers clean in 40 ms) and the PP 0F guard (the bring-up reads ATPPS and writes PP 0F back only when it is not 95 or off: STSLCS does not report it). N planned restarts each read "chip awake; warm start (ATWS)", "started ... memory off", no "not confirmed", the bring-up under 1.5 s, ATDPN back on the stored protocol; then ATPP 0F OFF through the wire probe, a restart that logs the restore and reads 0F:95 N with pp_restores 1, and one more restart with the guard quiet; then, since 2026-11-11, AutoPID on (switched on for the leg) and 4 restarts in which the start-up chip firmware check has the chip before AutoPID''s first request (the ring reads "chip reports:", the bring-up under 1.5 s; it used to wait behind AutoPID''s first contact, 3.6 to 4.6 s) (11 planned restarts, 3 EEPROM writes of PP 0F, ~5 min; --skip-pp drops the fault leg, --skip-order the last one)'
    Write-Host '  sleepword  - the OBD chip''s sleep word and the PPSW repair (2026-11-07, Ali, after the sleep-path review against 4.52p): obd_chip_sleep(true) sends STSLEEP0 (the documented ST sleep command, what 4.x sent at every sleep entry and re-sleep) and pulls the PowerEn pin behind it, the nap re-sleep resets the chip by command before the word (since 2026-11-12; a reset pulse and 1.5 s until then), and the bring-up''s VTPPSW10 is acknowledged, settled 600 ms and read back as 10 before the reset (an ATZ since 2026-11-12). A healthy `sleep test` on the console must log "chip asleep by command" before "components down", zero re-sleeps and a power_wake; then VTPPSW2F through the wire probe (the pin cannot sleep the chip: a rising edge wakes, nothing sleeps; the digits are x = wake, y = sleep, 0F is a LOW-level WAKE and FF is refused), STSLEEP0 over the probe answered OK with a prompt and an ATI 3 s later unanswered (the command sleep holds while the device is awake), then `sleep test`: zero re-sleeps (the command sleep holds through the naps), the timed wake instead of the recovery reboot, the boot''s "PPSW is 2F, setting to 10" and "PPSW reads 10 after the write", VTPPSWS 10 after (2 planned wakes, 2 EEPROM writes of the PPSW cell, ~2.5 min; --skip-ppsw drops the stand-in; the bench holds COM254 itself: no console tail; on an image before 2026-11-07 the stand-in reads six re-sleeps, an E line and internal_recovery: the reproduction)'
    Write-Host '  chipwake   - ISSUE 1023, THE DEVICE KILLER (2026-11-12): the OBD chip is never reset inside one of its own boots, and a chip that answers gets no reset pulse at all (the reset line is for a chip that does not answer: reset.pulses and reset.refused must read 0). The chip tidies its store in the first boot behind every 264 store writes and a reset inside that tidying destroys the store; until this fix every wake pulsed the reset 300 ms behind the sleep pin, right there. Legs: as found (an image without the guard is not put through a wake), a real sleep and wake (`sleep test` on the console: READY settled as ready 600..1600 ms behind the sleep pin, no reset pulse, the warm start), then, only behind a clean first leg, the same wake with the chip''s store filled first (276 protocol changes with the memory function on, over /ws/obd): the wake must show the chip''s tidying boot, no reset pulse, the chip ready and its configuration report as found. CHIP WAKE PASS; ~3 min, 2 planned wakes; -SkipTidy drops the store leg'
    Write-Host '  sleeptrig  - the OBD chip''s own sleep triggers, switched off: the stored thresholds have no effect (2026-11-07, Ali, before they are dropped from the provisioning): STSLCS reads the four controls OFF; the PSU at 12.5 V (under the stored <13.20 V sleep threshold) for 170 s with the chip awake, its own ATRV under the threshold throughout, ATI answers after; VTPPSW2F (the pin cannot wake the chip) + STSLEEP0 at 13.0 V, ATI silent, the PSU at 14.0 V (over the stored >13.50 V wake threshold) 30 s, ATI silent twice, a planned restart wakes the chip and repairs PPSW; -UartSilence adds 25 min of UART silence (over the stored 1200 s) with ATI answering after; -ProvisionLeg adds the provisioning after the change (obd_chip wake_voltage_mv 13000 and back: two reboots, no provisioning, STSLCS as found; STSLVL on, off over the probe then a restart: "provisioning sleep config: a control is on", the four controls OFF again, the stored thresholds untouched); STSLCS line for line as found at the end (1 planned restart, 2 EEPROM writes of the PPSW cell, ~6 min; ~31 with the UART leg; +3 restarts and ~5 writes with the provisioning leg; needs the ECU sim v2 supply)'
    Write-Host '  connections - the Connections page bridges and their jacks (2026-10-29, the field report of 2026-10-28): a bridge and its new TCP server in one submit, the server taken away under the bridge (one W line, no fault, the reason on /api/bridges, the list still saves: before the fix "unknown endpoint" refused every save and a boot_errors fault latched at every start), then the real page in Chrome: nothing staged on open, the stranded row with the missing server named and removable, a new connection made from the card (5 to 6 planned restarts, ~5 min)'
    Write-Host '  cargps     - the car''s own GPS as a position source (2026-12-11, components pull requests 19 and 20): frames from the PCAN on the unit''s bus carry a position, two CAN filters of the table read them as GPS_LAT, GPS_LON and the four optional values; GET /api/gps answers "source":"car" with the place while the car stands first in gps_sources, the gps_ values are published, the unit''s own page in Chrome (the GPS card with the order rows, staged and not sent, the Status row naming the car), the position follows the frame, a latitude out of range and 0/0 make no fix and the last one ends after 60 s, usb,link never serves the car, the default order puts a live USB fix before the car and serves the car when nothing stands before it, a list the unit cannot read is refused with its sentence (needs: the PCAN on the unit''s bus, ECU sim v2 as the car; prints CAR GPS PASS; ~3 min, three or four planned restarts, the tables and the settings put back). See testing/cargps.md'
    Write-Host '  dtcdb      - DTC databases read where they are stored (2026-12-11, components pull request 22): a database of 10,000 codes in flash and on the SD card; the list, 20 codes looked up in one request and a search of the whole file, each with its time; a code prefix and its pages; one name stored in the other place; the scan report''s descriptions and what ten polls of it cost the flash worker; the eight places; what is refused; files on the card nobody stored through the route (no database, 3 MB, a name in two spellings); dtc_desc() in a script and its loop stopped at max_runtime_ms (needs: ECU sim v2 as the car, an SD card in the unit; prints DTC DB STORE PASS; ~5 min, two planned restarts, its own databases removed, the settings and the simulator''s codes put back). See testing/dtcdb.md'
    Write-Host '  grouprules - a group held by a rule, and the car''s-bus filters read by the CAN interface (2026-12-11, after components pull request 21): the rule of GitHub issue 1048 on a CAN filter''s value (hold_s, fresh_s): the group on while the car says so, let go when the value gets old, on again when the same value comes back, off and on with the value, switched on again after new tables; then filters_via_can (GitHub issue 1109): with every group off the unit asks the car nothing for 80 s (no periodic fault code scan), ONE frame reaches the filter and its rule starts the polling, ten frames sent once each all arrive, and with Automate off nothing is fed (needs: the PCAN on the unit''s bus, ECU sim v2 as the car; prints GROUP RULES PASS; ~4 min, four planned restarts, the tables and the settings put back). See testing/grouprules.md'
    Write-Host '  usbdetach  - a warm restart in the USB device role drops off the bus first (2026-10-17): the DUT cabled to this PC as a USB NCM device (one planned restart when it was host), warm restarts with the link up: gone from the PC within 5 s of each request (2.2 to 2.4 s measured), back, the link answers, software resets only; the internal heap before and after; the DUT stays in the device role (restore: python tools\testbench\usb\usb_detach_bench.py --only d4 --restore-host, a PSU power cycle inside) (~6 min)'
    Write-Host '  abrp       - the ABRP rows against the real Iternio API (2026-10-13): the key checked from the PC, host routes on the Pi for the run, the key as a query parameter / as the Authorization header / a wrong key, the counters over the window, the Test button, get_telemetry as the witness with a user token in internal/abrp_credentials.json (PARTIAL without one: the 401 refusals only), restore (2 planned restarts, ~5 min)'
    Write-Host '  backup     - the configuration backup that carries everything (issue #979): the file plain / redacted / encrypted after the key, the fs deny list, the round trips from a file and from the copy on the flash, the refusals, the sweep (8 planned restarts, ~7 min)'
    Write-Host '  fwupdate   - firmware updates pulled from a manifest (2026-10-18): rpi001 serves a release list and patched copies of the current build over HTTPS with the bench CA; up to date + the ETag, an update offered and its notes, the install through the pipe and the verify milestone, a wrong sha256, a foreign image (list and upload), the layout verdicts (wipe with the backup step, serial, unknown), channel visibility, stepping and yanked releases, the rollback after three crashes typed over /ws/cli, the legacy push back, mutual exclusion with an upload, https only (13 planned restarts, 3 crashes on purpose, about 10.5 min; needs the plain build and the build that trusts the bench key (.\build.ps1 -BenchKey), the DUT runs the plain one)'
    Write-Host '  release    - THE RELEASE TEST (2026-10-21, internal/TASK_release_test.md): the fast pre-release gate on the exact release image. Flashes the build''s flash set over the console port, then 14 budgeted steps: boot health, UI and API, a settings round trip, OBD (autopid values, ELM over ws_obd), CAN frames, MQTT, the HA webhook sta_ip bench (the PSRAM-stack canary), the updater''s check, an OTA upload of the same image, the writers, BLE, the OBD chip''s wake (issue 1023: a real sleep and wake, no reset pulse inside the chip''s own boot), the closing stack/heap/faults/E-line audit with the chip''s store and the restore; writes test-reports\release\<image sha256>.json, which release.py reads before it publishes (3 planned restarts, cap 15 min, ~9 min; the simulator on the bus)'
    Write-Host '  espnlota   - the ESPNetLink dongle updated through the WiCAN PRO (2026-10-19): rpi001 serves the dongle release list and patched copies of the dongle build; the row and its notes, the install over USB (download to PSRAM, the checks, the push, the dongle restart, the new version read back), the explicit downgrade, a wrong sha256 and the WiCAN image listed for the dongle (nothing pushed), no_memory, the restore; --unplug cuts the USB link mid-push over /ws/cli (1 planned WiCAN restart for the settings, the dongle restarts 3 to 5 times, ~12 min; the dongle on the connector in usb_rndis mode, the DUT on this build)'
    Write-Host '  wwh        - OBD over UDS (ISO 27145 / SAE J1979-2): a PCAN vehicle is detected, polled, its codes read and cleared; the car switch both ways (~8 min, 7 planned restarts and 8 power-ons: a boot that is to meet a vehicle is a cut of the bench supply)'
    Write-Host '  crashnote  - the crash note, the stored crash report and the crash-loop brake, two stages: (1) the DUT is crashed on purpose over its console (abort, an invalid store twice, the interrupt watchdog); the next boot must say where: its note against the console panic text, the decoded function names, one small NVS write for a crash that is news and none for the same crash again, the report word for word after a PSU power cycle (CRASH NOTE PASS); (2) three quick crashes in a row park the device: console line, HTTP silent, supply current against sleep mode, the timed exit, the next crash parks at once, a power cycle is a fresh start (CRASH PARK PASS)'
    Write-Host '  eutruck    - end to end on an EU truck: the PCAN adapter plays WWH-OBD ECUs and a J1939 network at once; from an OBD-II car through the wizard path to the truck, the car made current on the truck bus, and back; then the tables own protocol commands on the truck bus (~9 min, 13 planned restarts and 5 power-ons)'
    Write-Host '  j1939      - the J1939 listener on native CAN: a PCAN truck is read value for value (BAM, DM1, 250k and 500k), the DUT never transmits; then exactly-N conservation up to line rate; then AutoPID on the truck (detection, PGN rows, broker, an ELM app beside them, DM1 in the DTC report); then active mode (address claim and contention, requests incl. RTS/CTS as destination, NACKs, a bus flood, ? rows, DM2 and the clear, a diagnostics hold, listen mode) (~19 min, 25 planned restarts and 1 power-on)'
    Write-Host '  all    - host + every target app + hil'
    Write-Host ''
    Write-Host 'Every kind starts with a BENCH PREFLIGHT (skip: -SkipBenchCheck): COM'
    Write-Host 'ports (CH342 = connector->PC vs host mode), Pi, DUT, fixtures. Legs'
    Write-Host 'whose physical fixture is absent SKIP instead of failing.'
    Write-Host 'manual-only (see TESTING.md): system_bench.py, ble_blast.py, socket_bench.py, obd_*_check.py, vpn_bench_target.py'
}

# ---------------------------------------------------------------- dispatch
if ($What -eq 'hil') {
    # before the preflight and before anything is built or flashed
    Write-Host "hil: NOT RUN. $script:HilRefusal." -ForegroundColor Red
    Write-Host 'RESULT: FAIL' -ForegroundColor Red
    exit 1
}
Use-IdfEnv
# ---- the bench lock: one run on the bench at a time (2026-11-23) ------------
# Two runs against the one unit spoil each other: each restarts it under the
# other, each saves "as found" what the other has staged, and each restore
# puts the other's test state back (a profile stage and a Home Assistant
# backfill bench, started by two sessions five minutes apart). A run that
# touches the bench takes the lock on the Pi (tools\testbench\lib\
# bench_lock.py) and gives it back at its end; `list`, `host` and `check`
# change nothing on the bench and take none. A lock whose run is gone (this
# process is what a later run looks for) is taken over by the next run. Work
# by hand takes the lock by hand and names its owner in WICAN_BENCH_OWNER:
# this script then runs under that lock and leaves it where it is.
$script:benchLockOwner = $null     # the owner's name when THIS run took the lock
if ($What -notin @('list', 'host', 'check')) {
    $lockOwner = if ($env:WICAN_BENCH_OWNER) { $env:WICAN_BENCH_OWNER } else { "test.ps1 $What (pid $PID on $($env:COMPUTERNAME))" }
    $lockArgs = @('take', '--owner', $lockOwner, '--what', "test.ps1 $What", '--pid', "$PID", '--ttl-min', '720', '--host', $BenchHost)
    if ($BreakBenchLock) { $lockArgs += '--break' }
    $lockSaid = & $script:BenchPy "$repo\tools\testbench\lib\bench_lock.py" @lockArgs 2>&1 | ForEach-Object { "$_" }
    $lockCode = $LASTEXITCODE
    foreach ($ln in $lockSaid) { Write-Host "bench lock: $ln" -ForegroundColor $(if ($lockCode -eq 3) { 'Red' } else { 'DarkGray' }) }
    if ($lockCode -eq 0) {
        $script:benchLockOwner = $lockOwner
    } elseif ($lockCode -eq 3) {
        Write-Host "${What}: NOT RUN. Another run holds the bench (the line above). Wait for it; -BreakBenchLock takes the bench over when that run is known to be gone." -ForegroundColor Red
        Write-Host 'RESULT: FAIL' -ForegroundColor Red
        exit 1
    } elseif ($lockCode -ne 2) {
        # 2 = held by this owner already (a lock taken by hand): nothing to take or to give back
        Write-Host 'bench lock: not taken (the Pi did not answer, or the lock tool failed); the run goes on without it' -ForegroundColor Yellow
    }
}
try {
    $benchOk = $true
    if ($What -ne 'list' -and -not $DutIp) { $DutIp = Resolve-DutIp }
    if ($What -ne 'list' -and -not $SkipBenchCheck) {
        Invoke-Stage 'bench preflight' { Invoke-BenchCheck }
        if ($script:anyFail) {
            $benchOk = $false
            Write-Host 'bench preflight FAILED - fix the bench (or -SkipBenchCheck to override)' -ForegroundColor Red
        }
    }
    if ($benchOk) { switch ($What) {
        'list'   { Show-Inventory }
        'check'  { Write-Host 'bench: preflight only - the quick bench check, no test kind ran' -ForegroundColor DarkGray }
        'host'   { Invoke-Stage "host suites$(if ($Component) { " ($Component)" })" { Invoke-HostSuites $Component } }
        'target' {
            if (-not $Component) { throw "usage: .\test.ps1 target <component>  (one of: $($targets -join ', '))" }
            Invoke-Stage "target $Component" { Invoke-TargetApp $Component }
        }
        'hil'    { Invoke-Stage 'wifi HIL suite' { Invoke-HilSuite } }
        'live'   { Invoke-LiveChecks }
        'perf'   { Invoke-PerfBattery }
        'usbeth' { Invoke-Stage 'usb-eth bench' { Invoke-UsbEthBench } }
        'stackaudit' {
            # static half: compiler frame sizes vs task stacks (local build)
            Invoke-Stage 'static stack audit (tools/stack_audit.py)' {
                # the analyzer stays in wican-fw (public tool) and walks the
                # fw build tree relative to itself
                $out = & python "$fwRepo\tools\stack_audit.py" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'stack_audit_static' $out
                if (-not ($out | Select-String -Quiet '== candidate overflows')) { throw 'stack_audit.py produced no report (build with .su files present?)' }
                $script:note = ($out | Select-String 'candidate' | Select-Object -Last 1).Line
            }
            # runtime half: live watermarks + heap floors on the DUT
            Invoke-Stage 'live stack_audit (task watermarks + heap floors)' {
                $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/system/stack_audit_test.py $DutIp"
                Save-StageLog 'live_stack_audit' $out
                if (-not ($out | Select-String -Quiet 'STACK AUDIT PASS')) { throw 'no STACK AUDIT PASS (see watermark table in the log)' }
                $script:note = ($out | Select-String 'STACK AUDIT PASS' | Select-Object -Last 1).Line
            }
        }
        'espnetlink' { Invoke-Stage 'espnetlink bench' { Invoke-EspnetlinkBench } }
        'logsinks' {
            # External log sinks (log_sinks component): TCP tail / UDP
            # collector / ws_log / SD file conservation vs the `logsinks
            # emit` known generator. Runs ON the Pi; reboots the DUT 3x,
            # restores settings.
            Invoke-Stage 'live logsinks (external log sinks conservation)' {
                $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/system/log_sinks_bench_test.py $DutIp"
                Save-StageLog 'live_logsinks' $out
                if (-not ($out | Select-String -Quiet 'LOG SINKS BENCH PASS')) { throw 'no LOG SINKS BENCH PASS (SD card in? ws_cli enabled?)' }
                $script:note = 'LOG SINKS BENCH PASS'
            }
        }
        'blesec' {
            # BLE bonding + security end-to-end. Needs BLE off the RAM cliff,
            # so it switches the DUT to WiFi-off/BLE-on, runs the pair/gate/
            # persist scenarios on the Pi's UB500, then puts the found documents
            # back. Since 2026-12-04 also the passkey rule (123456 refused), the
            # pairing guard (wrong passkeys cost a wait, the reset route) and the
            # bonds rule (a new passkey ends the stored pairings). Since 2026-12-05
            # the pairing window (ble_pairing_window_legs.py: a new phone pairs
            # only while pairing is open).
            # Reboots the DUT ~11x, about 11 min; leaves it back on WiFi. Runs on the PC.
            Invoke-Stage 'live blesec (BLE bonding + security)' {
                $py = $script:BenchPy
                $out = & $py -u "$repo\tools\testbench\ble\ble_security_test.py" --usb 192.168.82.1 --bench $BenchHost --passkey 421337 --setup 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'live_blesec' $out
                # always restore the bench even if the test threw
                & $py -u "$repo\tools\testbench\ble\ble_security_test.py" --usb 192.168.82.1 --restore 2>&1 | Out-Null
                if (-not ($out | Select-String -Quiet 'BLE SECURITY PASS')) { throw 'no BLE SECURITY PASS (UB500 present? bleak on the Pi?)' }
                $script:note = 'BLE SECURITY PASS'
            }
        }
        'blehttp' {
            # The HTTP API over BLE (ble_http): storage, settings, UDS, errors,
            # disconnect mid-upload, through the FFF3/FFF4 tunnel. Runs ON the
            # Pi (UB500 + bleak) via the ble_pi_run.py wrapper; 2 planned
            # reboots (configure + restore); the restore stage always runs.
            Invoke-Stage 'live blehttp (HTTP API over BLE incl. storage)' {
                $py = $script:BenchPy
                $out = & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_http_pi.py --dut $DutIp --stage configure 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_http_pi.py --stage ble 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_http_pi.py --stage restore 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'live_blehttp' $out
                foreach ($m in ($out | Select-String '^METRIC (\S+)=(\S+) (\S+)')) { Add-Metric $m.Matches[0].Groups[1].Value ([double]$m.Matches[0].Groups[2].Value) $m.Matches[0].Groups[3].Value }
                if (-not ($out | Select-String -Quiet 'BLE STORAGE PASS')) { throw 'no BLE STORAGE PASS (see the storage legs in the log)' }
                if (-not ($out | Select-String -Quiet '^BLE API PASS')) { throw 'no BLE API PASS (UB500 present? link gate? see the log)' }
                $script:note = 'BLE API PASS + BLE STORAGE PASS'
            }
        }
        'blej2534' {
            # J2534 PassThru over BLE (ble_j2534): HELLO/OPEN, CAN + filters,
            # ISO15765 + the reflash gate, a second tester refused, link drop
            # releases the server. Runs ON the Pi; 2 planned reboots.
            Invoke-Stage 'live blej2534 (J2534 PassThru over BLE)' {
                $py = $script:BenchPy
                $out = & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_j2534_pi.py --dut $DutIp --stage configure 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_j2534_pi.py --stage ble 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_j2534_pi.py --stage restore 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'live_blej2534' $out
                foreach ($m in ($out | Select-String '^METRIC (\S+)=(\S+) (\S+)')) { Add-Metric $m.Matches[0].Groups[1].Value ([double]$m.Matches[0].Groups[2].Value) $m.Matches[0].Groups[3].Value }
                if (-not ($out | Select-String -Quiet '^BLE J2534 PASS')) { throw 'no BLE J2534 PASS (j2534_server enabled? ECU sim on the bus? see the log)' }
                $script:note = 'BLE J2534 PASS'
            }
        }
        'blej2534dll' {
            # The J2534 driver DLL over Bluetooth (wican-j2534-driver from
            # 1.11), called like an application from THIS PC's own Bluetooth
            # adapter (2026-11-29): the unit prepared and paired the way the
            # WiCAN J2534 Configurator does it, an ISO15765 session, a close
            # and reopen, a program that leaves without PassThruClose, long
            # writes, a link that drops, and the text PassThruOpen gives for
            # each way it cannot open (Bluetooth off on the PC, a pairing
            # older than the J2534 server, no pairing). The DLL is the driver
            # repo's build, or the one WICAN_J2534_DLL names. The tunnel
            # carries the web API; this PC's Bluetooth is switched on for the
            # run and put back; four planned restarts.
            Invoke-Stage 'The J2534 driver DLL over Bluetooth from this PC' {
                $py = 'C:\Espressif\tools\python\v5.5.3\venv\Scripts\python.exe'   # has bleak and the WinRT packages (pairing, the radio)
                $dll = if ($env:WICAN_J2534_DLL) { $env:WICAN_J2534_DLL } else { Join-Path $repo '..\..\wican-j2534-driver\build\Release\wican_j2534.dll' }
                if (-not (Test-Path $dll)) { throw "no driver DLL at $dll (build the driver repo with its build.ps1, or set WICAN_J2534_DLL)" }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\ble\ble_j2534_dll_pc.py" --dut 'localhost:18081' --dll (Resolve-Path $dll).Path 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'ble_j2534_dll' $out
                    foreach ($m in ($out | Select-String '^METRIC open_ms (\S+)')) { Add-Metric 'ble_dll_open' ([double]$m.Matches[0].Groups[1].Value) 'ms' }
                    foreach ($m in ($out | Select-String '^METRIC request_to_answer_ms .*median=(\S+)')) { Add-Metric 'ble_dll_request_to_answer_median' ([double]$m.Matches[0].Groups[1].Value) 'ms' }
                    if (-not ($out | Select-String -Quiet '^BLE J2534 DLL PASS')) { throw 'no BLE J2534 DLL PASS (a Bluetooth adapter on this PC? the 32-bit Python? the ECU simulator answering 7E0? a driver from 1.11? see the log)' }
                    $script:note = 'BLE J2534 DLL PASS'
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'blecanraw' {
            # Binary CAN over BLE: the can <-raw-> ble bridge on the data pipe
            # (live bus records, 20 answered requests, a 29-bit write). Runs
            # ON the Pi; 2 planned reboots.
            Invoke-Stage 'live blecanraw (binary CAN records over BLE)' {
                $py = $script:BenchPy
                $out = & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_can_raw_pi.py --dut $DutIp --stage configure 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_can_raw_pi.py --stage ble 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_can_raw_pi.py --stage restore 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'live_blecanraw' $out
                foreach ($m in ($out | Select-String '^METRIC (\S+)=(\S+) (\S+)')) { Add-Metric $m.Matches[0].Groups[1].Value ([double]$m.Matches[0].Groups[2].Value) $m.Matches[0].Groups[3].Value }
                if (-not ($out | Select-String -Quiet '^BLE CAN RAW PASS')) { throw 'no BLE CAN RAW PASS (can_manager enabled? ECU sim on the bus? see the log)' }
                $script:note = 'BLE CAN RAW PASS'
            }
        }
        'bleoverload' {
            # The Bluetooth data pipe under overload (2026-11-18): slcan over
            # BLE with more frames on the bus than the link carries, then
            # writes from the central while the unit cannot send. The PC owns
            # the PCAN and makes the verdict, the central runs on the Pi.
            # 2 planned reboots; ECU sim v2 is made quiet and put back.
            Invoke-Stage 'bleoverload (the Bluetooth data pipe under overload)' {
                $py = $script:BenchPy
                # the console too: the Bluetooth host's glue reports a buffer
                # it could not get there and nowhere else (esp_rom_printf)
                $con = Start-ConsoleTail 'bleoverload'
                try {
                    $out = & $py -u "$repo\tools\testbench\ble\ble_overload_bench.py" --dut-ip $DutIp 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'bleoverload' $out
                    if (-not ($out | Select-String -Quiet '^BLE OVERLOAD PASS')) { throw 'no BLE OVERLOAD PASS (the PCAN on the unit''s bus? WICAN_PCAN_DUT; a run that died leaves the settings changed: ble_pi_run.py ble_overload_pi.py --stage restore)' }
                    $script:note = 'BLE OVERLOAD PASS'
                } finally {
                    Stop-ConsoleTail $con
                }
            }
        }
        'blephy' {
            # BLE 5 as settings (ble_manager v4 `phy` / `advertising`). Pi
            # side: settings + reboots, the advertising sets under btmon, a
            # 1M link check, restore. The PHY transfer legs run from THIS
            # PC's Bluetooth adapter (ble_phy_pc.py): the Pi's UB500 cannot
            # hold a 2M link with the S3, the Intel adapter can. 3 planned
            # reboots; the PC pairs once (the script provides the passkey
            # through a WinRT custom pairing ceremony).
            Invoke-Stage 'live blephy (BLE 5 PHY + advertising sets)' {
                $py = $script:BenchPy
                $pypc = 'C:\Espressif\tools\python\v5.5.3\venv\Scripts\python.exe'   # has bleak (WinRT)
                # -NoHandover: the station stays up across the link (a DUT in
                # station-only mode has no AP for the bench to fall back to when
                # the STA re-associates badly after the handover, 2026-10-31)
                $cfgArgs = @('--dut', $DutIp, '--stage', 'configure')
                if ($NoHandover) { $cfgArgs += '--no-handover' }
                $out = & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_phy_bench_pi.py @cfgArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_phy_bench_pi.py --stage adv 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $pypc -u "$repo\tools\testbench\ble\ble_phy_pc.py" --phy 1m 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_phy_bench_pi.py --stage switch 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_phy_bench_pi.py --stage adv 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $pypc -u "$repo\tools\testbench\ble\ble_phy_pc.py" --phy 2m 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_phy_bench_pi.py --stage restore 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'live_blephy' $out
                foreach ($m in ($out | Select-String '^METRIC (\S+)=(\S+) (\S+)')) { Add-Metric $m.Matches[0].Groups[1].Value ([double]$m.Matches[0].Groups[2].Value) $m.Matches[0].Groups[3].Value }
                $stagesOk = @($out | Select-String '^STAGE \w+ OK').Count -eq 5
                $legsOk = ($out | Select-String -Quiet '^PC PHY LEG 1m PASS') -and ($out | Select-String -Quiet '^PC PHY LEG 2m PASS')
                if (-not ($stagesOk -and $legsOk)) { throw 'no BLE PHY PASS (a Pi stage failed or a PC leg did not negotiate its PHY: see the log)' }
                Write-Host 'BLE PHY PASS'
                $script:note = 'BLE PHY PASS'
            }
        }
        'blethru' {
            # BLE throughput with the ECU simulator as the CENTRAL
            # (ble_central_bench over the simulator's USB network link): throughput_app
            # link tuning, notify/write/read + tunnel legs on 1M then 2M.
            # The DUT is read over WiFi before/after each link. ~10 min.
            Invoke-Stage 'live blethru (simulator central: BLE throughput)' {
                $py = $script:BenchPy
                $out = & $py -u "$repo\tools\testbench\ble\ble_sim_central_bench.py" --dut $DutIp 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'live_blethru' $out
                foreach ($m in ($out | Select-String '^METRIC (\S+)=(\S+) (\S+)')) { Add-Metric $m.Matches[0].Groups[1].Value ([double]$m.Matches[0].Groups[2].Value) $m.Matches[0].Groups[3].Value }
                if (-not ($out | Select-String -Quiet '^BLE THROUGHPUT PASS')) { throw 'no BLE THROUGHPUT PASS (simulator on USB-NCM with ble_central_bench? DUT BLE on? see the log)' }
                $script:note = 'BLE THROUGHPUT PASS'
            }
        }
        'bleram' {
            # The Bluetooth memory profile (ble_manager v5, 2026-10-31): one
            # boot per profile (off, full, lean), the internal heap read at a
            # fixed uptime twice, the Pi's UB500 scanning for the DUT's name
            # as the on-air witness, /api/ble's echo of the sizing applied,
            # the settings rules (Lean refuses the BLE 5 words, a custom scan
            # cache of 5), the found settings put back. PC-side through the
            # tunnel; 4 planned reboots, ~8 min. The knob rows (one knob at a
            # time against Full) are the bench's own --measure run.
            Invoke-Stage 'Bluetooth memory profile' {
                $py = $script:BenchPy
                $con = Start-ConsoleTail 'ble_ram'
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\ble\ble_ram_bench.py" --dut 'localhost:18081' --pi $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'ble_ram' $out
                    foreach ($m in ($out | Select-String '^METRIC (\S+)=(\S+) (\S+)')) { Add-Metric $m.Matches[0].Groups[1].Value ([double]$m.Matches[0].Groups[2].Value) $m.Matches[0].Groups[3].Value }
                    if (-not ($out | Select-String -Quiet '^BLE RAM PASS')) { throw 'no BLE RAM PASS (the DUT on the bench AP? the UB500 on the Pi? see the rows in the log)' }
                    $script:note = 'BLE RAM PASS'
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'sleep'  {
            # Sleep-mode HIL (the ECU sim v2 supply + Pi; ~20 min).
            Invoke-Stage 'sleep bench' {
                $out = & $script:BenchPy -u "$repo\tools\testbench\sleep\sleep_bench_test.py" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'sleep_bench' $out
                if (-not ($out | Select-String -Quiet 'SLEEP BENCH PASS')) { throw 'no SLEEP BENCH PASS (the ECU sim v2 supply answering? sleep enabled?)' }
            }
        }
        'sleepmatrix' {
            # Full sleep robustness matrix (~90 min; SLEEP_MATRIX.md).
            Invoke-Stage 'sleep matrix' {
                $out = & $script:BenchPy -u "$repo\tools\testbench\sleep\sleep_matrix_test.py" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'sleep_matrix' $out
                if (-not ($out | Select-String -Quiet 'SLEEP MATRIX PASS')) { throw 'no SLEEP MATRIX PASS' }
            }
        }
        'dwc2' {
            # DWC2 kill-vs-ISR race hammer (~10 min; needs the espnetlink
            # dongle on the USB host port + usb_host_manager/usb_acm_cli
            # enabled).
            Invoke-Stage 'DWC2 hammer' {
                $out = & $script:BenchPy -u "$repo\tools\testbench\usb\dwc2_hammer_test.py" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'dwc2_hammer' $out
                if (-not ($out | Select-String -Quiet 'DWC2 HAMMER PASS')) { throw 'no DWC2 HAMMER PASS (dongle plugged? host mode enabled?)' }
            }
        }
        'conserve' {
            # Counter-conservation benches (standard §7 performance-truth).
            Invoke-Stage 'CAN conservation' {
                $py = $script:BenchPy
                # the DUT and the PCAN channel on its bus are the runner's
                # (2026-11-17: the bench took the newest lease on the Pi and
                # PCAN_USBBUS1, which is the other bus when the plugs are swapped)
                $out = & $py -u "$repo\tools\testbench\can\can_conservation_test.py" --dut $DutIp --pcan $PcanChannel 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'can_conservation' $out
                if (-not ($out | Select-String -Quiet 'CAN CONSERVATION PASS')) { throw 'no CAN CONSERVATION PASS (PCAN on the DUT bus? a broadcast from the simulator on it? AutoPID the bench switches off itself)' }
            }
            Invoke-Stage 'USB-NCM conservation' {
                # needs the DUT in role=device/class=ncm (TESTING.md);
                # SKIPs when the NCM link is absent
                if (-not (Test-Connection -ComputerName 192.168.82.1 -Count 1 -Quiet -ErrorAction SilentlyContinue)) {
                    $script:note = 'SKIP (no NCM link at 192.168.82.1)'
                    Write-Host 'SKIP: DUT not in NCM device role' -ForegroundColor Yellow
                    return
                }
                $out = & $script:BenchPy -u "$repo\tools\testbench\usb\usb_ncm_conservation_test.py" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'usb_ncm_conservation' $out
                if (-not ($out | Select-String -Quiet 'USB NCM CONSERVATION PASS')) { throw 'no USB NCM CONSERVATION PASS' }
            }
            Invoke-Stage 'WiFi conservation' {
                $out = & $script:BenchPy -u "$repo\tools\testbench\wifi\wifi_conservation_test.py" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'wifi_conservation' $out
                if (-not ($out | Select-String -Quiet 'WIFI CONSERVATION PASS')) { throw 'no WIFI CONSERVATION PASS (iperf on the Pi?)' }
            }
        }
        'autobaud' {
            # CAN listen-before-talk + the autopid bus guard
            # (TASK_j1939_wwh.md phase 2, ~9 min, 21 DUT restarts). Runs on
            # the PC: the PCAN adapter on the DUT's bus is the judge (its
            # channel 1, or the one WICAN_PCAN_DUT names), the ECU
            # simulator (ECU sim v2, its REST over the USB network link) is the ACK source. The bench
            # polls the DUT's HTTP several times a second, so it gets a
            # tunnel of its own through the Pi instead of ssh + curl.
            Invoke-Stage 'CAN auto-baud + bus guard' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'can_autobaud'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\can\can_autobaud_bench.py" 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'can_autobaud' $out
                    if (-not ($out | Select-String -Quiet 'CAN AUTOBAUD PASS')) { throw 'no CAN AUTOBAUD PASS (PCAN wired? ECU sim v2 answering on its USB link? PCAN channel 1 on its DB9 J2? Red from c0_bus_healthy on: the PCAN''s two plugs may be swapped, see Troubleshooting in TESTING.md; $env:WICAN_PCAN_DUT = ''PCAN_USBBUS2'' runs the stage on channel 2)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'profilee2e' {
            # A published vehicle profile end to end (2026-10-21): the Leaf ZE1
            # profile is imported the way the web UI imports it and polled
            # against an ECU played FROM THE PROFILE on the PCAN (every reply
            # and every passive-filter frame carry bytes the bench chose); the
            # values the device publishes must be what the profile's
            # expressions mean in the legacy frame of reference the published
            # file uses. The ECU simulator stays on the bus: it ACKs the
            # actor's frames and answers the standard rows found on the DUT.
            # By hand with an unpushed profile: --profiles <checkout>\vehicle_profiles.json
            Invoke-Stage 'vehicle profile end to end' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'autopid_profile_e2e'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\autopid_profile_e2e_bench.py" '--dut' 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'autopid_profile_e2e' $out
                    if (-not ($out | Select-String -Quiet '^AUTOPID PROFILE E2E PASS')) { throw 'no AUTOPID PROFILE E2E PASS (PCAN wired? the simulator on the bus? the profile published on main?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'slcan' {
            # slcan over TCP end to end (2026-10-16, a Discord report: "SLCAN
            # works on the CAN monitor, not over python-can; the log says
            # client connected, nothing arrives"). First the trap: the slcan0
            # server on with no connection row (the client connects, the bus
            # is read, nothing arrives; the W line and /api/sockets bridge:null
            # say why). Then the bridged path: python-can on the PC through
            # the tunnel and on rpi001 straight at the DUT, slcand + SocketCAN,
            # the /ws/can monitor beside the TCP client, exactly-N with PCAN
            # as the generator, TX both ways, restore. The slcan port rides a
            # second forward of the same tunnel.
            Invoke-Stage 'slcan over TCP' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18333:${DutIp}:3333", $BenchHost)
                $con = Start-ConsoleTail 'slcan'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18333 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\can\slcan_bridge_test.py" --dut 'localhost:18081' --slcan 'localhost:18333' --dut-ip $DutIp --pi $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'slcan' $out
                    if (-not ($out | Select-String -Quiet '^SLCAN BRIDGE PASS')) { throw 'no SLCAN BRIDGE PASS (PCAN wired? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'canmax' {
            # The most frames a CAN bus can carry (2026-11-18, Ali: "we need to
            # test for max possible frames on CAN bus to see if our device can
            # handle"). The bus is kept full at each bit rate with three frame
            # shapes; the unit's counters and one slcan client on TCP 3333 must
            # account for every frame. The bench moves the unit's CAN interface
            # and ECU sim v2 to the bit rate, switches AutoPID off for the run
            # and puts everything back. The slcan port rides a second forward
            # of the tunnel, as in the slcan stage.
            Invoke-Stage 'CAN line rate' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18333:${DutIp}:3333", $BenchHost)
                $con = Start-ConsoleTail 'canmax'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18333 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\can\can_maxrate_bench.py" --dut 'localhost:18081' --slcan 'localhost:18333' --pcan $PcanChannel 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'canmax' $out
                    if (-not ($out | Select-String -Quiet '^CAN MAX RATE PASS')) { throw 'no CAN MAX RATE PASS (PCAN on the DUT bus? ECU sim v2 reachable? the bus quiet?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'mqttbatch' {
            # CAN over MQTT with a small batch on a busy bus (2026-11-18): the
            # bridge gathers a translator's output into one send, so two batches
            # of one pump pass left as ONE MQTT message with two JSON objects.
            # The bench also puts a loss on /api/bridges (`losses`): a tx
            # message the reassembler drops for its length. Four planned
            # restarts; the broker is the Pi's, the one mqtt_manager points at.
            Invoke-Stage 'CAN over MQTT, small batches' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'mqttbatch'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\can\mqtt_can_batch_bench.py" --dut 'localhost:18081' --pi $BenchHost --pcan $PcanChannel 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'mqttbatch' $out
                    if (-not ($out | Select-String -Quiet '^MQTT CAN BATCH PASS')) { throw 'no MQTT CAN BATCH PASS (PCAN on the DUT bus? mqtt_manager enabled and pointed at the Pi''s broker? mosquitto clients on the Pi?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'mqttstatus' {
            # The MQTT status topic when the unit ends its session itself
            # (2026-11-30, GitHub issue 1111): mqtt_manager_stop() sent the
            # DISCONNECT at once, a broker then throws the last will away, and
            # the retained "online" stood through a sleep and across a planned
            # restart. The bench reads the topic on the Pi's broker (the one
            # mqtt_manager points at) across a restart, a sleep entry made
            # with the simulator's supply, the wake, and a restart while the
            # broker is frozen (SIGSTOP for 7 s: the unit's bounded wait). No
            # console capture: opening the console port can reset the unit,
            # and the port dies in the naps. Four planned restarts, the
            # settings and the supply back as found.
            Invoke-Stage 'MQTT status topic at a sleep and a restart' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\sleep\mqtt_status_bench.py" --dut 'localhost:18081' --pi $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'mqttstatus' $out
                    if (-not ($out | Select-String -Quiet '^MQTT STATUS PASS')) { throw 'no MQTT STATUS PASS (mqtt_manager enabled and pointed at the Pi''s broker? the ECU sim v2 supply answering? mosquitto clients on the Pi?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'sleepapi' {
            # A client's sleep requests (2026-12-01, Ali: apps and Home
            # Assistant keep the device awake, put it to sleep, put it to
            # sleep with a wake time, and hear that it is going to sleep).
            # The bench is the client: it calls POST / DELETE
            # /api/sleep/keep_awake and POST /api/sleep/now through the
            # tunnel, moves the battery voltage with the simulator's supply,
            # reads "asleep" from the supply current and the pushes on a
            # receiver on the Pi that stands in for Home Assistant. No
            # console capture: what the unit said on its way down is read
            # from its log ring after the wake. Ten planned restarts (seven
            # of them wakes), the settings, the webhook and the supply back
            # as found. -DriveArgs carries the bench's own arguments
            # (--skip-floor, --only A,E).
            Invoke-Stage 'sleep requests of a client: keep awake, sleep now, a wake time' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081', '--pi', $BenchHost, '--pi-ip', '10.42.1.1')
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\sleep\sleep_api_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'sleepapi' $out
                    if (-not ($out | Select-String -Quiet '^SLEEP API PASS')) { throw 'no SLEEP API PASS (the ECU sim v2 supply answering? python3 on the Pi and its port 8199 free? the DUT on the bench AP? testing/sleepapi.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'flashlock' {
            # The script engine's ECU flash lock (2026-11-30): the contract of
            # meatpi-components pull request 18 (a committed run locks the
            # device, a failed one keeps the bus locked, a restart comes back
            # in recovery, release wants an acknowledgement) and the four
            # points our review fixed on top (the chip's own words pass the
            # bus lock, sleep word included; a failed flash leaves the device
            # manageable; Stop is served inside a long wait). The simulator
            # answers the script's 7E0 01 00 on the unit's bus. No console
            # capture: the test sleeps' naps kill the port. Four planned
            # restarts (the staged settings, two wakes, the restore): the
            # second wake is leg F, a sleep entry that waited for a flash
            # being written (the sleep manager's busy check, the third gate).
            Invoke-Stage 'ECU flash lock of the script engine' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081')
                    if ($SkipSleep) { $benchArgs += '--skip-sleep' }
                    $out = & $py -u "$repo\tools\testbench\obd\flash_lock_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'flashlock' $out
                    if (-not ($out | Select-String -Quiet '^FLASH LOCK PASS')) { throw 'no FLASH LOCK PASS (can_manager enabled on the unit? the simulator answering on its bus? the script engine''s routes there?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'canbusoff' {
            # The CAN transmitter after bus-off, again and again (2026-11-18): a
            # frame inside the controller at a bus-off kept its transmit slot and
            # was counted nowhere, and a node restarted right behind a
            # transmission reset the unit (interrupt watchdog). 18 real
            # bus-offs made with the PCAN; no settings changed, no restart.
            Invoke-Stage 'CAN transmitter after bus-off' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'canbusoff'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\can\can_busoff_slots_bench.py" --dut 'localhost:18081' --pcan $PcanChannel 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'canbusoff' $out
                    if (-not ($out | Select-String -Quiet '^CAN BUSOFF SLOTS PASS')) { throw 'no CAN BUSOFF SLOTS PASS (PCAN on the DUT bus? the CAN interface running at 500 kbit/s?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'logtail' {
            # The TCP log tail and a client whose link stalls (2026-11-18): the
            # sink closed a client on a send that did not finish and stood in
            # that send meanwhile. The stall client runs on the Pi (tc netem,
            # nft). Two planned restarts. The tail port rides a second forward.
            Invoke-Stage 'log tail over TCP, a client that stalls' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18515:${DutIp}:5515", $BenchHost)
                $con = Start-ConsoleTail 'logtail'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18515 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\log_tail_stall_bench.py" --dut 'localhost:18081' --tail 'localhost:18515' --dut-ip $DutIp --pi $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'logtail' $out
                    if (-not ($out | Select-String -Quiet '^LOG TAIL STALL PASS')) { throw 'no LOG TAIL STALL PASS (sudo, tc and nft on the Pi?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'firstpw' {
            # A firmware that makes the admin password mandatory (2026-12-04,
            # items A2 and A5 of the EU cybersecurity list). Needs BOTH builds:
            # .\build.ps1 (build\) and .\build.ps1 -SetupRequired (build_setup\).
            # The bench puts the build with the rules on the unit as an update,
            # runs its legs and puts the plain build back the same way; the
            # unit must be open and on the plain build at the start. Three
            # planned restarts. testing/firstpw.md
            Invoke-Stage 'the first admin password (a mandatory password)' {
                $py = $script:BenchPy
                $plain = & $py (Join-Path $repo 'tools\fw_bin.py') 'build'
                if ($LASTEXITCODE -ne 0 -or -not $plain) { throw 'no plain image in build\ (.\build.ps1)' }
                $setup = & $py (Join-Path $repo 'tools\fw_bin.py') 'build_setup'
                if ($LASTEXITCODE -ne 0 -or -not $setup) { throw 'no image with the first-use rules in build_setup\ (.\build.ps1 -SetupRequired)' }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'firstpw'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\wifi\first_password_bench.py" --dut 'localhost:18081' --dut-ip $DutIp --pi $BenchHost --image-setup $setup --image-plain $plain 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'firstpw' $out
                    if (-not ($out | Select-String -Quiet '^FIRST PASSWORD PASS')) { throw 'no FIRST PASSWORD PASS (a run that died leaves the build with the rules on the unit: python tools\testbench\wifi\first_password_bench.py ... --restore-only; testing/firstpw.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'factory' {
            # The factory default mode (2026-12-04, item A1 of the EU
            # cybersecurity list). Needs BOTH builds: .\build.ps1 (build\) and
            # .\build.ps1 -SetupRequired (build_setup\), a card in the unit (its
            # copy is the way back) and the Pi's two spare radios. The bench
            # puts the build with the rules on the unit as an update, makes a
            # FACTORY RESET, runs the mode's legs, sets the unit up and restores
            # every part from the card's copy, then puts the plain build back;
            # the unit must be open and on the plain build at the start. The
            # bench owns the serial console (it types `setup open` and `setup
            # press` there): no console tail beside it. About 12 minutes. The
            # reset erases the unit's NVS: its restart history starts anew,
            # and pairings and app tokens are gone (the traps in the note).
            # testing/factory.md
            Invoke-Stage 'the factory default mode (no radio until the passwords are set)' {
                $py = $script:BenchPy
                if (-not ($script:Port -match '^COM\d+$')) { throw 'the factory stage needs the unit''s serial console (-Port COMn)' }
                $plain = & $py (Join-Path $repo 'tools\fw_bin.py') 'build'
                if ($LASTEXITCODE -ne 0 -or -not $plain) { throw 'no plain image in build\ (.\build.ps1)' }
                $setup = & $py (Join-Path $repo 'tools\fw_bin.py') 'build_setup'
                if ($LASTEXITCODE -ne 0 -or -not $setup) { throw 'no image with the first-use rules in build_setup\ (.\build.ps1 -SetupRequired)' }
                if (-not (Test-Path $script:logDir)) { New-Item -ItemType Directory -Force $script:logDir | Out-Null }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\wifi\factory_setup_bench.py" --dut 'localhost:18081' --dut-ip $DutIp --pi $BenchHost --port $script:Port --image-setup $setup --image-plain $plain --logdir $script:logDir 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'factory' $out
                    if (-not ($out | Select-String -Quiet '^FACTORY SETUP PASS')) { throw 'no FACTORY SETUP PASS (a run that died may leave the unit reset, on the build with the rules: python tools\testbench\wifi\factory_setup_bench.py ... --restore-only with the same --logdir; testing/factory.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'fullreset' {
            # The full factory reset (2026-12-04, item F2 of the EU
            # cybersecurity list): the reset that also drops the backup key and
            # has the start behind it remove what the device wrote to the SD
            # card. THE STAGE ERASES /sd/logs, /sd/devlog AND /sd/backups ON
            # THE BENCH UNIT'S CARD (it writes what was there into the run's
            # log first) and resets the unit twice; the unit's settings and
            # files come back from the as-found document the bench downloads
            # at the start (it holds the secrets: the run's log folder, never
            # printed). Needs the plain build on the unit, a card in it, the
            # Pi's spare radio (the unit's own access point after the reset)
            # and the unit's supply for one power cut. The bench owns the
            # serial console: no console tail beside it. About 8 minutes.
            # testing/fullreset.md
            Invoke-Stage 'the full factory reset (the backup key and the SD card''s logs and copies go too)' {
                $py = $script:BenchPy
                if (-not ($script:Port -match '^COM\d+$')) { throw 'the fullreset stage needs the unit''s serial console (-Port COMn)' }
                if (-not (Test-Path $script:logDir)) { New-Item -ItemType Directory -Force $script:logDir | Out-Null }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\wifi\factory_full_bench.py" --dut 'localhost:18081' --dut-ip $DutIp --pi $BenchHost --port $script:Port --logdir $script:logDir 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'fullreset' $out
                    foreach ($m in ($out | Select-String -Pattern '^METRIC ' )) { Add-Metric 'fullreset' $m.Line }
                    if (-not ($out | Select-String -Quiet '^FULL RESET PASS')) { throw 'no FULL RESET PASS (a run that died may leave the unit reset, on its own access point: python tools\testbench\wifi\factory_full_bench.py ... --restore-only with the same --logdir; testing/fullreset.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'fwsign' {
            # Signed firmware and developer mode (2026-12-04, item D1 of the EU
            # cybersecurity list). Needs BOTH builds: .\build.ps1 (build\) and
            # .\build.ps1 -BenchKey (build_signed\: it trusts this PC's own
            # bench key, tools\fw_sign.py bench-key; no released firmware
            # does). The bench makes every file it sends from the two builds,
            # puts the bench-key build on the unit as a signed update, walks
            # the refusals, developer mode and the release list (rpi001 serves
            # one, fw_server.py on 8446), and puts the plain build back as a
            # signed upload; the unit must be on the plain build at the start.
            # The bench owns the serial console (what the firmware says about
            # an update is said before the restart): no console tail beside
            # it. About 15 minutes, nine planned restarts. testing/fwsign.md
            Invoke-Stage 'signed firmware and developer mode' {
                $py = $script:BenchPy
                if (-not ($script:Port -match '^COM\d+$')) { throw 'the fwsign stage needs the unit''s serial console (-Port COMn)' }
                $plain = & $py (Join-Path $repo 'tools\fw_bin.py') 'build'
                if ($LASTEXITCODE -ne 0 -or -not $plain) { throw 'no plain image in build\ (.\build.ps1)' }
                $signed = & $py (Join-Path $repo 'tools\fw_bin.py') 'build_signed'
                if ($LASTEXITCODE -ne 0 -or -not $signed) { throw 'no image that trusts the bench key in build_signed\ (.\build.ps1 -BenchKey)' }
                if (-not (Test-Path $script:logDir)) { New-Item -ItemType Directory -Force $script:logDir | Out-Null }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\fw_sign_bench.py" --dut 'localhost:18081' --dut-ip $DutIp --pi $BenchHost --console $script:Port --image-plain $plain --image-signed $signed --logdir $script:logDir 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'fwsign' $out
                    foreach ($m in ($out | Select-String -Pattern '^METRIC ' )) { Add-Metric 'fwsign' $m.Line }
                    if (-not ($out | Select-String -Quiet '^FW SIGN PASS')) { throw 'no FW SIGN PASS (a run that died may leave the bench-key build on the unit: python tools\testbench\system\fw_sign_bench.py ... --restore-only with the same --logdir; testing/fwsign.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'seclog' {
            # The security log (2026-12-04, item F1 of the EU cybersecurity
            # list): logins, refusals, changes and (2026-12-05) who read the
            # recorded data in three files under /data/seclog that no route
            # reads, lists or deletes. The bench switches the admin password
            # on with one of its own (the one the httpauth stage uses) and
            # removes it at the end; it uploads the running build once,
            # switches the data logger on for one leg and puts its settings
            # back (the files that leg makes in /sd/logs are removed),
            # restarts the unit seven times and cuts its supply once (the
            # simulator's OBD pin 16). The bench owns the serial console
            # (the command `seclog`, the start line, `logger test`): no
            # console tail beside it. The records it made stay in the
            # unit's log. About 4 minutes. testing/seclog.md
            Invoke-Stage 'security log' {
                $py = $script:BenchPy
                if (-not ($script:Port -match '^COM\d+$')) { throw 'the seclog stage needs the unit''s serial console (-Port COMn)' }
                $plain = & $py (Join-Path $repo 'tools\fw_bin.py') 'build'
                if ($LASTEXITCODE -ne 0 -or -not $plain) { throw 'no plain image in build\ (.\build.ps1)' }
                if (-not (Test-Path $script:logDir)) { New-Item -ItemType Directory -Force $script:logDir | Out-Null }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\security_log_bench.py" --dut 'localhost:18081' --console $script:Port --image $plain --logdir $script:logDir 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'seclog' $out
                    foreach ($m in ($out | Select-String -Pattern '^METRIC ' )) { Add-Metric 'seclog' $m.Line }
                    if (-not ($out | Select-String -Quiet '^SECURITY LOG PASS')) { throw 'no SECURITY LOG PASS (a run that died leaves the password on: python tools\testbench\system\security_log_bench.py --dut localhost:18081 --restore-only; testing/seclog.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'reach' {
            # Who a server without a password answers (2026-12-04, items B1 and
            # B3 of the EU cybersecurity list): the socket servers and the log
            # tail answer the unit's own access point and USB link, and the
            # home network only with their switch on. Both clients run on the
            # Pi; a free radio of the Pi joins the unit's own access point for
            # the legs A. Four planned restarts. testing/reach.md
            Invoke-Stage 'who a server without a password answers' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'reach'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\wifi\reach_bench.py" --dut 'localhost:18081' --dut-ip $DutIp --pi $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'reach' $out
                    if ($out | Select-String -Quiet '^SKIP: A the unit''s own access point') { $script:note = 'the legs on the unit''s own access point were SKIPPED (no radio of the Pi joined it)' }
                    if (-not ($out | Select-String -Quiet '^REACH PASS')) { throw 'no REACH PASS (sudo on the Pi? a free radio for the unit''s access point?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'https' {
            # HTTPS on the web server (2026-12-05, items C2 to C4 of the EU
            # cybersecurity list): a second server on port 443 with a
            # certificate the unit made for itself, the same routes and
            # WebSocket channels, and a setting that sends plain http from
            # the home network on to https. Both servers ride the tunnel
            # (port 80 and port 443); the legs that need a client next to the
            # unit (OpenSSL, curl, a WebSocket client that stops reading or
            # resets its connection) run on the Pi, and a free radio of the
            # Pi joins the unit's own access point for the leg P6. The bench
            # sets a password of its own and removes it. The largest
            # transfer goes through TLS too: the build folder's firmware
            # image, refused for a wrong digest, and then installed when it
            # is the very build the unit runs (never another one). Three
            # planned restarts, about 6 minutes. testing/https.md
            Invoke-Stage 'HTTPS on the web server' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18443:${DutIp}:443", $BenchHost)
                $con = Start-ConsoleTail 'https'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18443 busy?)" }
                    # the console capture is the witness of what the unit writes
                    # while it goes down (X1, Z3); -DriveArgs carries the
                    # bench's own arguments ('--only T,X' to try a change)
                    $benchArgs = @('--dut', 'localhost:18081', '--tls', 'localhost:18443', '--dut-ip', $DutIp, '--pi', $BenchHost, '--image', "$repo\build\wican-fw_obd_pro.bin")
                    if ($con) { $benchArgs += @('--console', $con.Log) }
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\wifi\https_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'https' $out
                    foreach ($m in ($out | Select-String -Pattern '^METRIC ' )) { Add-Metric 'https' $m.Line }
                    $skipped = @($out | Select-String -Pattern '^SKIP: (\S+)' | ForEach-Object { $_.Matches[0].Groups[1].Value })
                    if ($skipped.Count) { $script:note = 'SKIPPED: ' + ($skipped -join ', ') + ' (P6: no radio of the Pi joined the unit''s own access point; U, U3, T3: no image file, or the build folder''s image is not the build on the unit; X1, Z3: no capture of the unit''s console)' }
                    if (-not ($out | Select-String -Quiet '^HTTPS PASS')) { throw 'no HTTPS PASS (a run that died leaves the password on and plain http sent on: python tools\testbench\wifi\https_bench.py --dut-ip <the unit''s address> --restore-only through the two tunnels; testing/https.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'usbobd' {
            # The usb_obd jack as a pipe (2026-11-18): a short write from the PC
            # left the jack 20 ms late, and the bytes the UART lost during a
            # flash write were counted nowhere. Needs the DUT's USB-C cabled to
            # this PC (CH342); only its usb_obd port is opened. Two planned
            # restarts. Port 3333 rides a second forward.
            Invoke-Stage 'usb_obd as a pipe' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18333:${DutIp}:3333", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18333 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\usb_obd_pipe_bench.py" --dut 'localhost:18081' --tcp 'localhost:18333' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'usbobd' $out
                    if ($out | Select-String -Quiet '^SKIP: the usb_obd legs') { $script:note = 'SKIP (the DUT''s USB-C is not cabled to this PC)' }
                    if (-not ($out | Select-String -Quiet '^USB OBD PIPE PASS')) { throw 'no USB OBD PIPE PASS' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'httpauth' {
            # The admin password on the web server and on a WebSocket
            # (2026-11-18, found by reading and reproduced here: the password
            # check ran again for every data frame of an open WebSocket session
            # and wrote an HTTP 401 into the stream). The bench switches the
            # password on with one of its own and off again at the end.
            # Since 2026-11-29 (issue #1106) also the app tokens: handed
            # out for the password, accepted wherever it is, revoked by
            # name and by a change of the password.
            # Since 2026-12-04 (the EU cybersecurity list, E1, A3, A4) the
            # password is set, changed and removed by its route, and the
            # bench also checks the logins, the delay after wrong passwords
            # and the refusal of another site's request (three planned
            # restarts). testing/httpauth.md.
            Invoke-Stage 'admin password' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'httpauth'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\wifi\http_auth_bench.py" --dut 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'httpauth' $out
                    if (-not ($out | Select-String -Quiet '^HTTP AUTH PASS')) { throw 'no HTTP AUTH PASS (a run that died leaves the password on: http_auth_bench.py --restore-only)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'routes' {
            # Which route answers a request (2026-12-03). The web server is
            # given the WebSocket routes and one wildcard; http_server_manager
            # matches the request against its own table, by the server's rule.
            # No answer may differ from a server that holds every route: the
            # bench asks for every kind of answer and only reads, so it passes
            # on a firmware from before the change too (the reference). No
            # console capture: the bench reads the E line count from
            # /api/status, and nothing here restarts the unit.
            Invoke-Stage 'route matching' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\wifi\http_routes_bench.py" --dut 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'routes' $out
                    if (-not ($out | Select-String -Quiet '^HTTP ROUTES PASS')) { throw 'no HTTP ROUTES PASS' }
                    $script:note = ($out | Select-String '^HTTP ROUTES PASS' | Select-Object -Last 1).Line
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'nesting' {
            # A JSON text that nests too deep (2026-12-03). Two bounds: the
            # parser's (CONFIG_CJSON_NESTING_LIMIT, 24 levels) and the
            # settings manager's (12 levels for a settings document). The
            # bench sends a 13-level document first and stops when the unit
            # takes it: on a firmware without the bounds its deeper texts
            # would cost the web server's task its stack. Two planned
            # restarts; the component's document is put back as found.
            # With the Pi also the push to Home Assistant, the second place
            # the library's compare was reached: a stand-in receiver on the
            # Pi, a webhook registered for the run, a nested member in the
            # Automate config file (all put back as found).
            Invoke-Stage 'JSON nesting' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\settings_nesting_bench.py" --dut 'localhost:18081' --pi $BenchHost --pi-ip '10.42.1.1' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'nesting' $out
                    if (-not ($out | Select-String -Quiet '^NESTING PASS')) { throw 'no NESTING PASS' }
                    $script:note = ($out | Select-String '^NESTING PASS' | Select-Object -Last 1).Line
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'uploadconfirm' {
            # A firmware file installed by upload (the web page's manual
            # install) is confirmed once its run has settled (2026-11-18).
            # Before, only an update from the release list was: an uploaded
            # image stayed unconfirmed until the next planned restart, and a
            # reset or a power cut before that made the bootloader fall back.
            # No console capture here: opening the console port resets the
            # unit, which is exactly what an unconfirmed image must not meet.
            Invoke-Stage 'uploaded image confirmed' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\upload_confirm_bench.py" --dut 'localhost:18081' --dut-ip $DutIp --pi $BenchHost --image "$repo\build\wican-fw_obd_pro.bin" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'uploadconfirm' $out
                    if (-not ($out | Select-String -Quiet '^UPLOAD CONFIRM PASS')) { throw 'no UPLOAD CONFIRM PASS' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'j2534auto' {
            # A tester states the bit rate on a silent bus (2026-10-17, the
            # second half of a Discord report: "J2534 driver works,
            # communication established, no comm to the canbus"). With
            # Automatic on a bus that speaks only when asked (the bench
            # simulator, a gatewayed OBD port) nothing was ever proven and
            # every write was refused. Now a J2534 CONNECT's baud and an
            # slcan client's S command are taken when the bus is silent.
            # The tunnel carries the web API, the J2534 port and the slcan
            # port; PCAN is the witness and, for the proof by frames, the
            # generator.
            Invoke-Stage 'J2534 and slcan state the bit rate' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18534:${DutIp}:6809", '-L', "18333:${DutIp}:3333", $BenchHost)
                $con = Start-ConsoleTail 'j2534_auto'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18534/18333 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_auto_baud_bench.py" --dut 'localhost:18081' --j2534 'localhost:18534' --slcan 'localhost:18333' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j2534_auto' $out
                    if (-not ($out | Select-String -Quiet '^J2534 AUTO BAUD PASS')) { throw 'no J2534 AUTO BAUD PASS (PCAN wired? the simulator answering 7DF? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'j2534canoff' {
            # A J2534 tool with the CAN interface switched off (2026-12-15,
            # a Discord report): PassThruConnect answered 0x07, nothing told
            # the user that the interface was the reason, and Toyota's GTS+
            # crashed on it. The CAN node now comes up for the tool alone and
            # goes down when the tool's last CAN channel closes; everything
            # else on the unit still finds the interface off. PCAN is the
            # witness and the traffic of the live bus, the simulator the ECU.
            Invoke-Stage 'J2534 with the CAN interface off' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18534:${DutIp}:6809", $BenchHost)
                $con = Start-ConsoleTail 'j2534_can_off'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18534 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_can_off_bench.py" --dut 'localhost:18081' --j2534 'localhost:18534' --pcan $PcanChannel 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j2534_can_off' $out
                    if (-not ($out | Select-String -Quiet '^J2534 CAN OFF PASS')) { throw 'no J2534 CAN OFF PASS (PCAN wired? the simulator answering 7DF and 7E0? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'j2534vbat' {
            Invoke-Stage 'J2534 battery voltage on the wire and DLL' {
                $py = $script:BenchPy
                if ($Component -eq 'driver') {
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_voltage_bench.py" --driver-only 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    $rc = $LASTEXITCODE
                    Save-StageLog 'j2534_voltage_driver' $out
                    if ($rc -ne 0) { throw 'J2534 driver voltage checks failed' }
                    return
                }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18534:${DutIp}:6809", $BenchHost)
                $con = Start-ConsoleTail 'j2534_voltage'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw 'no tunnel to the DUT (ports 18081/18534 busy?)' }
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_voltage_bench.py" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    $rc = $LASTEXITCODE
                    Save-StageLog 'j2534_voltage' $out
                    if ($rc -ne 0 -or -not ($out | Select-String -Quiet '^J2534 VOLTAGE PASS$')) {
                        throw 'J2534 voltage bench failed; see j2534_voltage.log'
                    }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'j2534std' {
            # A standard J2534 tool through the PassThru server (2026-10-19,
            # the second field report: udsoncan timed out on every request
            # because the device took an ISO15765 message's data as the bare
            # payload while SAE J2534-1 puts the CAN id first). The tool's
            # bytes replayed byte-exact over the wire protocol, then the
            # installed DLL driven by udsoncan itself under the 32-bit
            # Python. The tunnel carries the web API and the J2534 port;
            # PCAN is the witness on the bus.
            Invoke-Stage 'A standard J2534 tool through the server' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18534:${DutIp}:6809", $BenchHost)
                $con = Start-ConsoleTail 'j2534_std'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18534 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_std_tool_bench.py" --dut 'localhost:18081' --j2534 'localhost:18534' --pcan $PcanChannel 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j2534_std' $out
                    if (-not ($out | Select-String -Quiet '^J2534 STD TOOL PASS')) { throw 'no J2534 STD TOOL PASS (PCAN wired? the simulator answering 7E0? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'j2534vpw' {
            # J1850 VPW through the PassThru server (2026-11-11): the channel
            # rides the OBD chip, and until ECU sim v2 the bench had no VPW
            # node, so its reply check had never run. The bench puts the
            # simulator on VPW alone, switches the J2534 server on for the
            # run, requires the two replies, compares the chip's memory and
            # restores both. The tunnel carries the web API and the J2534
            # port; two planned restarts.
            Invoke-Stage 'J1850 VPW through the J2534 server' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18534:${DutIp}:6809", $BenchHost)
                $con = Start-ConsoleTail 'j2534_vpw'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18534 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_vpw_bench.py" localhost --port 18534 --rig 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j2534_vpw' $out
                    if (-not ($out | Select-String -Quiet '^J2534 VPW PASS')) { throw 'no J2534 VPW PASS (ECU sim v2 reachable? the DUT on the bench AP? the chip up?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'j2534tp20' {
            # TP2.0 as its own J2534 protocol (TP2_0_PS, SAE J2534-2 section
            # 19) against an ECU that follows SAE J2819, played by the PCAN
            # (2026-11-16): the channel setup, data both ways, the connection
            # test answered with a connection acknowledge, the broadcast key,
            # the re-triggered broadcast, ERR_NO_CONNECTION_ESTABLISHED and
            # GET_DEVICE_INFO with a parameter list; then the driver DLL
            # called like an application when the driver repo holds a build.
            # The tunnel carries the web API and the J2534 port; two planned
            # restarts.
            Invoke-Stage 'TP2.0 through the J2534 server' {
                $py = $script:BenchPy
                $dll = Join-Path $repo '..\..\wican-j2534-driver\build\Release\wican_j2534.dll'
                $dllArgs = @()
                if (Test-Path $dll) { $dllArgs = @('--dll', (Resolve-Path $dll).Path) }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18534:${DutIp}:6809", $BenchHost)
                $con = Start-ConsoleTail 'j2534_tp20'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18534 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_tp20_ps_bench.py" --dut 'localhost:18081' --j2534 'localhost:18534' --pcan $PcanChannel @dllArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j2534_tp20' $out
                    if (-not ($out | Select-String -Quiet '^J2534 TP20 PASS')) { throw 'no J2534 TP20 PASS (PCAN on the DUT bus? the DUT on the bench AP? a firmware that serves TP2_0_PS?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'j2534fc' {
            # ISO 15765 flow control as a J2534 tool sets it (2026-11-17):
            # ISO15765_BS and ISO15765_STMIN through SET_CONFIG, the values a
            # channel opens with (0 and 0, as SAE J2534-1 says), GET_CONFIG
            # answered by the device. The PCAN plays ECUs
            # that follow ISO 15765-2 and reads every flow control off the
            # bus; a hundred 4095-byte answers at the full line rate are
            # counted; then the driver DLL called like an application when
            # the driver repo holds a build (or WICAN_J2534_DLL names one).
            # The tunnel carries the web API and the J2534 port; two planned
            # restarts.
            Invoke-Stage 'ISO 15765 flow control through the J2534 server' {
                $py = $script:BenchPy
                $dll = if ($env:WICAN_J2534_DLL) { $env:WICAN_J2534_DLL } else { Join-Path $repo '..\..\wican-j2534-driver\build\Release\wican_j2534.dll' }
                $dllArgs = @()
                if (Test-Path $dll) { $dllArgs = @('--dll', (Resolve-Path $dll).Path) }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18534:${DutIp}:6809", $BenchHost)
                $con = Start-ConsoleTail 'j2534_fc'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18534 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_flow_control_bench.py" --dut 'localhost:18081' --j2534 'localhost:18534' --pcan $PcanChannel @dllArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j2534_fc' $out
                    if (-not ($out | Select-String -Quiet '^J2534 FLOW CONTROL PASS')) { throw 'no J2534 FLOW CONTROL PASS (PCAN on the DUT bus? the DUT on the bench AP? a firmware that takes ISO15765_BS and ISO15765_STMIN?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'j2534session' {
            # A J2534 session when something goes wrong beside it
            # (2026-11-18): the PC vanishes without closing (TCP keepalive
            # and a send timeout free the one session), a channel's receive
            # queue runs over (EVENT RX_LOST, ERR_BUFFER_OVERFLOW through
            # the DLL), a long ISO 15765 write beside received messages and
            # periodic messages, a periodic message ends with its channel,
            # the return codes by wire version. The PCAN plays a slow ECU
            # and makes the traffic; a helper copied to the Pi is the client
            # that vanishes, stalls or stays silent (it drops the packets of
            # its own connection in an nft table of its own, removed again
            # below); then the driver DLL called like an application when
            # the driver repo holds a build (or WICAN_J2534_DLL names one;
            # WICAN_J2534_OLD_DLL names a driver before 1.10 for leg D3).
            # The tunnel carries the web API and the J2534 port; two planned
            # restarts.
            Invoke-Stage 'A J2534 session when something goes wrong beside it' {
                $py = $script:BenchPy
                $dll = if ($env:WICAN_J2534_DLL) { $env:WICAN_J2534_DLL } else { Join-Path $repo '..\..\wican-j2534-driver\build\Release\wican_j2534.dll' }
                $dllArgs = @()
                if (Test-Path $dll) { $dllArgs = @('--dll', (Resolve-Path $dll).Path) }
                if ($env:WICAN_J2534_OLD_DLL -and (Test-Path $env:WICAN_J2534_OLD_DLL)) { $dllArgs += @('--old-dll', (Resolve-Path $env:WICAN_J2534_OLD_DLL).Path) }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18534:${DutIp}:6809", $BenchHost)
                $con = Start-ConsoleTail 'j2534_session'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18534 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_session_bench.py" --dut 'localhost:18081' --j2534 'localhost:18534' --pi $BenchHost --dut-ip $DutIp --pcan $PcanChannel @dllArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j2534_session' $out
                    if (-not ($out | Select-String -Quiet '^J2534 SESSION PASS')) { throw 'no J2534 SESSION PASS (PCAN on the DUT bus? the DUT on the bench AP? sudo -n nft on the Pi? a firmware with the session fixes of 2026-11-18?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    ssh -o BatchMode=yes $BenchHost 'sudo -n nft delete table inet j2534_session_bench 2>/dev/null; true' | Out-Null
                    Stop-ConsoleTail $con
                }
            }
        }
        'j2534ext' {
            # ISO 15765 extended addressing through the J2534 server
            # (2026-11-20, ISO15765_ADDR_TYPE; meatpi-components pull
            # request 5 brought it, its receive direction had never run on
            # hardware). The PCAN plays a gateway with two ECUs behind one
            # pair of ids and reads every frame the device sends; then the
            # driver DLL called like an application when the driver repo
            # holds a build (or WICAN_J2534_DLL names one). The tunnel
            # carries the web API and the J2534 port; two planned restarts.
            Invoke-Stage 'ISO 15765 extended addressing through the J2534 server' {
                $py = $script:BenchPy
                $dll = if ($env:WICAN_J2534_DLL) { $env:WICAN_J2534_DLL } else { Join-Path $repo '..\..\wican-j2534-driver\build\Release\wican_j2534.dll' }
                $dllArgs = @()
                if (Test-Path $dll) { $dllArgs = @('--dll', (Resolve-Path $dll).Path) }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18534:${DutIp}:6809", $BenchHost)
                $con = Start-ConsoleTail 'j2534_ext'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18534 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\j2534_ext_addr_bench.py" --dut 'localhost:18081' --j2534 'localhost:18534' --pcan $PcanChannel @dllArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j2534_ext' $out
                    if (-not ($out | Select-String -Quiet '^J2534 EXT ADDR PASS')) { throw 'no J2534 EXT ADDR PASS (PCAN on the DUT bus? the DUT on the bench AP? a firmware that takes ISO15765_ADDR_TYPE?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'multibus' {
            # Automate rows on MS, single-wire and CH CAN beside the car's OBD
            # protocol (2026-11-11): a row's bus and speed, the chip taken
            # there through an AT user protocol defined in its RAM (no
            # preset, no link word: both are stored by the chip), the rows of
            # a bus asked together, the chip home between the rounds; those
            # stored words refused in a row that is on, and a type init
            # with one kept as typed, never sent, its rows on the car's
            # protocol waiting; the voltage
            # pause (the simulator is the unit's supply: the leg lowers it
            # under the pause's threshold for half a minute). ECU sim v2
            # plays the four buses; Automate must be off at the start; the
            # tables, the settings, the supply and the simulator are put
            # back. Three planned restarts, no console, no PCAN.
            Invoke-Stage 'Automate rows on MS, single-wire and CH CAN' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\autopid_bus_bench.py" --dut 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'autopid_bus' $out
                    if (-not ($out | Select-String -Quiet '^AUTOPID BUS PASS')) { throw 'no AUTOPID BUS PASS (ECU sim v2 reachable with its four CAN buses? the DUT on the bench AP? Automate off?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'cansend' {
            # can.send (2026-11-21, GitHub issue #1072): a raw frame on any
            # bus of the OBD connector by the route POST /api/can/send, the
            # rule action and the script binding. ECU sim v2 plays every
            # bus and its receive log is the witness of what was on the
            # wire (the bus, the id and its length, the data); its sleeping
            # single-wire transceiver is the witness of the wake mode. The
            # bench switches Automate off and the script engine on for its
            # legs, pins the protocol for the leg on a car before CAN, and
            # puts the settings, the tables and the simulator back. Up to
            # six planned restarts, no console, no PCAN.
            Invoke-Stage 'can.send: a raw frame on any bus of the OBD connector' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081')
                    if ($SkipPrecan) { $benchArgs += '--skip-precan' }
                    $out = & $py -u "$repo\tools\testbench\obd\can_send_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'can_send' $out
                    if (-not ($out | Select-String -Quiet '^CAN SEND PASS')) { throw 'no CAN SEND PASS (ECU sim v2 reachable with every bus live? the DUT on the bench AP? a firmware with POST /api/can/send?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'groupdefault' {
            # An Automate group stored off stays off (2026-11-25, GitHub
            # issue #1058, meatpi-components pull request #17): the parser
            # read a group's starting state from "enabled" only, and the web
            # UI writes "enabled_default", so a group stored off with that
            # word polled at every boot and after every PUT of the tables.
            # Four groups with one row each (the two words, on and off, and
            # neither), judged by the groups' state and by which rows were
            # asked: after a PUT, after a switch at runtime and the same PUT
            # again, and from the first answer after a restart. The ECU
            # simulator answers the rows; the tables and the settings are put
            # back. One planned restart, no console, no PCAN.
            Invoke-Stage 'an Automate group stored off stays off' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\autopid_group_default_bench.py" --dut 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'autopid_group_default' $out
                    if (-not ($out | Select-String -Quiet '^AUTOPID GROUP DEFAULT PASS')) { throw 'no AUTOPID GROUP DEFAULT PASS (the ECU simulator answering 7DF? the DUT on the bench AP? a firmware that reads a group''s "enabled_default"?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'contactonce' {
            # First contact looks for the car once per power-on (issue #1126,
            # 2026-12-10): with every group stored off nothing was polled,
            # and the probe that stands in for the poll still asked 0100
            # every 10 to 80 s after every restart and every wake from the
            # unit's sleep, which wakes a car whose OBD port sits behind a
            # gateway. Two groups stored off, one row each. A power-on (the
            # supply cut for 5 s) looks for the car; a restart behind it
            # sends nothing in 100 s from the boot (the simulator's receive
            # log is the witness) and the unit says once that the car is
            # taken as the car on the plug; a group switched on is polled
            # and nothing else is asked; a sleep by request and its wake
            # send nothing either; a second power-on looks again. The
            # tables, the settings, the store and the supply go back. Five
            # planned starts, no console, no PCAN.
            Invoke-Stage 'First contact once per power-on' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081')
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\obd\autopid_contact_once_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'autopid_contact_once' $out
                    if (-not ($out | Select-String -Quiet '^CONTACT ONCE PASS')) { throw 'no CONTACT ONCE PASS (the ECU sim v2 on the connector, answering 7DF and feeding the unit? the DUT on the bench AP? a current car in the store? testing/contactonce.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'twoecus' {
            # A request two ECUs answer (2026-11-27, a field report: an
            # odometer that read FFFFFF = 16777215 km about half of the time
            # on v6 and never on 4.5x). A row that sets no header of its own
            # asks on the functional id and every ECU that knows the
            # identifier answers; v6 read the lowest id for every row, the
            # legacy firmware every line in arrival order. Two ECUs are
            # played on the PCAN for one identifier: a custom or vehicle row
            # must read the first ECU that answers the request (the real
            # value ahead of a lower id with FF FF FF, a refusal passed
            # over, 29-bit ids, and the poller on a row of the table), a
            # standard row the lowest id. The ECU simulator is silenced for
            # the identifier and stays the ACK source; the table and the
            # simulator are put back. No restart, no setting changed.
            Invoke-Stage 'a request two ECUs answer' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\autopid_two_ecus_bench.py" --dut 'localhost:18081' --pcan $PcanChannel 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'autopid_two_ecus' $out
                    if (-not ($out | Select-String -Quiet '^AUTOPID TWO ECUS PASS')) { throw 'no AUTOPID TWO ECUS PASS (PCAN on the DUT bus? the ECU simulator on the bus and reachable? a firmware that reads the first answer for a custom or vehicle row?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'longreply' {
            # A reply longer than 32 frames (2026-12-02, GitHub issue #1114,
            # a Nissan Ariya: a body control module's door and lock log is
            # ONE record of 483 bytes, 70 frames). A row read the first 256
            # bytes of a reply and dropped the rest without a word (2048
            # characters of chip text, 64 lines, 256 bytes for the
            # expressions; none of the three said anything). A row reads 160
            # frames now, and a reply beyond that is reported: `cut` and a
            # sentence from the test route, a counter and the row's name on
            # GET /api/autopid, one W line a row in the log; the values in
            # front of the cut are published as before. Two more legs of the
            # same day: a request waits while the chip keeps printing (70
            # frames with 25 ms between them failed at the 1.5 s that ran
            # over the whole answer), and a reply the chip ended early is
            # reported with how many bytes came. One ECU is played on the
            # PCAN with real ISO-TP on 11-bit and 29-bit ids; the table is
            # put back. No restart, no setting changed.
            Invoke-Stage 'a reply longer than 32 frames' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\autopid_long_reply_bench.py" --dut 'localhost:18081' --pcan $PcanChannel 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'autopid_long_reply' $out
                    if (-not ($out | Select-String -Quiet '^AUTOPID LONG REPLY PASS')) { throw 'no AUTOPID LONG REPLY PASS (PCAN on the DUT bus? the ECU simulator on the bus as the ACK source? a firmware that reads 160 frames and reports a cut?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'appchip' {
            # An app on the OBD chip beside AutoPID (2026-11-25, GitHub issue
            # #1078, meatpi-components pull request #14): how the chip changes
            # hands. An app's first command landed in the poller's request
            # and was lost (STOPPED), its reset included, so it went on with
            # the header and the receive filter of the poller's last row; a
            # monitor was cut ten seconds in; an app that went away in the
            # middle of one kept the poller off; a silent app received the
            # poller's answers. The bench plays the app on TCP 35000 and on
            # /ws/obd against a table that keeps the chip busy, with marked
            # frames from the unit's own CAN controller as the monitor's
            # traffic. The tables and the settings are put back. No restart,
            # no console, no PCAN.
            Invoke-Stage 'an app on the OBD chip beside AutoPID' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18350:${DutIp}:35000", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18350 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081', '--elm', 'localhost:18350')
                    if ($SkipCap) { $benchArgs += '--skip-cap' }
                    $out = & $py -u "$repo\tools\testbench\obd\app_chip_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'app_chip' $out
                    if (-not ($out | Select-String -Quiet '^APP CHIP PASS')) { throw 'no APP CHIP PASS (the ECU simulator answering 7E0 and 7E2? the DUT on the bench AP with TCP 35000 and /ws/obd bridged to the chip? the unit''s CAN controller on the bus?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'udsconsole' {
            # A long UDS answer whole, on every path (2026-11-26, the report
            # "the uds command cuts the response at about 80 bytes"). Seven
            # faults stood behind a long answer: the console command's line
            # ended after the 84th byte; the console dropped the words of a
            # line behind the eleventh, so a request typed as bytes went out
            # short; on the native path an answer that took longer than P2
            # to arrive was a timeout; on the OBD chip an AutoPID row's flow
            # control stayed in effect under the UDS setup, a cut answer was
            # asked for again while the ECU still sent the rest of it, the
            # reply buffer held about 2290 bytes of answer, and the parser
            # refused the one message of 4095 bytes. The
            # simulator's memory gives an answer of any size, checked to the
            # byte, and its WriteMemoryByAddress answers only a request that
            # arrived whole. The tables, the exclusive switch and the UDS
            # settings are put back. Two planned restarts (the chip leg), no
            # console port, no PCAN.
            Invoke-Stage 'a long UDS answer whole: the route, the console command, the OBD chip' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081')
                    if ($SkipChip) { $benchArgs += '--skip-chip' }
                    $out = & $py -u "$repo\tools\testbench\obd\uds_console_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'uds_console' $out
                    if (-not ($out | Select-String -Quiet '^UDS CONSOLE PASS')) { throw 'no UDS CONSOLE PASS (the ECU simulator answering 7E0 with UDS on? the DUT on the bench AP with its cli bridge to /ws/cli? a firmware whose uds command prints the whole answer?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'kline' {
            # A K-line car through the firmware's own paths (GitHub issue
            # #1045, 2026-11-12): the Test call on ISO 9141-2 and on the
            # other four pre-CAN protocols, the pinned protocol, the poll
            # and its keep-alive, the same rows on a pinned J1850 VPW. ECU
            # sim v2 plays each car alone; the simulator's own count of bus
            # starts is the witness that the bus is not started again
            # between two requests. Automate must be off at the start; the
            # tables, the settings, the vehicle store and the simulator are
            # put back. Three planned restarts, no console, no PCAN, no
            # write of the OBD chip (two with -Detect: the detection's one
            # save, there and back).
            Invoke-Stage 'A K-line car: the Test call, the pinned protocol, the poll' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $extra = @()
                    if ($Detect) { $extra += @('--detect') }
                    $out = & $py -u "$repo\tools\testbench\obd\kline_accept_bench.py" --dut 'localhost:18081' @extra 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'kline_accept' $out
                    if (-not ($out | Select-String -Quiet '^KLINE ACCEPT PASS')) { throw 'no KLINE ACCEPT PASS (ECU sim v2 reachable with its K-line and J1850 buses? the DUT on the bench AP? Automate off?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'precan' {
            # A pre-CAN car found without being asked for (2026-11-13): at
            # start-up the walk that looks for whoever is there goes on
            # behind the CAN protocols to SAE J1850 and the K-line, when
            # nobody else talks on the CAN pins. ECU sim v2 plays an ISO
            # 9141-2 car, a CAN vehicle that answers nothing standard,
            # nobody, a J1850 VPW car and the unit's own CAN car in turn;
            # its ECUs carry the VIN of the unit's own car, so the store
            # records the protocol and the OBD chip is not written.
            # Automate must be off at the start; the tables, the settings,
            # the vehicle store and the simulator are put back. Since the same
            # day also a CAN car on 250 kbit/s that says nothing until asked,
            # with the unit's own CAN node on: ten requests of the Test route
            # (Automate off), and that car waking up behind a boot with
            # nobody there (the chip's own requests, acknowledged by that
            # node, must not name the bus). Three planned restarts and six
            # power-ons (the boots in which the unit looks for the car are
            # cuts of the bench supply since 2026-12-10, GitHub issue #1126:
            # it looks behind a power-on only), no console, no PCAN.
            # -Detect adds a car never seen
            # (a J1850 VPW one, stored by itself at start-up), the detection
            # by hand on an ISO 14230-4 car and the way back: three writes
            # of the chip's stored protocol, three more restarts.
            Invoke-Stage 'A pre-CAN car at start-up: found by the unit itself' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $extra = @()
                    if ($Detect) { $extra += @('--detect') }
                    $out = & $py -u "$repo\tools\testbench\obd\precan_contact_bench.py" --dut 'localhost:18081' @extra 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'precan_contact' $out
                    if (-not ($out | Select-String -Quiet '^PRECAN CONTACT PASS')) { throw 'no PRECAN CONTACT PASS (ECU sim v2 reachable with its K-line and J1850 buses? the DUT on the bench AP? Automate off?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'backup' {
            # The configuration backup that carries everything (issue #979,
            # 2026-10-11): the file (plain, redacted, encrypted once the key
            # file was downloaded), the fs deny list, the round trips from a
            # file and from the copy on the flash (and the card when one is
            # in), the refusals, the sweep's refresh after an upload and its
            # idle quiet. Eight planned restarts; no console, no PCAN.
            Invoke-Stage 'Configuration backup' {
                $py = $script:BenchPy
                $apTunnel = $null
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081', '--pi', $BenchHost)
                    if ($Factory) {
                        # b9: the reset DUT answers on its own AP only (the bench DUT's USB link
                        # to the Pi drops once the factory default hands the port to the
                        # ESPNetLink dongle): a second forward to the AP address; the bench
                        # starts the Pi's join right after the reset (--join-ap) and leaves it
                        $apTunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', '18082:192.168.0.10:80', $BenchHost)
                        $benchArgs += @('--factory', '--reset-dut', 'localhost:18082', '--join-ap')
                    }
                    $out = & $py -u "$repo\tools\testbench\system\config_backup_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'config_backup' $out
                    if (-not ($out | Select-String -Quiet 'CONFIG BACKUP PASS')) { throw 'no CONFIG BACKUP PASS (the DUT on the bench AP? a card in for the SD leg?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    if ($apTunnel -and -not $apTunnel.HasExited) { Stop-Process -Id $apTunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'fwupdate' {
            # Firmware updates pulled from a manifest (2026-10-18,
            # internal/TASK_fw_update.md 9.2): rpi001 serves the release list
            # and patched copies of the current build (fw_server.py), the
            # bench walks the legs over HTTP through the tunnel and types the
            # three crashes of the rollback leg over /ws/cli on the same port.
            # No console, no PCAN. Since 2026-12-08 every build names the
            # release key and takes a release from the list only when it is
            # signed, so the bench runs its legs on the build that trusts
            # this PC's bench key (.\build.ps1 -BenchKey, build_signed\) and
            # signs its files with that key. Needs BOTH builds: the unit
            # runs the plain one as found (the bench refuses otherwise:
            # flash it first), gets the other as an upload, and gets the
            # plain one back at the close.
            Invoke-Stage 'Firmware update from a manifest' {
                $py = $script:BenchPy
                $plain = & $py (Join-Path $repo 'tools\fw_bin.py') 'build'
                if ($LASTEXITCODE -ne 0 -or -not $plain) { throw 'no plain image in build\ (.\build.ps1)' }
                $signed = & $py (Join-Path $repo 'tools\fw_bin.py') 'build_signed'
                if ($LASTEXITCODE -ne 0 -or -not $signed) { throw 'no image that trusts the bench key in build_signed\ (.\build.ps1 -BenchKey)' }
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\fw_update_bench.py" --dut 'localhost:18081' --pi $BenchHost --image $signed --image-plain $plain 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'fw_update' $out
                    foreach ($m in ($out | Select-String -Pattern '^METRIC ' )) { Add-Metric 'fw_update' $m.Line }
                    if (-not ($out | Select-String -Quiet '^FW UPDATE( PARTIAL)? PASS')) { throw 'no FW UPDATE PASS (the DUT on this build and on the bench AP? the Pi serving 8446 with the bench CA? the cli <-> ws_cli bridge for the rollback leg?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'release' {
            # The Release Test (2026-10-21, internal/TASK_release_test.md): the
            # fast pre-release gate on the exact release image. The bench
            # flashes the build's flash set over the console port itself and
            # tails the console after the flash (so no Start-ConsoleTail here),
            # walks its steps over HTTP through the tunnel and the Pi, and
            # writes test-reports/release/<image sha256>.json, the record
            # release.py check / publish read before an image goes out.
            Invoke-Stage 'Release test (the fast pre-release gate)' {
                $py = $script:BenchPy
                Sync-BenchTools
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\release\release_test.py" --dut 'localhost:18081' --dut-ip $DutIp --pi $BenchHost --console $script:Port 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'release_test' $out
                    foreach ($m in ($out | Select-String -Pattern '^METRIC ' )) { Add-Metric 'release' $m.Line }
                    if (-not ($out | Select-String -Quiet '^RELEASE TEST PASS')) { throw 'no RELEASE TEST PASS (the DUT on the bench AP, the console port free, the Pi with its broker, the simulator answering on the bus?)' }
                    $script:note = ($out | Select-String '^record: ' | Select-Object -Last 1).Line
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'espnlota' {
            # The ESPNetLink dongle updated through the WiCAN PRO (2026-10-19,
            # internal/TASK_fw_update.md 9.3): rpi001 serves the dongle's
            # release list and patched copies of the dongle build; the bench
            # drives the relay over HTTP through the tunnel with the dongle on
            # the connector in usb_rndis mode. No console, no PCAN; the opt-in
            # unplug leg types `usb vbus` over /ws/cli. The DUT must run THIS
            # build (flash it first).
            Invoke-Stage 'ESPNetLink update through the WiCAN PRO' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\wifi\espnetlink_ota_bench.py" --dut 'localhost:18081' --pi $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'espnetlink_ota' $out
                    foreach ($m in ($out | Select-String -Pattern '^METRIC ' )) { Add-Metric 'espnetlink_ota' $m.Line }
                    if (-not ($out | Select-String -Quiet '^ESPNL OTA( PARTIAL)? PASS')) { throw 'no ESPNL OTA PASS (the dongle on the connector in usb_rndis mode? the DUT on this build? the Pi serving 8446 with the bench CA? a dongle build in the dongle repo?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'vpnpause' {
            # Pause the VPN on marked networks (issue #976, 2026-10-11): the
            # bench AP marked = paused, unmarked = connected over wg-bench on
            # the Pi, the hotspot down = paused on the dongle's AP (judged on
            # the console the stage holds), the hotspot up = connected again.
            Invoke-Stage 'VPN pause on marked networks' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'vpn_pause'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $bargs = @('--dut', 'localhost:18081', '--pi', $BenchHost)
                    if ($null -ne $con) { $bargs += @('--console-log', $con.Log) } else { $bargs += @('--console', 'none') }
                    $out = & $py -u "$repo\tools\testbench\vpn\vpn_pause_bench.py" @bargs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'vpn_pause' $out
                    if (-not ($out | Select-String -Quiet 'VPN PAUSE PASS')) { throw 'no VPN PAUSE PASS (wg-bench on the Pi? the dongle paired? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'vpnroutes' {
            # The split tunnel (issue #975, 2026-10-11): vpn_manager `routes`
            # through ip4_routes. The Pi's wg-bench carries an alias network
            # behind the tunnel; a destinations test to it must arrive from the
            # tunnel address, one to the hotspot address from the station's,
            # and with default_route both from the tunnel.
            Invoke-Stage 'VPN split-tunnel routes' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'vpn_routes'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\vpn\vpn_routes_bench.py" '--dut' 'localhost:18081' '--pi' $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'vpn_routes' $out
                    if (-not ($out | Select-String -Quiet 'VPN ROUTES PASS')) { throw 'no VPN ROUTES PASS (wg-bench on the Pi? dd_receiver started? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'wgcycle' {
            # WireGuard torn down under live connections (2026-11-02, the two
            # beta.5 crash reports in vpn_state): the DUT's MQTT points at the
            # Pi's broker THROUGH wg-bench, and each cycle a station trial to a
            # network that does not exist drops the uplink, so the state task
            # tears the tunnel down with the broker's TCP connection on its
            # address; the tunnel and MQTT must come back, the DUT must not
            # reboot. Also the witness of a CONFIG_LWIP_CHECK_THREAD_SAFETY build.
            Invoke-Stage 'WireGuard teardown cycles' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18083:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'wg_cycle'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18083 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\vpn\wg_teardown_cycle_bench.py" '--dut' 'localhost:18083' '--dut-ip' $DutIp '--pi' $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'wg_cycle' $out
                    if (-not ($out | Select-String -Quiet 'WG TEARDOWN CYCLE PASS')) { throw 'no WG TEARDOWN CYCLE PASS (wg-bench on the Pi? the broker on 1883? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'tlschain' {
            # The built-in certificate bundle against a chain that ends in a
            # cross-signed copy of a root it carries (2026-11-03, the Home
            # Assistant webhook behind a Cloudflare tunnel): the webhook is
            # pointed at developers.cloudflare.com for a few pushes and must
            # get an HTTP answer, never a transport error; restored after.
            Invoke-Stage 'HTTPS chain ending in a cross-signed root' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18083:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'tls_chain'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18083 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\ha\tls_chain_bench.py" '--dut' 'localhost:18083' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'tls_chain' $out
                    if (-not ($out | Select-String -Quiet 'TLS CHAIN PASS')) { throw 'no TLS CHAIN PASS (the DUT on the bench AP with internet? does the host still serve the cross-signed chain? testing/tlschain.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'tlsbyip' {
            # HTTPS to an address by IP (2026-11-14, a Home Assistant on SSL,
            # whose integration registers its address by IP): the pushes
            # deliver through a certificate set with the name not compared,
            # and esp-tls's warning on every such connection stays out of the
            # log, across a wildcard level too; the tag can be raised by name.
            # The Pi's HTTPS receiver over ssh, two planned restarts, the
            # settings back as found. PC-side through the tunnel.
            Invoke-Stage 'HTTPS to an address by IP: delivered, the log quiet' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18084:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'tls_by_ip'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18084 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\ha\tls_by_ip_bench.py" '--dut' 'localhost:18084' '--pi' $BenchHost '--pi-ip' '10.42.1.1' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'tls_by_ip' $out
                    if (-not ($out | Select-String -Quiet 'TLS BY IP PASS')) { throw 'no TLS BY IP PASS (the DUT on the bench AP? the Pi reachable over ssh, port 8444 on it free? testing/tlsbyip.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'keepopen' {
            # A connection that stays open between two pushes (2026-12-16,
            # GitHub issue 1042): every push opened its own connection and the
            # interval started after it, so a push every second over https
            # arrived every 3 s. The far ends are the bench's own, on the Pi,
            # one per way a server or the network between can treat a held
            # connection; tc on the Pi drops a connection's packets. Planned
            # restarts (the certificate set, the destinations, the switch),
            # the settings back as found. PC-side through the tunnel.
            Invoke-Stage 'A connection that stays open between two pushes' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18086:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'keep_open'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18086 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\ha\keep_open_bench.py" '--dut' 'localhost:18086' '--pi' $BenchHost '--pi-ip' '10.42.1.1' '--dut-ip' $DutIp 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'keep_open' $out
                    if (-not ($out | Select-String -Quiet 'KEEP OPEN PASS')) { throw 'no KEEP OPEN PASS (a firmware with the switch on the DUT? the DUT on the bench AP? the Pi reachable over ssh with python3, its cryptography and sudo for tc, ports 8501 to 8509 on it free? testing/keepopen.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'pushfail' {
            # A push to Home Assistant that fails says why, per address
            # (2026-11-22): until then every kind of failure read "failed"
            # and esp_err=ESP_ERR_HTTP_CONNECT, and a field report (a far end
            # that closed the TLS handshake) needed the device log to read.
            # One far end on the Pi per way a push can be turned away; the
            # reason word and the code on GET /api/webhook, in the cycle's W
            # line and, in Chrome, on the unit's own page. Two planned
            # restarts (the certificate set is a setting), the settings back
            # as found. PC-side through the tunnel.
            Invoke-Stage 'A failed push to Home Assistant says why, per address' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18086:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'push_fail_reason'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18086 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\ha\push_fail_reason_bench.py" '--dut' 'localhost:18086' '--pi' $BenchHost '--pi-ip' '10.42.1.1' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'push_fail_reason' $out
                    if (-not ($out | Select-String -Quiet 'PUSH FAIL REASON PASS')) { throw 'no PUSH FAIL REASON PASS (the DUT on the bench AP? the Pi reachable over ssh with python3 and its cryptography, ports 8471 to 8479 on it free? Chrome and the Playwright devDependency of tools/webui_preview for the page leg? testing/pushfail.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'tlsout' {
            # Outgoing TLS (2026-12-08, the EU cybersecurity list's C6): what
            # the unit offers in its hello (no static RSA key exchange, no
            # protocol below TLS 1.2), what it refuses (a server that takes
            # static RSA only, a second handshake on a connection) and a
            # certificate's dates, with the clock set and, the clock manager
            # off for the legs, without one. Far ends on the Pi, their
            # instruments checked with the Pi's own OpenSSL first. Three
            # planned restarts, the settings back as found. PC-side through
            # the tunnel.
            Invoke-Stage 'Outgoing TLS: the hello, the refusals, certificate dates with and without a clock' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18090:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'tls_outgoing'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18090 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\ha\tls_outgoing_bench.py" '--dut' 'localhost:18090' '--pi' $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'tls_outgoing' $out
                    if (-not ($out | Select-String -Quiet 'TLS OUTGOING PASS')) { throw 'no TLS OUTGOING PASS (the DUT on the bench AP? the Pi reachable over ssh with python3, cryptography and pyOpenSSL, ports 8481 to 8490 on it free? testing/tlsout.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'rulepost' {
            # A rule's http.post on the event manager's workers (GitHub issue
            # #1067, 2026-11-16): the workers had a 4 KB stack and the TLS
            # handshake of the first https post overflowed it. Rules on
            # mqtt.rx, fired by one message each from the Pi's broker, post
            # to a receiver on the Pi (plain) and to two public hosts (an
            # ECDSA and an RSA chain); the unit must not restart and each
            # worker must keep its stack headroom. Two planned restarts, the
            # rules back as found. PC-side through the tunnel.
            Invoke-Stage 'A rule''s http.post, plain and over https' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'rule_post'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\rule_http_post_bench.py" '--dut' 'localhost:18081' '--pi' $BenchHost '--pi-ip' '10.42.1.1' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'rule_post' $out
                    foreach ($m in ($out | Select-String -Pattern '^METRIC ' )) { Add-Metric 'rule_post' $m.Line }
                    if (-not ($out | Select-String -Quiet '^RULE POST PASS')) { throw 'no RULE POST PASS (the DUT on the bench AP with internet? its MQTT on the Pi''s broker? port 8208 on the Pi free? testing/rulepost.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'pushreply' {
            # Settings in the reply to a push (2026-11-14): Home Assistant
            # hands its webhook settings to a device it cannot reach in its
            # reply to the device's own push. A stand-in for Home Assistant
            # on the Pi (plain http and https, a public address on its
            # loopback and an mDNS name for the run) answers the pushes the
            # way each leg asks: taken, the same again, refused, and from
            # whom. Three planned restarts, the settings back as found.
            # -Untrusted adds the station's network marked untrusted, over
            # the DUT's USB network link (its USB-C on this PC). PC-side
            # through the tunnel.
            Invoke-Stage 'settings in the reply to a push: taken, left alone, refused' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18087:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'push_reply'
                try {
                    Start-Sleep -Seconds 5
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18087 busy?)" }
                    $benchArgs = @('--dut', '127.0.0.1:18087', '--pi', $BenchHost, '--pi-ip', '10.42.1.1')
                    if ($Untrusted) { $benchArgs += '--untrusted' }
                    $out = & $py -u "$repo\tools\testbench\ha\push_reply_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'push_reply' $out
                    if (-not ($out | Select-String -Quiet 'PUSH REPLY PASS')) { throw 'no PUSH REPLY PASS (the DUT on the bench AP? the Pi reachable over ssh with sudo, ports 8447 and 8448 on it free, avahi running? testing/pushreply.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'habackfill' {
            # Store and forward (2026-11-06): the drive recorded on the SD card
            # reaches the bench HA's long-term statistics through the export
            # route once the pushes return; the Catch up history button; the
            # sleep countdown pushed out while the log is read (the supply);
            # everything restored. -DriveArgs carries the bench's own
            # arguments (--integration <folder>: the bench HA's installed
            # copy is the one of 2026-11-06, which drops the pull at the
            # return). testing/habackfill.md.
            Invoke-Stage 'Store and forward: the SD card log into Home Assistant' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18086:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'ha_backfill'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18086 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18086', '--dut-ip', $DutIp, '--pi', $BenchHost)
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\ha\ha_history_backfill_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'ha_backfill' $out
                    if (-not ($out | Select-String -Quiet 'HA BACKFILL PASS')) { throw 'no HA BACKFILL PASS (b3 without a pull: the bench HA''s installed integration, pass -DriveArgs ''--integration <folder>''; the bench HA up on rpi001? the simulator answering 010C? testing/habackfill.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'hadrive' {
            # A drive in real time (2026-11-22): home on the bench AP, the AP
            # off while ECU sim v2 plays a drive profile, home again, the
            # integration's pull and its follow-up past the hour; the truth
            # against the unit's log against Home Assistant, per parameter
            # and per period. -DriveArgs carries the bench's own arguments.
            # testing/hadrive.md.
            Invoke-Stage 'A drive, recorded and backfilled: the simulator, the SD card log, Home Assistant' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18089:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'ha_drive'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18089 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18089', '--dut-ip', $DutIp, '--pi', $BenchHost)
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\ha\ha_drive_backfill_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'ha_drive' $out
                    if (-not ($out | Select-String -Quiet 'HA DRIVE PASS')) { throw 'no HA DRIVE PASS (report.md and report.html in the run''s log dir name the parameter and the period; testing/hadrive.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'hapassword' {
            # Home Assistant and a device with its admin password on (issue
            # #1106, 2026-11-29): the config flow asks for the password and
            # keeps an app token, the catch-up runs with it, a revoked token
            # opens one re-authentication flow, the removal gives the token
            # back. The bench switches the password on with one of its own
            # and off again. -DriveArgs carries the bench's own arguments
            # (--integration <folder>). testing/hapassword.md.
            Invoke-Stage 'Home Assistant and the admin password: the app token' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18086:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'ha_password'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18086 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18086', '--dut-ip', $DutIp, '--pi', $BenchHost)
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\ha\ha_admin_password_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'ha_password' $out
                    if (-not ($out | Select-String -Quiet 'HA PASSWORD PASS')) { throw 'no HA PASSWORD PASS (a run that died leaves the password on: python tools\testbench\wifi\http_auth_bench.py --restore-only; testing/hapassword.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'hatls' {
            # Home Assistant and a device with its encrypted connection
            # (2026-12-05, item C5 of the EU cybersecurity list): the
            # integration keeps the SHA-256 of the unit's certificate at the
            # first contact and speaks https to that certificate only. Both
            # of the unit's servers ride the tunnel (port 80 and port 443):
            # the bench sets "plain http: Redirected", switches HTTPS off and
            # on again, and puts the web server's settings back as found.
            # The console capture goes to the bench: it counts the unit's E
            # lines. -DriveArgs carries the bench's own arguments
            # (--integration <folder>). testing/hatls.md.
            Invoke-Stage 'Home Assistant and the encrypted connection: the certificate kept' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18086:${DutIp}:80", '-L', "18443:${DutIp}:443", $BenchHost)
                $con = Start-ConsoleTail 'ha_tls'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18086/18443 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18086', '--tls', 'localhost:18443', '--dut-ip', $DutIp, '--pi', $BenchHost)
                    if ($con) { $benchArgs += @('--console', $con.Log) }
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\ha\ha_device_tls_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'ha_tls' $out
                    foreach ($m in ($out | Select-String -Pattern '^METRIC: ' )) { Add-Metric 'hatls' $m.Line }
                    if (-not ($out | Select-String -Quiet 'HA TLS PASS')) { throw 'no HA TLS PASS (a run that died may leave plain http sent on or HTTPS off: python tools\testbench\ha\ha_device_tls_bench.py --restore-only with the two tunnels up; testing/hatls.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'hasleep' {
            # Home Assistant and the sleep requests (2026-12-01, Ali: Home
            # Assistant keeps the device awake, puts it to sleep, puts it to
            # sleep with a wake time, and knows that it goes to sleep). The
            # integration's side of `sleepapi`, on a real Home Assistant on
            # rpi001 and the bench unit: the Keep awake switch holds a lease
            # on the device, the unit sleeps seconds after it is switched
            # off and Home Assistant says `asleep` within seconds of that,
            # `wican.sleep` with a wake time comes back as timer_wake, the
            # button's refusal reads in plain words, and a keep-awake asked
            # for while the unit sleeps is set at its first push. The supply
            # moves; two planned restarts and three wakes. -DriveArgs
            # carries the bench's own arguments (--integration <folder>).
            # testing/hasleep.md.
            Invoke-Stage 'Home Assistant and the sleep requests' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18088:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18088 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18088', '--dut-ip', $DutIp, '--pi', $BenchHost)
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\ha\ha_sleep_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'ha_sleep' $out
                    if (-not ($out | Select-String -Quiet '^HA SLEEP PASS')) { throw 'no HA SLEEP PASS (the integration on the Pi without the sleep requests? pass -DriveArgs ''--integration <folder>''; the ECU sim v2 supply answering? testing/hasleep.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'tspublic' {
            # Tailscale against the canonical public rig (issue #1024,
            # 2026-10-31): ts_public_soak.sh brings headscale and a real peer
            # up on betty with the public Tailscale DERP map, joins the DUT
            # over the Pi's NAT, runs six relay-only subnet requests through
            # rekey, the peer's-own-address legs (2026-11-09: a second peer
            # that opens its session itself, both peers away past the key
            # lifetime, the DUT's request to that peer's own address again),
            # then the direct path and a 3 min RAM/health soak.
            # Exact settings restoration and scoped teardown are mandatory.
            # Management goes through the Pi, so no SSH tunnel is needed here.
            Invoke-Stage 'Tailscale on the public rig' {
                $con = Start-ConsoleTail 'ts_public'
                try {
                    $env:DUT_IP = $DutIp
                    # Git Bash, named by path: a bare `bash` on this PC is WSL's, which
                    # cannot open a C:/ path; and forward slashes, a backslashed path
                    # loses its separators in bash
                    $gitBash = @("$env:ProgramFiles\Git\bin\bash.exe", "$env:LOCALAPPDATA\Programs\Git\bin\bash.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
                    if (-not $gitBash) { throw 'Git Bash not found (Git for Windows; the IDF portable git on PATH has no bash)' }
                    $sh = "$repo\tools\testbench\vpn\ts_public_soak.sh" -replace '\\', '/'
                    if ($Component -eq 'stop-dial') {
                        $env:TS_STOP_DIAL = '1'
                        try {
                            $out = & $gitBash $sh 'up' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                            $rc = $LASTEXITCODE
                            Save-StageLog 'ts_public_up' $out
                            if ($rc -ne 0) { throw 'Tailscale fixture setup failed' }
                            # the bench reads the client's stop lines from the console
                            # capture: the device's 16 KB log ring is rewritten within
                            # seconds of a Tailscale reconnect (the relay map alone)
                            $benchArgs = @('--dut', $DutIp)
                            if ($con) { $benchArgs += @('--console', $con.Log) }
                            $out = & $script:BenchPy -u "$repo\tools\testbench\vpn\ts_derp_stop_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                            $rc = $LASTEXITCODE
                            Save-StageLog 'ts_derp_stop' $out
                            if ($rc -ne 0 -or -not ($out | Select-String -Quiet '^TS DERP STOP PASS$')) { throw 'no TS DERP STOP PASS (Tailscale stopped while its relay misbehaves); see ts_derp_stop.log' }
                            $script:note = 'TS DERP STOP PASS'
                        } finally {
                            $out = & $gitBash $sh 'down' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                            $rc = $LASTEXITCODE
                            Save-StageLog 'ts_public_down' $out
                            if ($rc -ne 0) { throw 'Tailscale fixture restoration failed' }
                        }
                        return
                    }
                    $out = & $gitBash $sh 'run' "$SoakMinutes" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    $rc = $LASTEXITCODE
                    Save-StageLog 'ts_public' $out
                    if ($rc -ne 0 -or -not ($out | Select-String -Quiet '^TS PUBLIC PASS$')) {
                        throw 'Tailscale public bench or its teardown failed; see ts_public.log'
                    }
                } finally {
                    Remove-Item Env:TS_STOP_DIAL -ErrorAction SilentlyContinue
                    Remove-Item Env:DUT_IP -ErrorAction SilentlyContinue
                    Stop-ConsoleTail $con
                }
            }
        }
        'garage' {
            # The garage story with the ESPNetLink (2026-10-12): the home
            # WiFi is the P4 bench AP, away is the dongle's LTE with the VPN
            # to betty, then home again; the data path is judged at a
            # receiver on betty by the source address of every POST. The
            # bench opens its own tunnel to the DUT and probes the console
            # itself (optional: only g10 needs it), so the stage holds
            # neither. The default legs in usb_rndis with VPN variant A; the
            # other runs are by hand (--mode wifi_modem, --vpn B, --only g9
            # or g11).
            Invoke-Stage 'ESPNetLink garage story' {
                $py = $script:BenchPy
                $out = & $py -u "$repo\tools\testbench\wifi\espnetlink_garage_bench.py" '--dut-ip' $DutIp '--pi' $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'espnetlink_garage' $out
                if (-not ($out | Select-String -Quiet 'ESPNL GARAGE (PARTIAL )?PASS')) { throw 'no ESPNL GARAGE PASS (the P4 daemon up? betty reachable? the dongle on the connector? the DUT on the bench AP?)' }
            }
        }
        'espnleasy' {
            # The easy-setup surfaces (2026-10-13): the bench opens its own
            # tunnel to the DUT through the Pi and drives the P4 bench AP for
            # the away leg (e3), so the stage holds neither; --no-away by
            # hand when the daemon is down.
            Invoke-Stage 'ESPNetLink easy setup' {
                $py = $script:BenchPy
                $out = & $py -u "$repo\tools\testbench\usb\espnetlink_easy_bench.py" '--dut-ip' $DutIp '--pi' $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'espnetlink_easy' $out
                if (-not ($out | Select-String -Quiet 'ESPNL EASY BENCH (PARTIAL )?PASS')) { throw 'no ESPNL EASY BENCH PASS (the P4 daemon up? the dongle on the connector? the DUT on the bench AP?)' }
            }
        }
        'espnlapn' {
            # The carrier settings relay in the USB modes (2026-10-28): the
            # bench opens its own tunnel to the DUT through the Pi and reads
            # the dongle's side through the WiCAN's ACM bridge; it restores
            # the APN as found. The dongle's LTE is down while the bench APN
            # is on it: not alongside an LTE bench.
            Invoke-Stage 'ESPNetLink carrier relay' {
                $py = $script:BenchPy
                $out = & $py -u "$repo\tools\testbench\usb\espnetlink_apn_bench.py" '--dut-ip' $DutIp '--pi' $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'espnetlink_apn' $out
                foreach ($m in ($out | Select-String -Pattern '^METRIC ' )) { Add-Metric 'espnetlink_apn' $m.Line }
                if (-not ($out | Select-String -Quiet 'ESPNL APN RELAY PASS')) { throw 'no ESPNL APN RELAY PASS (the dongle on the connector in a USB mode? usb_acm_cli console on? the DUT on the bench AP?)' }
            }
        }
        'abrp' {
            # The ABRP rows of data_destinations against the REAL Iternio API
            # (2026-10-13): the api_key checked from the PC, host routes on
            # the Pi to Iternio's addresses for the run (the bench subnet has
            # no internet path by itself), three rows every 5 s (the key as a
            # query parameter, as the Authorization header, a wrong key), the
            # counters over the window, the Test button, Iternio's
            # get_telemetry as the witness when internal/abrp_credentials.json
            # holds a user token (without one the refusal path only: the bench
            # says PARTIAL PASS), the originals restored. Nothing secret is
            # printed; the credentials file is gitignored.
            Invoke-Stage 'ABRP live' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\abrp_live_bench.py" '--dut' 'localhost:18081' '--pi' $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'abrp_live' $out
                    if (-not ($out | Select-String -Quiet 'ABRP LIVE (PARTIAL )?PASS')) { throw 'no ABRP LIVE PASS (internal/abrp_credentials.json present? the DUT on the bench AP? the Pi reaches the LAN router?)' }
                    if ($out | Select-String -Quiet 'ABRP LIVE PARTIAL PASS') { Write-Host 'bench: PARTIAL, no user token in internal/abrp_credentials.json: the refusal path only' -ForegroundColor Yellow }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'logclock' {
            # Log timestamps that survive the clock's history (issue #984,
            # 2026-10-13): an SNTP actor on the Pi (UDP 123, a transient
            # systemd unit) steps the DUT's clock forwards and backwards
            # while the logger writes; the journal, the markers, the
            # re-based rows, the relative formats, the unsynced boot after
            # a PSU power cycle (`rtc --forget`), the re-base tool. Two
            # planned restarts for the settings plus one for the format
            # change, one power cycle. Needs the ECU sim v2 supply.
            Invoke-Stage 'Log clock' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\log_clock_bench.py" '--dut' 'localhost:18081' '--pi' $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'log_clock' $out
                    if (-not ($out | Select-String -Quiet 'LOG CLOCK (PARTIAL )?PASS')) { throw 'no LOG CLOCK PASS (the DUT on the bench AP? the Pi can bind UDP 123? the ECU sim v2 supply?)' }
                    if ($out | Select-String -Quiet 'LOG CLOCK PARTIAL PASS') { Write-Host 'bench: PARTIAL (a leg skipped)' -ForegroundColor Yellow }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'lognames' {
            # The data logger's name table (issue #1107, 2026-11-29): 400
            # new names all held and written, the table filled to its cap
            # and 50 names beyond (counted, said once, the fault latched),
            # a plain restart that frees the names while records queued
            # behind the paused gate keep theirs. The names come from the
            # console (`logger names`): no car, no simulator. Three planned
            # restarts; the settings, the files and the faults go back.
            Invoke-Stage 'Log names' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\log_names_bench.py" '--dut' 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'log_names' $out
                    if (-not ($out | Select-String -Quiet 'LOG NAMES PASS')) { throw 'no LOG NAMES PASS (the DUT on the bench AP? an SD card in the slot?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'logexport' {
            # The export route and a card with many log files (2026-12-15,
            # a user's Store and forward that stopped after a few days): 80
            # files are uploaded beside the logger's own, the export is
            # walked from the start and from a kept cursor, and every file
            # on the card must be served in the order of the names, also
            # once the folder's order is another one. Until 6.0.0-beta.18
            # a request listed the first 64 files of the folder and the
            # file being written was not among them. No car, no simulator.
            # Two planned restarts; the settings and the files go back.
            Invoke-Stage 'Log export' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\log_export_bench.py" '--dut' 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'log_export' $out
                    if (-not ($out | Select-String -Quiet 'LOG EXPORT PASS')) { throw 'no LOG EXPORT PASS (the DUT on the bench AP? an SD card in the slot? testing/logexport.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'logburst' {
            # The data logger under a burst of CAN frames right after a
            # restart (2026-12-03): 8 rounds of a planned restart and three
            # bursts of 20000 frames from the console (`logger frametest`).
            # Every burst is queued, the unit stays on its boot, nothing is
            # dropped and the round's files hold all 60000 frames once, in
            # the order they were queued. 6.0.0-beta.15 to beta.17 restarted
            # in about half of such boots (a cache line written to the PSRAM
            # chip while the other core used it). No car, no simulator. Ten
            # planned restarts; the settings and the files go back.
            Invoke-Stage 'Log burst' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\log_burst_bench.py" '--dut' 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'log_burst' $out
                    if (-not ($out | Select-String -Quiet 'LOG BURST PASS')) { throw 'no LOG BURST PASS (the DUT on the bench AP? an SD card in the slot?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'logsleep' {
            # The data logger and a sleep (issue #1128, 2026-12-10): the unit
            # does not log while it sleeps. Rules write 14 rows a second (asleep
            # they no longer fire: none has `asleep`). A sleep by request
            # and one by voltage: the sleep entry closes the logger's intake
            # and the stop writes what was queued, so the row a rule writes
            # at `sleeping` and every row before it are on the card when the
            # unit goes down, no row is stamped inside the sleep, and the
            # rows go on after the wake. With the queue of 2048 rows full
            # awake (filled behind the logger's gate) a restart comes back
            # with the count of the boot before on /api/logger and in the
            # log, and the file holds one marker row with the number of rows
            # missing in front of the first row kept. No car, no PCAN; the
            # supply moves in the voltage leg. Five planned restarts (two of
            # them wakes); the settings, the files and the supply go back.
            # -DriveArgs carries the bench's own arguments (--only L2,L3,
            # --keep <folder>).
            Invoke-Stage 'Log sleep gap' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081')
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\system\log_sleep_gap_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'log_sleep_gap' $out
                    if (-not ($out | Select-String -Quiet '^LOG SLEEP GAP (PARTIAL )?PASS')) { throw 'no LOG SLEEP GAP PASS (the DUT on the bench AP? an SD card in the slot? the ECU sim v2 supply answering? testing/logsleep.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'logrestart' {
            # The last log lines before a planned restart (2026-12-10). The
            # log manager's hook queues a line and a task of low priority
            # writes the queue to the sinks; restart_tracker_restart() logged
            # `restarting: <reason>/<source>` and restarted at once, so that
            # line and whatever was queued in front of it left with the
            # queue: the log ring the next boot reads, and the console,
            # ended before the lines that say why. Seen at every wake from a
            # sleep (nothing else runs there, so the restart is quick); a
            # restart from the web UI kept its line only because stopping
            # WiFi takes long enough. The tracker now waits for the log
            # (log_manager_flush(), RESTART_TRACKER_LOG_FLUSH_MS at the
            # most). The bench restarts by request and sleeps by request
            # with a wake time, and reads the ring as soon as the unit
            # answers: the lines in front of the last boot mark. No setting
            # changes, no supply moves; five planned restarts, three of them
            # wakes. -DriveArgs carries the bench's own arguments
            # (--restarts 2, --wakes 5, --sleep 30).
            Invoke-Stage 'Log before a restart' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081')
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\system\log_restart_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'log_restart' $out
                    if (-not ($out | Select-String -Quiet '^LOG RESTART PASS')) { throw 'no LOG RESTART PASS (the DUT on the bench AP? above the wake voltage, so that it comes back at its time? testing/logrestart.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'sleepclock' {
            # The system clock across the first nap of a boot (issue #1127,
            # 2026-12-10): the first light sleep turned the RTC slow
            # counter's ticks of the whole uptime into time with the period
            # measured at boot, and the wall clock jumped by the RC
            # oscillator's error over that uptime (5.3 s after 8 minutes on
            # the bench, 2 hours after 2.2 days in the report), with no step
            # recorded. The bench reads the wall clock against the uptime
            # before a sleep by request, and again from the wake's restart
            # record, which is stamped inside the sleep; then the step the
            # boot after the wake takes from the RTC chip. The stage begins
            # with a sleep of its own: the oscillator's period is measured
            # at the boot, so a unit that restarts warm has next to no
            # error to show, and one that wakes (every unit in a car) has.
            # Then 10 minutes awake (the bench waits). No setting changes;
            # two planned restarts (two wakes). -DriveArgs carries the
            # bench's own arguments (--min-uptime 900, --cool 120).
            Invoke-Stage 'Sleep clock' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081')
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\system\sleep_clock_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'sleep_clock' $out
                    if (-not ($out | Select-String -Quiet '^SLEEP CLOCK PASS')) { throw 'no SLEEP CLOCK PASS (the DUT on the bench AP? above the wake voltage, so that it comes back at its time? testing/sleepclock.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'sleepalert' {
            # The battery alerts (2026-12-10, Ali): "Warn me when the battery
            # is low" (off by default) and the notice of the battery
            # protection, to MQTT and Home Assistant. Awake: one message a
            # minute under the level, once per fall, and the push says so
            # within seconds. Asleep: the same fall wakes the unit for a
            # short wake that sends and sleeps again within 45 s; under the
            # floor (11.9 V for 5 min) one wake hands out the protection's
            # notice, then silence. A wake that cannot deliver lasts the
            # limit and the warning goes out at the next wake allowed, with
            # the reading and the time of when it happened. With the switch
            # off nothing wakes the unit; the note is written all the same.
            # Home Assistant is the bench's stand-in on the Pi; what the unit
            # does asleep is read from the supply's current and the broker.
            # No car, no PCAN. About 45 minutes, a dozen wakes; the settings
            # and the supply go back. -DriveArgs carries the bench's own
            # arguments (--only A,BC,D,E).
            Invoke-Stage 'Sleep alert' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081', '--pi', $BenchHost)
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\sleep\sleep_alert_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'sleep_alert' $out
                    if (-not ($out | Select-String -Quiet '^SLEEP ALERT (PARTIAL )?PASS')) { throw 'no SLEEP ALERT PASS (the DUT on the bench AP? its MQTT on the Pi''s broker? the ECU sim v2 supply answering? testing/sleepalert.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'sleeprules' {
            # Rules while the unit sleeps (2026-12-10, Ali): a rule runs
            # asleep only with its switch, and wakes the car only with the
            # second one. The PUT refuses the combinations that make no
            # sense. Asleep a logger rule writes a row a minute without a
            # wake (the same rule without the switch writes none); a rule
            # that sends is kept, wakes the unit at once for the first of a
            # sleep and then once per `wake_gap_min`, the newest firing
            # only; under the floor it gets no wake, a rule on
            # `battery.protect` gets the one, and what was kept goes out at
            # the next wake. A rule that may wake the car gets a wake in
            # which the OBD chip answers (ATRV: no car needed) and none
            # under `car_wake_mv`. What the unit does asleep is read from
            # the supply's current and the broker. About 40 minutes; the
            # settings, the files and the supply go back. -DriveArgs carries
            # the bench's own arguments (--only S23,S4).
            Invoke-Stage 'Sleep rules' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081', '--pi', $BenchHost)
                    if ($DriveArgs) { $benchArgs += ($DriveArgs -split '\s+' | Where-Object { $_ }) }
                    $out = & $py -u "$repo\tools\testbench\sleep\sleep_rules_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'sleep_rules' $out
                    if (-not ($out | Select-String -Quiet '^SLEEP RULES (PARTIAL )?PASS')) { throw 'no SLEEP RULES PASS (the DUT on the bench AP? its MQTT on the Pi''s broker? an SD card in the slot? testing/sleeprules.md)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'logdbfile' {
            # The data logger and a database file that is not its own
            # (2026-12-03, the EN 18031 list's item G2): the logger goes on
            # in a file it wrote (also one an earlier firmware wrote), and a
            # file with a trigger, with a trigger that calls a function of
            # the SQLite port, with a view in a table's place, or one that
            # asks for the write-ahead log is set aside, its readable rows
            # copied out, the fault latched, and the frames go into a file
            # of the logger's own. No SQL from a file on the card runs. No
            # car, no simulator.
            # Two planned restarts; the settings, the files and the fault go
            # back.
            Invoke-Stage 'Log database file' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\log_dbfile_bench.py" '--dut' 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'log_dbfile' $out
                    if (-not ($out | Select-String -Quiet 'LOG DBFILE PASS')) { throw 'no LOG DBFILE PASS (the DUT on the bench AP? an SD card in the slot? the unit''s clock valid?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'sdformat' {
            # The SD card format from the API (2026-10-25): the slot's state
            # as found, an unreadable card reported by what it holds with no E
            # line, the refusals, the format behind the typed phrase and the
            # mount after it (a file round trip), the boot after, then the real
            # page in Chrome through the same tunnel. The format legs run only
            # with -SdFormat (the card is erased) and a card WiCAN cannot read
            # in the slot; PARTIAL otherwise.
            Invoke-Stage 'SD card format' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $benchArgs = @('--dut', 'localhost:18081')
                    if ($SdFormat) { $benchArgs += '--format' }
                    $out = & $py -u "$repo\tools\testbench\system\sdcard_format_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'sdcard_format' $out
                    if (-not ($out | Select-String -Quiet 'SD FORMAT (PARTIAL )?PASS')) { throw 'no SD FORMAT PASS (the DUT on the bench AP? a card in the slot?)' }
                    if ($out | Select-String -Quiet 'SD FORMAT PARTIAL PASS') { Write-Host 'bench: PARTIAL (the format legs need an unreadable card and -SdFormat)' -ForegroundColor Yellow }
                    # the real page in Chrome through the same tunnel, against what the device says
                    $ui = & node "$repo\tools\testbench\system\sdcard_ui_check.mjs" 'http://127.0.0.1:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'sdcard_ui' $ui
                    if (-not ($ui | Select-String -Quiet 'SD CARD UI PASS')) { throw 'no SD CARD UI PASS' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'obdfw' {
            # The OBD chip firmware update (issue #1023, 2026-10-28; no
            # forced rewrite since 2026-11-01): the packaged image and the
            # current list, the console command, force refused, a POST on a
            # chip at the packaged version = nothing to do, the same and an
            # older image from a file = nothing to do, the .22 image written
            # under a higher file name (the version is the name), the boot
            # that leaves the .22 chip alone, the packaged update lifting it
            # with the fresh bring-up, a file stream cut by a restart and
            # recovered by the next boot, a sleep test typed mid-stream that
            # waits for the update. Runs ON rpi001 (the ws_cli bridge over
            # the bench AP); the images come from the synced components
            # tree (obd_chip_manager/obd_fw).
            Invoke-Stage 'OBD chip firmware update' {
                $benchArgs = ' --fw-dir components/obd_chip_manager/obd_fw'
                if ($SkipSleep) { $benchArgs += ' --skip-sleep' }
                $out = Invoke-Bench "cd ~/wican && python3 -u tools/testbench/obd/obd_fw_bench.py $DutIp$benchArgs"
                Save-StageLog 'obd_fw' $out
                if (-not ($out | Select-String -Quiet 'OBD FW PASS')) { throw 'no OBD FW PASS (the DUT on the bench AP? the ws_cli bridge? auto_update on?)' }
            }
        }
        'chipprompt' {
            # The OBD chip firmware prompt of Quick Setup's vehicle step
            # (2026-11-08): the chip put on V2.3.22 (the V2.3.22 image under
            # a higher file name), the step opened in Chrome through the
            # bench's own tunnel to the DUT, the popup, Update and continue,
            # the progress, Done, the chip on the packaged version; then the
            # closed-popup banner leg. Node + Playwright + Chrome on this PC
            # (the Playwright devDependency of tools/webui_preview).
            Invoke-Stage 'OBD chip firmware prompt' {
                $outDir = Join-Path $script:logDir 'chip_prompt'
                $out = & node "$repo\tools\testbench\obd\chip_prompt_bench.mjs" $outDir --dut $DutIp --legs unplug,prompt,banner,status 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'chip_prompt' $out
                if (-not ($out | Select-String -Quiet 'CHIP PROMPT PASS')) { throw 'no CHIP PROMPT PASS (the DUT on the bench AP? Chrome and the Playwright devDependency of tools/webui_preview? the V2.3.22 image in the components tree?)' }
            }
        }
        'chipguard' {
            # The OBD chip's firmware update, guarded (2026-11-21, GitHub
            # issue #1075): accepted only in a start that began with the
            # power coming on, AutoPID and everybody else off the chip from
            # the update's first step until the chip is up again, a warm
            # start and a closed protocol ahead of the write. The bench puts
            # the chip on V2.3.22, restarts (the request refused, 409 with
            # power_cycle), takes the supply away for a minute, and runs the
            # page's request in the power-on start with AutoPID watched.
            # From this PC: the tunnel to the DUT, the simulator's supply.
            Invoke-Stage 'OBD chip update guard' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\chip_guard_bench.py" --dut 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'chip_guard' $out
                    if (-not ($out | Select-String -Quiet '^CHIP GUARD PASS')) { throw 'no CHIP GUARD PASS (the DUT on the bench AP? the simulator''s supply? the V2.3.22 image in the components tree?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'carname' {
            # The car's name in the header (2026-11-10): the Status page in
            # Chrome through the bench's own tunnel; the stored name of the
            # current car in the pill and on the tab, a rename staged into
            # Submit (nothing sent before it), one planned restart, the name
            # stored; the name as found goes back the same way.
            Invoke-Stage 'car name in the header' {
                $outDir = Join-Path $script:logDir 'car_name'
                $out = & node "$repo\tools\testbench\system\car_name_bench.mjs" $outDir --dut $DutIp 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'car_name' $out
                if (-not ($out | Select-String -Quiet 'CAR NAME PASS')) { throw 'no CAR NAME PASS (the DUT on the bench AP? a current car in the vehicle store? Chrome and the Playwright devDependency of tools/webui_preview?)' }
            }
        }
        'canfilters' {
            # The CAN filters of Automate (2026-11-14): the list the web UI
            # got on Vehicle Specific and Custom PIDs, and the firmware's
            # half of it (a filter follows its tab's switch, Test for a
            # filter). The PC's PCAN puts the frames on the unit's bus (the
            # bench finds the channel by listening: the adapter's plugs may
            # be swapped), ECU sim v2 is the car. The unit's own page runs
            # in Chrome through the same tunnel. The tables and the autopid
            # settings are put back; four planned restarts.
            Invoke-Stage 'CAN filters: the windows, Test, the page, the switches' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $outDir = Join-Path $script:logDir 'can_filters'
                    $out = & $py -u "$repo\tools\testbench\obd\can_filters_bench.py" --dut 'localhost:18081' --out $outDir 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'can_filters' $out
                    if (-not ($out | Select-String -Quiet '^CAN FILTERS PASS')) { throw 'no CAN FILTERS PASS (the PCAN on the unit''s bus? ECU sim v2 answering on its USB link? the DUT on the bench AP? Chrome and the Playwright devDependency of tools/webui_preview for the page leg?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'tablechange' {
            # A reading asked from the tables before is not stored once the
            # tables were replaced (2026-12-11): the poller asks outside its
            # lock, and a reply that came in behind a table change was stored
            # at the old row's position, which may be another parameter of the
            # new table. ECU sim v2 is the car (it answers 010C); nothing
            # sends the CAN ID the bench's filter waits for. The tables and
            # the autopid settings are put back.
            Invoke-Stage 'a reading of replaced tables is dropped' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $outDir = Join-Path $script:logDir 'table_change'
                    $out = & $py -u "$repo\tools\testbench\obd\table_change_bench.py" --dut 'localhost:18081' --out $outDir 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'table_change' $out
                    if (-not ($out | Select-String -Quiet '^TABLE CHANGE PASS')) { throw 'no TABLE CHANGE PASS (ECU sim v2 answering 010C? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'destnets' {
            # The networks a sender is active on (2026-11-08, Ali): a
            # destination and the Home Assistant webhook restricted to a
            # network the station is not on wait (on_network false, the laps
            # counted as network skips, nothing at the receiver, the ring's
            # line), restricted to the station's own network they deliver;
            # the Pi's receiver over ssh, five planned restarts, the settings
            # back as found. PC-side through the tunnel.
            Invoke-Stage 'Destinations and webhook: active on' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\dest_networks_bench.py" --dut localhost:18081 --pi $BenchHost --pi-ip 10.42.1.1 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'dest_networks' $out
                    if (-not ($out | Select-String -Quiet 'DEST NETWORKS PASS')) { throw 'no DEST NETWORKS PASS (the DUT on the bench AP? the Pi reachable over ssh? port 8199 on the Pi free, or the main destinations receiver up?)' }
                } finally {
                    if ($tunnel -and -not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'destrules' {
            # Data destinations: when to send (2026-12-14, Ali; from a field
            # report: with the engine off the device kept sending the last
            # values every period). Four HTTP rows at once (no rule, only
            # while the car answers, only when a value changed, both) against
            # the Pi's receiver while the simulator answers, one value moves,
            # it goes silent and answers again. PC-side: the DUT through the
            # tunnel, the simulator at its NCM address; two planned restarts,
            # the simulator and the settings back as found.
            Invoke-Stage 'Destinations: when to send' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\system\dest_rules_bench.py" --dut localhost:18081 --pi $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'dest_rules' $out
                    if (-not ($out | Select-String -Quiet 'DEST RULES PASS')) { throw 'no DEST RULES PASS (a firmware with the rules on the DUT? the DUT on the bench AP? the Pi reachable over ssh? ECU sim v2 answering on its USB link and polled by AutoPID?)' }
                } finally {
                    if ($tunnel -and -not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'imushake' {
            # The motion sensor against a motor that shakes the unit on
            # command (2026-12-15, Ali: a XIAO ESP32-S3 with an LRA motor as
            # part of the rig). The IMU shaker plays knocks, a burst and a
            # drive and keeps a record of them; the bench holds the unit's
            # imu.bump and imu.motion events and its accelerometer against
            # that record. PC-side: the DUT through the tunnel, the shaker on
            # its own USB port (found by its USB serial number); two planned
            # restarts (the sensor applies its settings at a start), the
            # settings back as found. The shaker alone, without the unit:
            # python tools\testbench\imu\imu_shaker_check.py
            Invoke-Stage 'Motion sensor: shaken on command' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $extra = @(if ($DriveArgs) { $DriveArgs -split '\s+' | Where-Object { $_ } })
                    $out = & $py -u "$repo\tools\testbench\imu\imu_shake_bench.py" --dut localhost:18081 @extra 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'imu_shake' $out
                    if (-not ($out | Select-String -Quiet 'IMU SHAKE PASS')) { throw 'no IMU SHAKE PASS (the shaker on its USB port: python tools\testbench\imu\imu_shaker_check.py? its motor fixed flat and tight to the unit''s case? the DUT on the bench AP? a quiet desk?)' }
                } finally {
                    if ($tunnel -and -not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'imulive' {
            # The motion sensor's live data (2026-12-16, a user's request for
            # the gyro and a fast stream): off as shipped, then 50 and 200
            # samples a second over /ws/imu counted against the unit's own
            # counters, the ranges, level. PC-side: the DUT through the
            # tunnel, nothing is moved; three planned restarts, the settings
            # back as found. -DriveArgs '--asleep': only the leg of a unit
            # that sleeps (about 6 min, the simulator's supply).
            Invoke-Stage 'Motion sensor: live data' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    # @( ) around it: one word alone would be splatted letter by letter
                    $extra = @(if ($DriveArgs) { $DriveArgs -split '\s+' | Where-Object { $_ } })
                    $con = Start-ConsoleTail 'imu_live'
                    try {
                        $out = & $py -u "$repo\tools\testbench\imu\imu_live_bench.py" --dut localhost:18081 @extra 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    } finally { Stop-ConsoleTail $con }
                    Save-StageLog 'imu_live' $out
                    foreach ($m in ($out | Select-String '^METRIC (\S+)=(\S+) (\S+)')) { Add-Metric $m.Matches[0].Groups[1].Value ([double]$m.Matches[0].Groups[2].Value) $m.Matches[0].Groups[3].Value }
                    if (-not ($out | Select-String -Quiet 'IMU LIVE PASS')) { throw 'no IMU LIVE PASS (the DUT on the bench AP? lying still? see the log)' }
                } finally {
                    if ($tunnel -and -not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'bleimu' {
            # The same live data over Bluetooth: FFF9 and FFFA (2026-12-16).
            # Runs ON the Pi (UB500 + bleak) via ble_pi_run.py; 3 planned
            # restarts (configure, 200 a second, restore); the restore stage
            # always runs.
            Invoke-Stage 'live bleimu (the motion sensor''s live data over Bluetooth)' {
                $py = $script:BenchPy
                $out = & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_imu_pi.py --dut $DutIp --stage configure 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_imu_pi.py --stage ble 2>&1 | ForEach-Object { Write-Host $_; $_ }
                $out += & $py -u "$repo\tools\testbench\ble\ble_pi_run.py" ble_imu_pi.py --stage restore 2>&1 | ForEach-Object { Write-Host $_; $_ }
                Save-StageLog 'live_bleimu' $out
                foreach ($m in ($out | Select-String '^METRIC (\S+)=(\S+) (\S+)')) { Add-Metric $m.Matches[0].Groups[1].Value ([double]$m.Matches[0].Groups[2].Value) $m.Matches[0].Groups[3].Value }
                if (-not ($out | Select-String -Quiet '^BLE IMU PASS')) { throw 'no BLE IMU PASS (UB500 present? the link up? see the log)' }
                if (-not ($out | Select-String -Quiet '^BLE IMU RESTORED')) { throw 'the settings were NOT put back (see the log)' }
                $script:note = 'BLE IMU PASS'
            }
        }
        'canselftest' {
            # The CAN self-test and the chip diagnostics (issue #1023,
            # 2026-10-28): the routes behind the two System > Maintenance
            # cards against the real chip and the bench bus: the self-test
            # with the simulator's broadcast as found and flipped (PASS both
            # ways, the bus reported live or silent), the chip configuration
            # report, the wire tools on a healthy chip, the cached version on
            # /api/obd_chip. PC-side: the DUT through the tunnel, the
            # simulator at its NCM address; the simulator is put back as found.
            Invoke-Stage 'CAN self-test and chip diagnostics' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    # the .22 leg (the outdated warning, Ali 2026-10-28): the
                    # V2.3.22 image still sits in the components tree beside
                    # the packaged .24; without it the bench says so and skips
                    $fw22 = $null
                    foreach ($r in (Get-ComponentRoots)) {
                        $cand = "$r\components\obd_chip_manager\obd_fw\V2.3.22.txt"
                        if (Test-Path $cand) { $fw22 = $cand; break }
                    }
                    $benchArgs = @('--dut', 'localhost:18081')
                    if ($fw22) { $benchArgs += @('--fw22', $fw22) } else { Write-Host 'bench: no obd_chip_manager/obd_fw/V2.3.22.txt in the components tree: the .22 leg is skipped' }
                    $out = & $py -u "$repo\tools\testbench\can\can_selftest_bench.py" @benchArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'can_selftest' $out
                    if (-not ($out | Select-String -Quiet 'CAN SELFTEST PASS')) { throw 'no CAN SELFTEST PASS (the DUT on the bench AP? ECU sim v2 answering on its USB link? the chip up?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'attpstore' {
            # The OBD chip's protocol store (issue #1023, 2026-11-01): the
            # chip's memory function is ON after every reset and wrote every
            # protocol switch a request answered on into its EEPROM-backed
            # store, RAM-only ATTP or not (the MEB profile: seven writes per
            # poll cycle, the store rated for 10k); the driver sends ATM0 at
            # the bring-up and ahead of every switch on the request path.
            # PC-side through the tunnel, the simulator flipped between
            # 11-bit and 29-bit ids, the store read back through an ATZ; the
            # console beside it for the bring-up's `memory off` line.
            Invoke-Stage 'OBD chip protocol store' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'attp_store'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\attp_store_bench.py" --dut localhost:18081 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'attp_store' $out
                    if (-not ($out | Select-String -Quiet 'ATTP STORE PASS')) { throw 'no ATTP STORE PASS (the DUT on the bench AP? ECU sim v2 answering on its USB link on 500 kbit/s? the chip up? an image without the fix reads the other protocol)' }
                } finally {
                    Stop-ConsoleTail $con
                    if ($con -and (Test-Path $con.Log)) {
                        $mem = @(Select-String -Path $con.Log -Pattern 'started: chip .*memory (off|on)' | ForEach-Object { $_.Line })
                        if ($mem.Count -gt 0) { Write-Host "console: $($mem.Count) bring-up line(s), the last: $($mem[-1] -replace '^.*obd_chip: ', '')" -ForegroundColor DarkGray }
                    }
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'obdbringup' {
            # The OBD chip's bring-up (2026-11-02, Ali): the warm start
            # (ATWS in place of the ATZ whose answer carried junk bytes on
            # every third software restart) and the PP 0F guard (ATPPS read
            # at every bring-up, the pair written back only on a difference).
            # Since 2026-11-11 also the start-up firmware check's order: with
            # AutoPID on (switched on for the leg) the check has the chip
            # before AutoPID's first request. PC-side through the tunnel; the
            # console beside it for the bring-up lines; 11 planned restarts.
            Invoke-Stage 'OBD chip bring-up' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'obd_bringup'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\obd_bringup_bench.py" --dut localhost:18081 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'obd_bringup' $out
                    if (-not ($out | Select-String -Quiet 'OBD BRINGUP PASS')) { throw 'no OBD BRINGUP PASS (the DUT on the bench AP? the chip up? the /ws/obd bridge? an image before 2026-11-02 reads "soft ATZ" and has no pp_restores)' }
                } finally {
                    Stop-ConsoleTail $con
                    if ($con -and (Test-Path $con.Log)) {
                        $lines = @(Select-String -Path $con.Log -Pattern 'warm start \(ATWS\)|started: chip .*memory (off|on)|soft reset not confirmed|PP 0F reads' | ForEach-Object { $_.Line })
                        if ($lines.Count -gt 0) { Write-Host "console: $($lines.Count) bring-up line(s), the last: $($lines[-1] -replace '^.*obd_chip: ', '')" -ForegroundColor DarkGray }
                    }
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'sleepword' {
            # The OBD chip's sleep word and the PPSW repair (2026-11-07, Ali,
            # after the sleep-path review against 4.52p): STSLEEP0 before the
            # PowerEn pin at the entry and at every re-sleep (the pin alone
            # works only through the vendor's PPSW function), the re-sleep's
            # reset by command (a pulse and 1.5 s until 2026-11-12), and
            # VTPPSW10 acknowledged, settled 600 ms and read back before the
            # reset (an ATZ since 2026-11-12). The stand-in's
            # PowerEn value is 2F (a rising edge wakes, nothing sleeps): 0F
            # is a LOW-level WAKE, and our own pin woke that chip at every
            # entry (the chip's STSLLT said so); FF is refused by the chip.
            # PC-side through the tunnel; the bench holds
            # the console itself (it types `sleep test` there), so no
            # console tail beside it.
            Invoke-Stage 'OBD chip sleep word' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    if (-not (Test-Path $script:logDir)) { New-Item -ItemType Directory -Force $script:logDir | Out-Null }
                    $out = & $py -u "$repo\tools\testbench\obd\obd_sleep_word_bench.py" --dut localhost:18081 --port auto --log-dir "$script:logDir" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'obd_sleep_word' $out
                    if (-not ($out | Select-String -Quiet 'OBD SLEEP WORD PASS')) { throw 'no OBD SLEEP WORD PASS (the DUT on the bench AP? the chip up? COM254 free and the USB-C on the PC? an image before 2026-11-07 has no sleep word: six re-sleeps and a recovery reboot on the stand-in)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'chipwake' {
            # Issue 1023, the device killer (2026-11-12): the OBD chip is
            # never reset inside one of its own boots. The chip tidies its
            # store in the first boot behind every 264 store writes; a reset
            # inside that tidying destroys the store, and every wake used to
            # pulse the reset 300 ms behind the sleep pin, right where it
            # starts. A real sleep and wake, then the same with the chip's
            # store filled first (only behind a clean first leg: a regression
            # of the guard must cost the chip nothing). PC-side through the
            # tunnel; the bench holds the console itself (it types `sleep
            # test` there), so no console tail beside it.
            Invoke-Stage 'OBD chip wake (issue 1023)' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    if (-not (Test-Path $script:logDir)) { New-Item -ItemType Directory -Force $script:logDir | Out-Null }
                    $wakeArgs = @('--dut', 'localhost:18081', '--port', 'auto', '--log-dir', "$script:logDir")
                    if ($SkipTidy) { $wakeArgs += '--skip-tidy' }
                    $out = & $py -u "$repo\tools\testbench\obd\chip_wake_bench.py" @wakeArgs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'chip_wake' $out
                    if (-not ($out | Select-String -Quiet 'CHIP WAKE PASS')) { throw 'no CHIP WAKE PASS (the DUT on the bench AP? the chip up? the console port free and the USB-C on the PC? an image before 2026-11-12 pulses the chip''s reset inside its wake-up boot: the bench stops at its first check and does not put such an image through a wake)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'sleeptrig' {
            # The OBD chip's own sleep triggers, switched off (2026-11-07,
            # Ali): the thresholds the bring-up stores (STSLVLW/STSLVLS,
            # STSLUIT) must have no effect while STSLVL and STSLU are off,
            # before they are dropped from the provisioning. PC-side through
            # the tunnel with the ECU sim v2 supply; the console tail beside
            # it for the boot lines; one planned restart.
            Invoke-Stage 'OBD chip sleep triggers' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'obd_sleep_triggers'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $extra = @()
                    if ($UartSilence) { $extra += @('--uart-silence', '25') }
                    if ($ProvisionLeg) { $extra += @('--provision-leg') }
                    if ($OnlyProvision) { $extra += @('--only-provision') }
                    $out = & $py -u "$repo\tools\testbench\obd\obd_sleep_triggers_bench.py" --dut localhost:18081 --psu-port auto @extra 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'obd_sleep_triggers' $out
                    if (-not ($out | Select-String -Quiet 'OBD SLEEP TRIGGERS PASS')) { throw 'no OBD SLEEP TRIGGERS PASS (the ECU sim v2 supply? sleep enabled with its defaults so the device stays awake through the 12.5 V leg? the chip up?)' }
                } finally {
                    Stop-ConsoleTail $con
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'connections' {
            # The Connections page's bridges on the real device (2026-10-29,
            # the field report of 2026-10-28, internal/unable-to-save-config:
            # a device whose bridge list carried rows to servers that no
            # longer existed could not save any settings page, nor remove
            # the rows, and latched a fault at every start): a bridge and
            # its new TCP server in ONE submit, the server taken away under
            # the bridge (one W line, no fault, /api/bridges says why, the
            # list still saves), then the page in Chrome through the same
            # tunnel: nothing staged on open, the stranded row shown with
            # the missing server named and removable, its removal and a new
            # connection from the card, each one Submit.
            Invoke-Stage 'Connections: bridges and their jacks' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    if (-not (Test-Path $script:logDir)) { New-Item -ItemType Directory -Force $script:logDir | Out-Null }
                    $out = & $py -u "$repo\tools\testbench\system\connections_bench.py" '--dut' 'localhost:18081' '--ui' '--out' "$($script:logDir)\connections_ui" 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'connections' $out
                    if (-not ($out | Select-String -Quiet 'CONNECTIONS PASS')) { throw 'no CONNECTIONS PASS (the DUT on the bench AP? a disabled server slot to borrow? Chrome and the webui_preview Playwright for the page leg?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'usbgps' {
            # A USB GPS receiver is read by default (issue #978, 2026-10-11):
            # the console switch off (a fresh install), the receiver on the
            # connector read as NMEA from boot, the fix when the sky allows,
            # the gps_ parameters and the HA push's gps block, the USB GPS
            # receiver switch off = ignored, back on; then the USB page's
            # card, the two switches and the Status row in Chrome through
            # the same tunnel.
            Invoke-Stage 'USB GPS receiver' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\usb_gps_bench.py" '--dut' 'localhost:18081' '--pi' $BenchHost 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'usb_gps' $out
                    if (-not ($out | Select-String -Quiet 'USB GPS PASS')) { throw 'no USB GPS PASS (the u-blox on the connector? the DUT on the bench AP?)' }
                    $ui = & node "$repo\tools\testbench\usb\usb_gps_ui_check.mjs" 'http://127.0.0.1:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'usb_gps_ui' $ui
                    if (-not ($ui | Select-String -Quiet 'USB GPS UI PASS')) { throw 'no USB GPS UI PASS' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'cargps' {
            # The car's own GPS as a position source (2026-12-11, components
            # pull requests 19 and 20 with wican-fw 1117): the PC's PCAN puts
            # two frames on the unit's bus (the bench finds the channel by
            # listening), two CAN filters of the table read them as GPS_LAT,
            # GPS_LON and the optional values, ECU sim v2 stays the car. The
            # order of the sources (usb_acm_cli.gps_sources), what is no
            # position, the refusals of a list the unit cannot read, and the
            # unit's own page in Chrome through the same tunnel. The tables
            # and the settings are put back; three or four planned restarts.
            Invoke-Stage 'The car''s GPS: the fix, the order of the sources, the page' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $outDir = Join-Path $script:logDir 'car_gps'
                    $out = & $py -u "$repo\tools\testbench\obd\car_gps_bench.py" --dut 'localhost:18081' --out $outDir 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'car_gps' $out
                    if (-not ($out | Select-String -Quiet '^CAR GPS PASS')) { throw 'no CAR GPS PASS (a build with the gps_sources setting? the PCAN on the unit''s bus? ECU sim v2 answering on its USB link? the DUT on the bench AP? Chrome and the Playwright devDependency of tools/webui_preview for the page leg?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'dtcdb' {
            # DTC databases read where they are stored (2026-12-11, components
            # pull request 22): a database of 10,000 codes in flash and on
            # the SD card, the lookup and the search with their times, the
            # scan report's descriptions against the flash worker's job
            # count, the eight places, the refusals, files on the card that
            # nobody stored through the route, dtc_desc() in a script. ECU
            # sim v2 is the car for the scan. The bench's databases are
            # removed, the settings and the simulator's codes put back; two
            # planned restarts.
            Invoke-Stage 'DTC databases: flash and the card, the times, the report' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $outDir = Join-Path $script:logDir 'dtc_db_store'
                    $out = & $py -u "$repo\tools\testbench\obd\dtc_db_store_bench.py" --dut 'localhost:18081' --out $outDir 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'dtc_db_store' $out
                    if (-not ($out | Select-String -Quiet '^DTC DB STORE PASS')) { throw 'no DTC DB STORE PASS (ECU sim v2 answering on its USB link? an SD card in the unit? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'grouprules' {
            # A group held by a rule, and the car's-bus filters read by the
            # CAN interface (2026-12-11, after components pull request 21,
            # which was not merged): the PC's PCAN sends the car's "power
            # mode" frame on the unit's bus, a CAN filter reads it and a
            # while rule with hold_s and fresh_s switches a group; then
            # filters_via_can: silence with every group off, one frame that
            # starts the polling, ten frames sent once each. The tables and
            # the settings are put back; four planned restarts.
            Invoke-Stage 'A group held by a rule, the car''s-bus filters by the CAN interface' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $outDir = Join-Path $script:logDir 'group_rules'
                    $out = & $py -u "$repo\tools\testbench\obd\group_rules_bench.py" --dut 'localhost:18081' --out $outDir 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'group_rules' $out
                    if (-not ($out | Select-String -Quiet '^GROUP RULES PASS')) { throw 'no GROUP RULES PASS (the PCAN on the unit''s bus? ECU sim v2 answering on its USB link? the DUT on the bench AP?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'usbdetach' {
            # A warm restart in the USB device role drops off the bus first
            # (2026-10-17, from the ESPNetLink bench of 2026-10-16): the DUT's
            # USB-C cabled to this PC, role device / class ncm (one planned
            # restart when it was host), the PC's view of the device through
            # PnP, the warm restarts with the link up: the path to the DUT gone
            # within 5 s of each request, back, the link answers, software resets
            # only; the internal heap before and after. Leaves the DUT in the
            # device role: the connector mux returns to the CH342 at power-on
            # only (TESTING.md), so the restore is the bench's --restore-host
            # by hand (role host + a PSU power cycle).
            Invoke-Stage 'USB restart detach' {
                $py = $script:BenchPy
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'usbdetach'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\usb\usb_detach_bench.py" '--dut' 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'usb_detach' $out
                    if (-not ($out | Select-String -Quiet 'USB DETACH PASS')) { throw 'no USB DETACH PASS (the DUT cabled to this PC? the DUT on the bench AP?)' }
                } finally {
                    Stop-ConsoleTail $con
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                }
            }
        }
        'crashnote' {
            # The crash note, the stored crash report and the crash-loop
            # brake on the production firmware (TASK_crash_note.md,
            # TASK_crash_loop_brake.md; ~10 min in two stages, each ending
            # with a PSU power cycle that leaves the DUT as found).
            # Stage 1 (~4 min, 4 crashes on purpose, 1 planned restart): the
            # bench types `restart_tracker --panic`, `--panic=fault` (twice)
            # and `--panic=wdt` on the DUT's console and judges what the next
            # boot says about each: the note against the console's own panic
            # text, the decoded function names, the log line, the ONE small
            # NVS write that stores a crash that is news and the zero writes
            # of the same crash again, the report word for word after a power
            # cycle. Stage 2 (~6 min, 4 crashes, a forced sleep): three quick
            # crashes in a row park the device (console line, HTTP silent,
            # supply current against the firmware's own sleep mode), the park
            # ends by the bench's timer, the next quick crash parks at once,
            # a power cycle is a fresh start. Both hold the console
            # themselves (they type there), so no console tail beside them.
            $py = $script:BenchPy
            foreach ($stage in @(
                    @{ Name = 'crash note'; Script = 'crash_note_bench.py'; Log = 'crash_note'; Verdict = 'CRASH NOTE PASS' },
                    @{ Name = 'crash park'; Script = 'crash_park_bench.py'; Log = 'crash_park'; Verdict = 'CRASH PARK PASS' })) {
                Invoke-Stage $stage.Name {
                    $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                    try {
                        Start-Sleep -Seconds 3
                        if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                        $out = & $py -u "$repo\tools\testbench\system\$($stage.Script)" 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                        Save-StageLog $stage.Log $out
                        if (-not ($out | Select-String -Quiet "^$($stage.Verdict)")) { throw "no $($stage.Verdict)" }
                    } finally {
                        if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    }
                }
            }
        }
        'eutruck' {
            # End to end on an EU truck (TASK_j1939_wwh.md phase 7, ~6 min,
            # 10 DUT restarts): the PCAN adapter plays WWH-OBD ECUs AND a
            # J1939 network in one process (actors/pcan_wwh_ecu.py --truck),
            # the DUT walks the wizard's path from an OBD-II car to the truck,
            # the stored car is made current on the truck's bus (the bus guard
            # looks again), and back; the ECU simulator is the ACK source and
            # the car. Second stage (leg x5): the tables' own protocol
            # commands and resets on the truck's bus, judged at the truck.
            Invoke-Stage 'EU truck end to end' {
                $py = $script:BenchPy
                $actorLogs = Join-Path $repo 'test-reports\logs'
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'eu_truck_e2e'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\eu_truck_e2e_bench.py" 'localhost:18081' '--logdir' $actorLogs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'eu_truck_e2e' $out
                    if (-not ($out | Select-String -Quiet '^EU TRUCK E2E PASS')) { throw 'no EU TRUCK E2E PASS (PCAN wired? ECU sim v2 answering on its USB link? PCAN channel 1 on its DB9 J2?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
            Invoke-Stage 'EU truck: the tables own protocols' {
                $py = $script:BenchPy
                $actorLogs = Join-Path $repo 'test-reports\logs'
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'eu_truck_tables'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\eu_truck_e2e_bench.py" 'localhost:18081' '--only' 'x5' '--logdir' $actorLogs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'eu_truck_tables' $out
                    if (-not ($out | Select-String -Quiet '^EU TRUCK E2E PARTIAL PASS')) { throw 'no EU TRUCK E2E PARTIAL PASS for leg x5' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'wwh' {
            # OBD over UDS as an autopid dialect (TASK_j1939_wwh.md phase 3,
            # ~10 min, about 14 DUT restarts). Runs on the PC: the PCAN
            # adapter is the vehicle (actors/pcan_wwh_ecu.py) and its log is
            # the wire's side of every check; ECU sim v2 (its REST over the
            # USB network link) is the ACK source and the OBD-II car of the last
            # leg. The actor's logs land beside the stage log.
            Invoke-Stage 'WWH-OBD (ISO 27145 / J1979-2)' {
                $py = $script:BenchPy
                $actorLogs = Join-Path $repo 'test-reports\logs'
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'wwh_obd'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\wwh_obd_bench.py" 'localhost:18081' '--logdir' $actorLogs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'wwh_obd' $out
                    if (-not ($out | Select-String -Quiet 'WWH OBD PASS')) { throw 'no WWH OBD PASS (PCAN wired? ECU sim v2 answering on its USB link? PCAN channel 1 on its DB9 J2?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'j1939' {
            # The J1939 listener on the native CAN bus (TASK_j1939_wwh.md
            # phase 4) and AutoPID on a J1939 vehicle (phase 5). Runs on the
            # PC: the PCAN adapter is the truck (actors/pcan_j1939_truck.py),
            # the ECU simulator (ECU sim v2, its REST over the USB network link) only acknowledges.
            # Three stages: the listener bench (~3 min, 4 DUT restarts),
            # counter conservation at 250k and 500k up to line rate (~9 min,
            # 3 restarts), then AutoPID on the truck (~10 min, 7 restarts;
            # the obd0 ELM bridge is tunnelled too for its app leg).
            # ($actorLogs, not $logdir: this block runs in the script's scope
            # and PowerShell names are case-insensitive; `$logdir = ...` here
            # replaced $script:logDir, and this kind's stage logs landed
            # outside the run's folder until 2026-10-04.)
            $py = $script:BenchPy
            $actorLogs = Join-Path $repo 'test-reports\logs'
            Invoke-Stage 'J1939 listener' {
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'j1939_listener'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\can\j1939_bench.py" 'localhost:18081' '--logdir' $actorLogs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j1939_listener' $out
                    if (-not ($out | Select-String -Quiet '^J1939 PASS')) { throw 'no J1939 PASS (PCAN wired? ECU sim v2 answering on its USB link? PCAN channel 1 on its DB9 J2?)' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
            Invoke-Stage 'J1939 conservation' {
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", $BenchHost)
                $con = Start-ConsoleTail 'j1939_conservation'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (port 18081 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\can\j1939_conservation_test.py" 'localhost:18081' 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j1939_conservation' $out
                    if (-not ($out | Select-String -Quiet '^J1939 CONSERVATION PASS')) { throw 'no J1939 CONSERVATION PASS' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
            Invoke-Stage 'AutoPID J1939' {
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18082:${DutIp}:35000", $BenchHost)
                $con = Start-ConsoleTail 'autopid_j1939'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18082 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\obd\autopid_j1939_bench.py" 'localhost:18081' '--elm' 'localhost:18082' '--logdir' $actorLogs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'autopid_j1939' $out
                    if (-not ($out | Select-String -Quiet '^AUTOPID J1939 PASS')) { throw 'no AUTOPID J1939 PASS' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
            # phase 6: the node talks (address claim, requests, DM2 / the
            # clear, the transport protocol as a destination); 18083 is the
            # J2534 TCP port, a bare tester connection = the diagnostics hold
            Invoke-Stage 'J1939 active' {
                $tunnel = Start-Process -FilePath 'ssh' -PassThru -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes', '-L', "18081:${DutIp}:80", '-L', "18083:${DutIp}:6809", $BenchHost)
                $con = Start-ConsoleTail 'j1939_active'
                try {
                    Start-Sleep -Seconds 3
                    if ($tunnel.HasExited) { throw "no tunnel to the DUT through $BenchHost (ports 18081/18083 busy?)" }
                    $out = & $py -u "$repo\tools\testbench\can\j1939_active_bench.py" 'localhost:18081' '--diag' 'localhost:18083' '--logdir' $actorLogs 2>&1 | ForEach-Object { Write-Host $_; $_ }
                    Save-StageLog 'j1939_active' $out
                    if (-not ($out | Select-String -Quiet '^J1939 ACTIVE PASS')) { throw 'no J1939 ACTIVE PASS' }
                } finally {
                    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -Confirm:$false }
                    Stop-ConsoleTail $con
                }
            }
        }
        'all'    {
            # NOTE: live/perf are separate runs - after `all` the DUT is left
            # with the last test app, not the composed main (TESTING.md).
            Invoke-Stage 'host suites' { Invoke-HostSuites $null }
            foreach ($c in $targets) { Invoke-Stage "target $c" { Invoke-TargetApp $c } }
            # the WiFi hardware suite closed this run until 2026-11-18; it is
            # not run on the P4 rig (see Invoke-HilSuite) and says so here
            Invoke-Stage 'wifi HIL suite' { $script:note = 'SKIP (not run: the suite predates the P4 bench access point, TESTING.md)' }
        }
    } }
} finally {
    Write-Report
    if ($script:benchLockOwner) {
        & $script:BenchPy "$repo\tools\testbench\lib\bench_lock.py" release --owner $script:benchLockOwner --host $BenchHost 2>&1 | ForEach-Object { Write-Host "bench lock: $_" -ForegroundColor DarkGray }
    }
}
if ($script:anyFail) { Write-Host 'RESULT: FAIL' -ForegroundColor Red; exit 1 }
if ($What -ne 'list') { Write-Host 'RESULT: PASS' -ForegroundColor Green }
