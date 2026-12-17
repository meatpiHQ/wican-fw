# One-shot WiCAN Pro build (and optional flash) with the exact environment
# the firmware needs. Run from a NATIVE PowerShell window:
#
#   .\build.ps1                    # build only (a PLAIN build: no first-use
#                                  # rules, so the benches need no password)
#   .\build.ps1 -Release           # the build that is RELEASED (since
#                                  # 6.0.0-beta.19): the same configuration plus
#                                  # the first-use rules (CONFIG_WICAN_SETUP_REQUIRED:
#                                  # the admin password is mandatory, the setup
#                                  # with the button), into build\. The tracked
#                                  # sdkconfig is not touched; the one this build
#                                  # used is build\sdkconfig.release.
#   .\build.ps1 -Flash COM12       # build + flash at 460800
#   .\build.ps1 -Clean             # idf.py fullclean first (after env/path
#                                  # changes - the CMake cache pins paths)
#   .\build.ps1 -Idf 6.0.2         # build with ESP-IDF v6.0.2 (C:\esp\v6.0.2) instead
#                                  # of the default 6.1 (the default since 6.0.0-beta.5,
#                                  # 2026-10-27); switching the IDF needs a fresh
#                                  # build\ (delete it: -Clean runs the OTHER idf's
#                                  # fullclean on a foreign cache)
#   .\build.ps1 -Bench             # a BENCH build into build_bench\: the release
#                                  # configuration plus the MQTT bench surface
#                                  # (CONFIG_WICAN_MQTT_BENCH_SURFACE). Never a
#                                  # release image. build\ and the tracked
#                                  # sdkconfig are not touched.
#   .\build.ps1 -SetupRequired     # what -Release builds, into build_setup\ (for
#                                  # the benches of those rules: firstpw, factory).
#                                  # build\ and the tracked sdkconfig are not
#                                  # touched. Not together with -Bench.
#   .\build.ps1 -BenchKey          # the release configuration plus the bench PC's
#                                  # own signing key as a trusted one
#                                  # (CONFIG_WICAN_FW_BENCH_KEY_DIGEST), into
#                                  # build_signed\: the image checks firmware
#                                  # signatures (item D1). Never a release image.
#                                  # The key is made at the first use, outside
#                                  # every repository (tools\fw_sign.py bench-key).
#                                  # Not together with -Bench or -SetupRequired.
#
# A release image names no bench signing key: every build ends by reading its
# own image for one (tools\fw_sign.py marker) and FAILS when a plain build
# carries it. -BenchKey expects it.
#
# The MQTT bench surface (main\main_bench.c) is no part of a released image
# since 2026-12-03: whoever may publish on the broker could make the unit
# publish a burst, fetch an address and store the answer as a file. A plain
# .\build.ps1 therefore ends by reading its own image and FAILS when it finds
# the surface's topics in it (tools\bench_surface.py): the option was left on
# in sdkconfig. -Bench expects them.
#
# Why this script exists (each of these has burned a session):
#  - MEATPI_COMPONENTS_PATH must point at the live meatpi-components tree.
#    Until 2026-10-29 CMake's own search took the STALE components/meatpi
#    clone first (the build then failed on newer components, espnetlink_link
#    etc.); the search now starts at the dev layout's live tree and that
#    clone is gone, but this script still names the tree outright.
#  - Git Bash / MSYS: idf.py prints "MSys/Mingw is no longer supported",
#    builds NOTHING and still exits 0 - a flash then re-writes the OLD
#    binary. This script refuses to run there.
#  - Flashing needs the IDF venv's esptool (v5 flags) at 460800 only, and
#    goes through build\flash_args so it always takes the image of THIS
#    build (the file name changes with every commit, old ones pile up).

param(
    [string]$Flash = "",
    [switch]$Clean,
    [ValidateSet('6.0.2', '6.1', '6.1.1')][string]$Idf = '6.1',  # the ESP-IDF to build with (6.1 since 6.0.0-beta.5, 2026-10-27; 6.0.2 stays installed, 6.1.1 is installed beside them since 2026-12-05)
    [switch]$Bench,                                      # a bench build with the MQTT bench surface, into build_bench\
    [switch]$Release,                                    # the build that is released: with the first-use rules (the admin password mandatory), into build\
    [switch]$SetupRequired,                              # a build with the first-use rules (the admin password mandatory), into build_setup\
    [switch]$BenchKey                                    # a build that trusts the bench PC's signing key, into build_signed\
)

$ErrorActionPreference = "Stop"

if ($env:MSYSTEM) {
    Write-Error "Run this from native PowerShell, not Git Bash/MSYS (MSYSTEM=$env:MSYSTEM): idf.py builds nothing there while still exiting 0."
}

# ---- ESP-IDF environment (-Idf 6.0.2, 6.1 or 6.1.1) --------------------------
# The installs share the tool versions below (xtensa esp-15.2.0_20251204,
# ninja 1.12.1, cmake 4.0.3, ccache 4.12.1); what differs is the IDF tree,
# its Python environment and the ROM file set (esp-rom-elfs 20241011 for
# 6.0.2 and 6.1, 20260528 for 6.1.1, installed 2026-12-05). The v6.1
# installer put its venv under tools\python\v6.1 (python 3.11), which v6.1's
# own export.ps1 does not find (it expects python_env\idf6.1_py3.10_env), so
# this script sets the paths itself for all of them, as it always did for
# 6.0.2. Ver is what ESP_IDF_VERSION gets: ESP-IDF's own activation sets
# major.minor ("6.1" for 6.1.1); the two older rows keep the word they
# always had.
$idfEnvs = @{
    '6.0.2' = @{ Path = 'C:\esp\v6.0.2\esp-idf'; Venv = 'C:\Espressif\tools\python\v6.0.2\venv'; Alt = 'C:\Espressif\tools\python_env\idf6.0_py3.10_env'; Rom = '20241011'; Ver = '6.0.2' }
    '6.1'   = @{ Path = 'C:\esp\v6.1\esp-idf';   Venv = 'C:\Espressif\tools\python\v6.1\venv';   Alt = ''; Rom = '20241011'; Ver = '6.1' }
    '6.1.1' = @{ Path = 'C:\esp\v6.1.1\esp-idf'; Venv = 'C:\Espressif\tools\python\v6.1.1\venv'; Alt = ''; Rom = '20260528'; Ver = '6.1' }
}
$idfEnv = $idfEnvs[$Idf]
$env:IDF_PATH                     = $idfEnv.Path
$env:IDF_TOOLS_PATH               = 'C:\Espressif'
# The IDF venv, or its stand-in: on 2026-10-19 the 6.0.2 venv's base
# interpreter (C:\Espressif\tools\python\python.exe) vanished, so its launcher
# prints "No Python at ..." and runs nothing. A second environment with IDF's
# own requirements (idf_tools.py install-python-env, the Store python 3.10)
# was made beside it and is used while the launcher is dead.
$idfVenv = $idfEnv.Venv
$venvRuns = $false
try { $null = & "$idfVenv\Scripts\python.exe" -c 'pass' 2>$null; $venvRuns = ($LASTEXITCODE -eq 0) } catch { $venvRuns = $false }
if (-not $venvRuns) {
    $alt = $idfEnv.Alt
    if ($alt -and (Test-Path "$alt\Scripts\python.exe")) {
        Write-Host "build: the IDF $Idf venv does not run (its base interpreter is missing); using $alt" -ForegroundColor Yellow
        $idfVenv = $alt
    } else {
        Write-Error "build: no IDF $Idf python environment runs ($idfVenv is dead$(if ($alt) { " and $alt is absent" }))"
    }
}
$env:IDF_PYTHON_ENV_PATH          = $idfVenv
$env:IDF_PYTHON_CHECK_CONSTRAINTS = 'no'
$env:ESP_IDF_VERSION              = $idfEnv.Ver
$env:ESP_ROM_ELF_DIR              = "C:\Espressif\tools\esp-rom-elfs\$($idfEnv.Rom)\"
"build: ESP-IDF $Idf at $env:IDF_PATH (python $idfVenv)"
$env:PATH = "$idfVenv\Scripts;" +
            'C:\Espressif\tools\ninja\1.12.1;C:\Espressif\tools\cmake\4.0.3\bin;' +
            'C:\Espressif\tools\xtensa-esp-elf\esp-15.2.0_20251204\xtensa-esp-elf\bin;' +
            'C:\Espressif\tools\ccache\4.12.1\ccache-4.12.1-windows-x86_64;' +
            'C:\Espressif\tools\idf-git\2.34.2\cmd;' + $env:PATH

# ---- the live components tree (REQUIRED) ----------------------------------
$env:MEATPI_COMPONENTS_PATH = 'C:\Users\Ali\Desktop\Projects\project_wican\wican-fw-dev\components\meatpi-components\components'
if (-not (Test-Path (Join-Path $env:MEATPI_COMPONENTS_PATH 'espnetlink_link'))) {
    Write-Error "MEATPI_COMPONENTS_PATH looks wrong: $env:MEATPI_COMPONENTS_PATH (no espnetlink_link in it)"
}

Set-Location $PSScriptRoot

# ---- the build directory: build\ (a release image) or build_bench\ ----------
# A bench build has its own directory and its own copy of the configuration,
# written new at every run from the tracked sdkconfig plus the one option, so
# it follows the release configuration and never changes it. The option is
# NOT passed as a CMake -D into build\: a cache keeps such a value, and the
# next plain build would carry the bench surface without a word.
#
# build\ itself holds two kinds of build: a plain one and, with -Release, the
# one that is released (the first-use rules on top, build\sdkconfig.release).
# The configuration is therefore named at every run, the tracked one too: the
# CMake cache keeps the last value, and a plain build after a release build
# would otherwise go on with the rules on.
if ($Release -and ($Bench -or $SetupRequired -or $BenchKey)) { Write-Error "-Release is a build of its own: not together with -Bench, -SetupRequired or -BenchKey" }
$buildName = if ($Bench) { 'build_bench' } elseif ($SetupRequired) { 'build_setup' } elseif ($BenchKey) { 'build_signed' } else { 'build' }
# before a configuration is written: fullclean empties the directory
if ($Clean -and (Test-Path (Join-Path $PSScriptRoot "$buildName\CMakeCache.txt"))) {
    python "$env:IDF_PATH\tools\idf.py" -B $buildName fullclean
    if ($LASTEXITCODE -ne 0) { Write-Error "fullclean failed" }
}
$idfArgs = @('-B', $buildName, '-D', "SDKCONFIG=$((Join-Path $PSScriptRoot 'sdkconfig') -replace '\\', '/')")
if ($Release) {
    $relDir = Join-Path $PSScriptRoot $buildName
    if (-not (Test-Path $relDir)) { $null = New-Item -ItemType Directory $relDir }
    $relCfg = Join-Path $relDir 'sdkconfig.release'
    $cfg = Get-Content (Join-Path $PSScriptRoot 'sdkconfig') | Where-Object { $_ -notmatch 'CONFIG_WICAN_SETUP_REQUIRED' }
    $cfg += 'CONFIG_WICAN_SETUP_REQUIRED=y'
    # no BOM (Kconfig reads the first line as text) and LF, as idf.py writes it
    [System.IO.File]::WriteAllText($relCfg, (($cfg -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    $idfArgs = @('-B', $buildName, '-D', "SDKCONFIG=$($relCfg -replace '\\', '/')")
    Write-Host "build: the RELEASE build into $buildName\ (the first-use rules are ON: a bench without a credential gets 401 from this image)" -ForegroundColor Yellow
}
if ($Bench) {
    $buildName = 'build_bench'
    $benchDir = Join-Path $PSScriptRoot $buildName
    if (-not (Test-Path $benchDir)) { $null = New-Item -ItemType Directory $benchDir }
    $benchCfg = Join-Path $benchDir 'sdkconfig'
    $cfg = Get-Content (Join-Path $PSScriptRoot 'sdkconfig') | Where-Object { $_ -notmatch 'CONFIG_WICAN_MQTT_BENCH_SURFACE' }
    $cfg += 'CONFIG_WICAN_MQTT_BENCH_SURFACE=y'
    # no BOM (Kconfig reads the first line as text) and LF, as idf.py writes it
    [System.IO.File]::WriteAllText($benchCfg, (($cfg -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    $idfArgs = @('-B', $buildName, '-D', "SDKCONFIG=$($benchCfg -replace '\\', '/')")
    Write-Host "build: BENCH build into $buildName\ (the MQTT bench surface is ON: never publish this image)" -ForegroundColor Yellow
}
if ($SetupRequired) {
    if ($Bench) { Write-Error "-SetupRequired and -Bench are two builds: ask for one" }
    # the same way as the bench build: its own directory, its configuration
    # written new at every run from the tracked sdkconfig plus the one option
    $buildName = 'build_setup'
    $setupDir = Join-Path $PSScriptRoot $buildName
    if (-not (Test-Path $setupDir)) { $null = New-Item -ItemType Directory $setupDir }
    $setupCfg = Join-Path $setupDir 'sdkconfig'
    $cfg = Get-Content (Join-Path $PSScriptRoot 'sdkconfig') | Where-Object { $_ -notmatch 'CONFIG_WICAN_SETUP_REQUIRED' }
    $cfg += 'CONFIG_WICAN_SETUP_REQUIRED=y'
    [System.IO.File]::WriteAllText($setupCfg, (($cfg -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    $idfArgs = @('-B', $buildName, '-D', "SDKCONFIG=$($setupCfg -replace '\\', '/')")
    Write-Host "build: into $buildName\ with the first-use rules ON (the admin password is mandatory: a bench without a credential gets 401 from this image)" -ForegroundColor Yellow
}
if ($BenchKey) {
    if ($Bench -or $SetupRequired) { Write-Error "-BenchKey, -Bench and -SetupRequired are three builds: ask for one" }
    # the same way again: its own directory, its configuration written new at
    # every run from the tracked sdkconfig plus the one option. The digest
    # names the bench PC's key (public); the key file stays where the tool
    # keeps it, outside every repository.
    $benchDigest = (python (Join-Path $PSScriptRoot 'tools\fw_sign.py') bench-key | Select-Object -Last 1)
    if ($LASTEXITCODE -ne 0 -or $benchDigest -notmatch '^[0-9a-f]{64}$') { Write-Error "no bench signing key (tools\fw_sign.py bench-key said: $benchDigest)" }
    $buildName = 'build_signed'
    $signedDir = Join-Path $PSScriptRoot $buildName
    if (-not (Test-Path $signedDir)) { $null = New-Item -ItemType Directory $signedDir }
    $signedCfg = Join-Path $signedDir 'sdkconfig'
    $cfg = Get-Content (Join-Path $PSScriptRoot 'sdkconfig') | Where-Object { $_ -notmatch 'CONFIG_WICAN_FW_BENCH_KEY_DIGEST' }
    $cfg += "CONFIG_WICAN_FW_BENCH_KEY_DIGEST=`"$benchDigest`""
    [System.IO.File]::WriteAllText($signedCfg, (($cfg -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    $idfArgs = @('-B', $buildName, '-D', "SDKCONFIG=$($signedCfg -replace '\\', '/')")
    Write-Host "build: into $buildName\ with the bench signing key $($benchDigest.Substring(0, 16))... trusted (the image refuses an unsigned upload unless developer mode is on: never publish this image)" -ForegroundColor Yellow
}

python "$env:IDF_PATH\tools\idf.py" @idfArgs build
if ($LASTEXITCODE -ne 0) { Write-Error "build failed (exit $LASTEXITCODE)" }

# sanity: did ninja actually produce a fresh binary? The image name carries
# the git describe (build\wican-fw_obd_pro_<tag>.bin - root CMakeLists.txt),
# so resolve it from build\project_description.json; older images from
# earlier commits stay in build\ and are listed so nobody flashes one by hand.
$bin = python (Join-Path $PSScriptRoot 'tools\fw_bin.py') $buildName
if ($LASTEXITCODE -ne 0 -or -not $bin) { Write-Error "no current image in $buildName\ (see tools\fw_bin.py output above)" }
# The signed copy of a release sits beside the image (<image>.signed.bin,
# tools\release_sign.py). After a build that changed the image it is another
# build's: the tool removes it here, so nothing tests or publishes it. One
# that is still this image stays, and is not an older image.
$signedBin = Join-Path (Split-Path $bin) ([System.IO.Path]::GetFileNameWithoutExtension($bin) + '.signed.bin')
if (Test-Path $signedBin) {
    python (Join-Path $PSScriptRoot 'tools\release_sign.py') --status $bin
}
$stale = Get-ChildItem (Join-Path $PSScriptRoot $buildName) -Filter 'wican-fw*.bin' | Where-Object { $_.FullName -ne $bin -and $_.FullName -ne $signedBin }
foreach ($s in $stale) { Write-Warning "older image left in $buildName\: $($s.Name) (flash_args does not use it; delete freely)" }
$age = (Get-Date) - (Get-Item $bin).LastWriteTime
"OK: $buildName\$(Split-Path $bin -Leaf) ($([math]::Round((Get-Item $bin).Length/1MB,2)) MB, written $([math]::Round($age.TotalMinutes,1)) min ago)"
if ($age.TotalMinutes -gt 30) {
    Write-Warning "the binary is older than this run should allow - the build may not have rebuilt anything it should have (check $buildName\.ninja_log)"
}

# the image itself says whether it carries the MQTT bench surface: a release
# build must not, a bench build must (else the option did not reach the build)
$want = if ($Bench) { 'present' } else { 'absent' }
python (Join-Path $PSScriptRoot 'tools\bench_surface.py') $bin --expect $want
if ($LASTEXITCODE -ne 0) {
    if ($Bench) { Write-Error "the bench build has no MQTT bench surface: CONFIG_WICAN_MQTT_BENCH_SURFACE did not reach it" }
    Write-Error "this image carries the MQTT bench surface and is NOT a release image: CONFIG_WICAN_MQTT_BENCH_SURFACE is set in sdkconfig (unset it; a bench image is built with .\build.ps1 -Bench)"
}

# and whether it names a bench signing key: a release build must not, a
# -BenchKey build must (else the option did not reach the build)
$wantKey = if ($BenchKey) { 'present' } else { 'absent' }
python (Join-Path $PSScriptRoot 'tools\fw_sign.py') marker $bin --expect $wantKey
if ($LASTEXITCODE -ne 0) {
    if ($BenchKey) { Write-Error "the build has no bench signing key: CONFIG_WICAN_FW_BENCH_KEY_DIGEST did not reach it" }
    Write-Error "this image trusts a BENCH signing key and is NOT a release image: CONFIG_WICAN_FW_BENCH_KEY_DIGEST is set in sdkconfig (empty it; such an image is built with .\build.ps1 -BenchKey)"
}

# and whether it has the first-use rules: the release build and -SetupRequired
# must, every other build must not (a bench without a password would be shut out)
$wantRules = if ($Release -or $SetupRequired) { 'present' } else { 'absent' }
python (Join-Path $PSScriptRoot 'tools\release_sign.py') --first-use $wantRules $bin
if ($LASTEXITCODE -ne 0) {
    if ($wantRules -eq 'present') { Write-Error "the build has no first-use rules: CONFIG_WICAN_SETUP_REQUIRED did not reach it" }
    Write-Error "this image has the first-use rules: CONFIG_WICAN_SETUP_REQUIRED is set in sdkconfig (unset it; the release build takes it from .\build.ps1 -Release)"
}

if ($Flash) {
    Set-Location (Join-Path $PSScriptRoot $buildName)
    python -m esptool --chip esp32s3 -p $Flash -b 460800 --before default-reset --after hard-reset write-flash "@flash_args"
    if ($LASTEXITCODE -ne 0) { Write-Error "flash failed on $Flash" }
    "OK: flashed on $Flash"
}
