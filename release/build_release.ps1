param(
    [string]$Version = '3.1.1',
    [string]$ReleaseBaseUrl = 'https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v',
    [string]$OutputManifestPath = '',
    [switch]$SkipAppBuild,
    [switch]$AppAndUpdaterOnly
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $projectRoot 'dist'
$appExe = Join-Path $dist 'SMWStreamTracker.exe'
$setupExe = Join-Path $dist "SMWStreamTracker_Setup_$Version.exe"
$updaterExe = Join-Path $dist "SMWStreamTracker_Update_$Version.exe"
$sourceZip = Join-Path $dist "SMWStreamTracker_Desktop_${Version}_Source.zip"
$checksumsPath = Join-Path $dist "SHA256SUMS_$Version.txt"
$manifestPath = if ($OutputManifestPath) {
    [IO.Path]::GetFullPath($OutputManifestPath)
} else {
    Join-Path $PSScriptRoot 'update_manifest.json'
}
$releaseNotesPath = Join-Path $PSScriptRoot 'RELEASE_NOTES.txt'
$runtimeRoot = Join-Path $dist 'runtime'

function Confirm-UnsignedArtifact([string]$Path) {
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne 'NotSigned') {
        throw "Expected an unsigned artifact, but $Path has signature status $($signature.Status)."
    }
}

function Confirm-AppStartup([string]$Path) {
    $probeRoot = Join-Path $env:TEMP ("SMWStreamTracker-StartupProbe-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $probeRoot | Out-Null
    $previousLocalAppData = $env:LOCALAPPDATA
    $process = $null
    try {
        $env:LOCALAPPDATA = $probeRoot
        $process = Start-Process -FilePath $Path -ArgumentList '--startup-check' -WindowStyle Hidden -PassThru
        if (-not $process.WaitForExit(30000)) {
            Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
            throw 'The packaged app startup check did not finish within 30 seconds. A hidden crash dialog or stuck startup thread may be blocking it.'
        }
        if ($process.ExitCode -ne 0) {
            throw "The packaged app failed its complete UI startup check with exit code $($process.ExitCode)."
        }
    }
    finally {
        $env:LOCALAPPDATA = $previousLocalAppData
        if (Test-Path -LiteralPath $probeRoot) {
            Remove-Item -LiteralPath $probeRoot -Recurse -Force
        }
    }
}

function Test-BuildPython([string]$PythonPath) {
    if (-not $PythonPath -or -not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
        return $false
    }
    & $PythonPath -c "import tkinter as tk; root=tk.Tk(); root.withdraw(); root.update_idletasks(); root.destroy()" 2>$null
    return $LASTEXITCODE -eq 0
}

function Resolve-BuildPython {
    $candidates = New-Object System.Collections.Generic.List[string]
    if ($env:SMW_BUILD_PYTHON) {
        $candidates.Add($env:SMW_BUILD_PYTHON)
    }

    # Prefer a normal python.org installation. The Windows embeddable/portable
    # distribution does not include a supported Tcl/Tk installation and can
    # produce an app that builds successfully but fails before its first window.
    $localPythonRoot = Join-Path $env:LOCALAPPDATA 'Programs\Python'
    if (Test-Path -LiteralPath $localPythonRoot) {
        Get-ChildItem -LiteralPath $localPythonRoot -Directory -Filter 'Python*' |
            Sort-Object Name -Descending |
            ForEach-Object {
                $candidates.Add((Join-Path $_.FullName 'python.exe'))
            }
    }
    $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        $candidates.Add($pythonCommand.Source)
    }

    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (Test-BuildPython $candidate) {
            return $candidate
        }
    }
    throw 'No Python installation with a working Tcl/Tk runtime was found. Install standard Python from python.org or set SMW_BUILD_PYTHON to its full path.'
}

function Stage-TclTkRuntime([string]$PythonPath) {
    $pythonRoot = (& $PythonPath -c "import sys; print(sys.base_prefix)").Trim()
    if ($LASTEXITCODE -ne 0 -or -not $pythonRoot) {
        throw 'Could not determine the selected Python runtime folder.'
    }
    $pythonTclRoot = Join-Path $pythonRoot 'tcl'
    $tclScriptRoot = Get-ChildItem -LiteralPath $pythonTclRoot -Directory |
        Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'init.tcl') } |
        Select-Object -First 1
    $tkScriptRoot = Get-ChildItem -LiteralPath $pythonTclRoot -Directory |
        Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'tk.tcl') } |
        Select-Object -First 1
    if (-not $tclScriptRoot -or -not $tkScriptRoot) {
        throw "Could not locate Tcl/Tk script libraries below $pythonTclRoot."
    }

    if (Test-Path -LiteralPath $runtimeRoot) {
        Remove-Item -LiteralPath $runtimeRoot -Recurse -Force
    }
    $runtimeTcl = Join-Path $runtimeRoot 'tcl'
    $runtimeTk = Join-Path $runtimeRoot 'tk'
    New-Item -ItemType Directory -Force -Path $runtimeTcl, $runtimeTk | Out-Null
    Copy-Item -Path (Join-Path $tclScriptRoot.FullName '*') -Destination $runtimeTcl -Recurse -Force
    Copy-Item -Path (Join-Path $tkScriptRoot.FullName '*') -Destination $runtimeTk -Recurse -Force

    $stagedInitTcl = Join-Path $runtimeTcl 'init.tcl'
    $stagedTkTcl = Join-Path $runtimeTk 'tk.tcl'
    if (-not (Test-Path -LiteralPath $stagedInitTcl) -or
        -not (Test-Path -LiteralPath $stagedTkTcl)) {
        throw 'The permanent Tcl/Tk runtime fallback was not staged correctly.'
    }

    # Remove any old local-only Tcl diagnostic block before packaging.
    $initTclText = [System.IO.File]::ReadAllText($stagedInitTcl)
    $diagnosticPattern = '(?m)^[ \t]*set __smw_tcl_log.*\r?\n^[ \t]*puts \$__smw_tcl_log.*\r?\n^[ \t]*close \$__smw_tcl_log.*\r?\n^[ \t]*unset __smw_tcl_log[ \t]*\r?\n'
    $initTclText = [System.Text.RegularExpressions.Regex]::Replace(
        $initTclText,
        $diagnosticPattern,
        ''
    )
    $utf8WithoutBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($stagedInitTcl, $initTclText, $utf8WithoutBom)
    if ($initTclText -match '__smw_tcl_log|tcl-init-log|C:/Users/|C:\\Users\\') {
        throw 'The staged Tcl startup file contains a local diagnostic or user-specific Windows path.'
    }
}

Set-Location $projectRoot
New-Item -ItemType Directory -Force -Path $dist | Out-Null

$sourceVersion = Select-String -LiteralPath (Join-Path $projectRoot 'SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER.py') -Pattern '^APP_VERSION = "([^\"]+)"$'
if (-not $sourceVersion -or $sourceVersion.Matches[0].Groups[1].Value -ne $Version) {
    throw "APP_VERSION does not match requested release $Version."
}
foreach ($scriptName in @('SMWStreamTrackerInstaller.iss', 'SMWStreamTrackerUpdater.iss')) {
    $scriptPath = Join-Path $projectRoot "installer\$scriptName"
    if (-not (Select-String -LiteralPath $scriptPath -SimpleMatch "#define AppVersion `"$Version`"")) {
        throw "$scriptName does not use version $Version."
    }
}
$versionInfoPath = Join-Path $projectRoot 'version_info.txt'
foreach ($versionInfoText in @(
    "filevers=($($Version.Replace('.', ', ')), 0)",
    "prodvers=($($Version.Replace('.', ', ')), 0)",
    "StringStruct(u'FileVersion', u'$Version')",
    "StringStruct(u'ProductVersion', u'$Version')"
)) {
    if (-not (Select-String -LiteralPath $versionInfoPath -SimpleMatch $versionInfoText)) {
        throw "version_info.txt does not contain $versionInfoText."
    }
}
$desktopReleaseNotesPath = Join-Path $PSScriptRoot "DESKTOP_RELEASE_NOTES_$Version.md"
if (-not (Test-Path -LiteralPath $desktopReleaseNotesPath -PathType Leaf)) {
    throw "Desktop release notes were not found: $desktopReleaseNotesPath"
}

& (Join-Path $projectRoot 'streamdeck\package_streamdeck_plugin.ps1')
if ($LASTEXITCODE -ne 0) {
    throw 'The Windows Stream Deck plugin could not be packaged.'
}

if (-not $SkipAppBuild) {
    $pythonPath = Resolve-BuildPython
    Stage-TclTkRuntime $pythonPath
    & $pythonPath -c "from PIL import Image; print('Pillow ' + Image.__version__ + ' from ' + Image.__file__)"
    if ($LASTEXITCODE -ne 0) {
        throw 'The selected Python environment cannot load Pillow. Install a Pillow build that matches this Python version before packaging.'
    }
    & $pythonPath -c "from importlib.metadata import version; import webview, clr; print('pywebview ' + version('pywebview') + ' with pythonnet ' + version('pythonnet'))"
    if ($LASTEXITCODE -ne 0) {
        throw 'The selected Python environment cannot load pywebview and pythonnet. Install the Windows release requirements before packaging.'
    }
    & $pythonPath -c "from importlib.metadata import version; import paramiko; print('Paramiko ' + version('paramiko'))"
    if ($LASTEXITCODE -ne 0) {
        throw 'The selected Python environment cannot load Paramiko. Install the Windows release requirements before packaging MiSTer support.'
    }
    & $pythonPath -c "from importlib.metadata import version; import pyaudiowpatch; print('PyAudioWPatch ' + version('PyAudioWPatch'))"
    if ($LASTEXITCODE -ne 0) {
        throw 'The selected Python environment cannot load PyAudioWPatch. Install the Windows release requirements before packaging music identification.'
    }
    & $pythonPath -c "from importlib.metadata import version; from process_audio_capture import ProcessAudioCapture; print('ProcessAudioCapture ' + version('process-audio-capture'))"
    if ($LASTEXITCODE -ne 0) {
        throw 'The selected Python environment cannot load ProcessAudioCapture. Install the Windows release requirements before packaging per-application music identification.'
    }
    & $pythonPath -c "from importlib.metadata import version; import comtypes; from pycaw.pycaw import AudioUtilities; print('Pycaw ' + version('pycaw') + ' with Comtypes ' + version('comtypes'))"
    if ($LASTEXITCODE -ne 0) {
        throw 'The selected Python environment cannot load Pycaw and Comtypes. Install the Windows release requirements before packaging Volume Mixer app discovery.'
    }
    & $pythonPath -c "from importlib.metadata import version; import onnxruntime; print('ONNX Runtime ' + version('onnxruntime'))"
    if ($LASTEXITCODE -ne 0) {
        throw 'The selected Python environment cannot load ONNX Runtime. Install the Windows release requirements before packaging offline voice detection.'
    }
    $voiceModel = Join-Path $projectRoot 'app_assets\voice_detection\silero_vad_16k.onnx'
    if (-not (Test-Path -LiteralPath $voiceModel -PathType Leaf)) {
        throw 'The offline Silero voice-detection model is missing. The release was stopped before packaging.'
    }
    & $pythonPath -c "from importlib.metadata import version; import numpy; print('NumPy ' + version('numpy'))"
    if ($LASTEXITCODE -ne 0) {
        throw 'The selected Python environment cannot load NumPy. Install the Windows release requirements before packaging local music matching.'
    }
    & $pythonPath -m unittest tests.test_mister_support tests.test_mister_core tests.test_mister_catalog tests.test_mister_session tests.test_mister_handoff tests.test_mister_extended tests.test_mister_identity tests.test_safe_imports tests.test_super_nt_refresh tests.test_mister_save_safety tests.test_mister_launch_safety tests.test_mister_backup_profiles tests.test_save_file_import tests.test_live_rom tests.test_death_counter tests.test_replay_and_tracker_deaths tests.test_automation_features tests.test_dashboard_exit_total tests.test_music_identifier tests.test_smwc_music_index tests.test_cloud_music_publication tests.test_streamerbot_level_events tests.test_updater_relaunch
    if ($LASTEXITCODE -ne 0) {
        throw 'Windows regression validation failed. The release was stopped before packaging.'
    }
    & $pythonPath -m PyInstaller --noconfirm --clean (Join-Path $projectRoot 'SMWStreamTracker.spec')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
}

if (-not $pythonPath) {
    $pythonPath = Resolve-BuildPython
    Stage-TclTkRuntime $pythonPath
}
if (-not (Test-Path -LiteralPath $appExe -PathType Leaf)) {
    throw "App executable was not found: $appExe"
}

Confirm-AppStartup $appExe
Confirm-UnsignedArtifact $appExe

$isccCommand = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if ($isccCommand) {
    $isccPath = $isccCommand.Source
}
else {
    $bundledIscc = Join-Path $projectRoot 'installer_tools\InnoSetup\ISCC.exe'
    $parentIscc = Join-Path (Split-Path -Parent $projectRoot) 'installer_tools\InnoSetup\ISCC.exe'
    $workspaceRoot = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $projectRoot))
    $workspaceIscc = Join-Path $workspaceRoot 'installer_tools\InnoSetup\ISCC.exe'
    $localIscc = Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'
    $defaultIscc = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
    if (Test-Path -LiteralPath $bundledIscc) {
        $isccPath = $bundledIscc
    }
    elseif (Test-Path -LiteralPath $parentIscc) {
        $isccPath = $parentIscc
    }
    elseif (Test-Path -LiteralPath $workspaceIscc) {
        $isccPath = $workspaceIscc
    }
    elseif (Test-Path -LiteralPath $localIscc) {
        $isccPath = $localIscc
    }
    elseif (Test-Path -LiteralPath $defaultIscc) {
        $isccPath = $defaultIscc
    }
    else {
        throw 'ISCC.exe was not found. Install Inno Setup 6.'
    }
}

if (-not $AppAndUpdaterOnly) {
    & $isccPath (Join-Path $projectRoot 'installer\SMWStreamTrackerInstaller.iss')
    if ($LASTEXITCODE -ne 0) { throw 'Complete installer build failed.' }
}
& $isccPath (Join-Path $projectRoot 'installer\SMWStreamTrackerUpdater.iss')
if ($LASTEXITCODE -ne 0) { throw 'Updater build failed.' }

foreach ($artifact in $(if ($AppAndUpdaterOnly) { @($updaterExe) } else { @($setupExe, $updaterExe) })) {
    if (-not (Test-Path -LiteralPath $artifact -PathType Leaf)) {
        throw "Expected release artifact is missing: $artifact"
    }
    Confirm-UnsignedArtifact $artifact
}

$notes = Get-Content -LiteralPath $releaseNotesPath |
    Where-Object { $_ -match '^\* ' } |
    ForEach-Object { $_.Substring(2) }
$updaterHash = (Get-FileHash -LiteralPath $updaterExe -Algorithm SHA256).Hash.ToLowerInvariant()
$updaterFileName = Split-Path -Leaf $updaterExe
$manifest = [ordered]@{
    schema = 1
    version = $Version
    release_date = (Get-Date -Format 'yyyy-MM-dd')
    notes = @($notes)
    updater_url = "$ReleaseBaseUrl$Version/$updaterFileName"
    verification = 'sha256'
    sha256 = $updaterHash
    size = (Get-Item -LiteralPath $updaterExe).Length
}
$manifestJson = $manifest | ConvertTo-Json -Depth 5
$utf8WithoutBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText(
    $manifestPath,
    $manifestJson + [Environment]::NewLine,
    $utf8WithoutBom
)

if ($AppAndUpdaterOnly) {
    @($appExe, $updaterExe) | ForEach-Object {
        $artifactHash = (Get-FileHash -LiteralPath $_ -Algorithm SHA256).Hash.ToLowerInvariant()
        "$artifactHash  $(Split-Path -Leaf $_)"
    } | Set-Content -LiteralPath $checksumsPath -Encoding ascii
    Write-Host "App:     $appExe"
    Write-Host "Updater: $updaterExe"
    return
}

$sourceItems = @(
    '.gitignore',
    '.github',
    'LICENSE.txt',
    'README.md',
    'SMWStreamTracker.spec',
    'SMWStreamTrackerLauncher.py',
    'SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER.py',
    'smwc_music_index.py',
    'smwc_public.py',
    'smw_game_audio.py',
    'smw_game_music.py',
    'smw_music_preindex.py',
    'smw_bank_titles.py',
    'smw_legacy_music.py',
    'smw_music_banks.py',
    'smw_music_amk_variants.py',
    'smw_music_stock_variants.py',
    'smw_music_am4.py',
    'smw_music_amm.py',
    'smw_music_carol.py',
    'smw_live_rom.py',
    'smw_mister_core.py',
    'smw_mister_game_save.py',
    'smw_live_share.py',
    'smw_music_live_ui.py',
    'smw_dashboard_modes.py',
    'smw_dashboard_previews.py',
    'smw_music_artwork.py',
    'smw_music_meter.py',
    'smw_mixer_events.py',
    'smw_motion.py',
    'smw_obs_music.py',
    'smw_rom_testing.py',
    'smw_playtesting.py',
    'smw_playtest_translations.py',
    'smw_test_desk.py',
    'smw_test_drop.py',
    'smw_test_saves.py',
    'smw_test_session.py',
    'smw_music_search.py',
    'smw_music_queue.py',
    'smw_music_playlists.py',
    'smw_music_queue_ui.py',
    'smw_music_visuals.py',
    'smw_rom_identity.py',
    'smw_sni.py',
    'smw_star_dialogs.py',
    'smw_star_editor.py',
    'smw_star_launch.py',
    'smw_star_layout.py',
    'smw_star_menu.py',
    'smw_star_road.py',
    'smw_star_road_art.py',
    'smw_star_shell.py',
    'smw_star_theme.py',
    'smw_dashboard.py',
    'smw_dashboard_editor.py',
    'smw_dashboard_layouts.py',
    'smw_dashboard_widgets.py',
    'smw_compact.py',
    'smw_music_score.py',
    'smw_music_candidates.py',
    'smw_music_arrangements.py',
    'smw_music_loops.py',
    'smw_music_variants.py',
    'smw_music_editions.py',
    'smw_music_short.py',
    'smw_stock_cues.py',
    'smw_music_patterns.py',
    'smw_music_credits.py',
    'smw_music_verified.py',
    'smw_shared_music.py',
    'smw_stock_music.py',
    'smw_twitch_credentials.py',
    'app_assets',
    'banner_background_assets',
    'banner_character_assets',
    'banner_character_assets_user',
    'banner_element_assets',
    'banner_foreground_assets',
    'banner_title_assets',
    'build_helpers',
    'build_tracker_icons.py',
    'create_bowser_fixed_flame_overlay.py',
    'create_bowser_uncropped_fixed_flame_overlay.py',
    'docs',
    'game_mode_assets',
    'music_index',
    'obs_widget',
    'fix_toadette_hair_circles.py',
    'installer',
    'platform_assets',
    'prepare_user_banner_characters.py',
    'preview_consistent_ground_shadows.py',
    'release',
    'release_tools',
    'render_banner_qa.py',
    'streamdeck',
    'tests',
    'tools',
    'version_info.txt'
) | ForEach-Object { Join-Path $projectRoot $_ }
if (Test-Path -LiteralPath $sourceZip) {
    Remove-Item -LiteralPath $sourceZip -Force
}
$sourceStaging = Join-Path $dist "source-staging-$Version"
if (Test-Path -LiteralPath $sourceStaging) {
    Remove-Item -LiteralPath $sourceStaging -Recurse -Force
}
New-Item -ItemType Directory -Path $sourceStaging | Out-Null
foreach ($sourceItem in $sourceItems) {
    Copy-Item -LiteralPath $sourceItem -Destination $sourceStaging -Recurse -Force
}
$misterSourceItems = @(
    'experiments\mister_instant_states\README.md',
    'experiments\mister_instant_states\UPSTREAM_SOURCE.txt',
    'experiments\mister_instant_states\build_mister_experimental.ps1',
    'experiments\mister_instant_states\Main_MiSTer_20260816_custom\LICENSE',
    'experiments\mister_instant_states\Main_MiSTer_20260816_custom\input.cpp',
    'experiments\mister_instant_states\Main_MiSTer_20260816_custom\user_io.cpp',
    'experiments\mister_instant_states\Main_MiSTer_20260816_custom\user_io.h',
    'experiments\mister_instant_states\Main_MiSTer_20260816_custom\releases\MiSTer_20260816',
    'experiments\mister_instant_states\Main_MiSTer_20260816_custom\bin_experimental\MiSTer-SMW-Virtual-States'
)
foreach ($relativePath in $misterSourceItems) {
    $sourcePath = Join-Path $projectRoot $relativePath
    $stagedPath = Join-Path $sourceStaging $relativePath
    New-Item -ItemType Directory -Path (Split-Path -Parent $stagedPath) -Force | Out-Null
    Copy-Item -LiteralPath $sourcePath -Destination $stagedPath -Force
}
$nonWindowsBuildMaterial = @(
    '.github\workflows\build-macos.yml',
    'release\build_macos_release.sh',
    'release\requirements-macos.txt',
    'tests\test_macos_support.py',
    'tests\test_macos_tray_safety.py'
)
foreach ($relativePath in $nonWindowsBuildMaterial) {
    $stagedPath = Join-Path $sourceStaging $relativePath
    if (Test-Path -LiteralPath $stagedPath) {
        Remove-Item -LiteralPath $stagedPath -Force
    }
}
$streamDeckBuildTools = Join-Path $sourceStaging 'streamdeck\.build-tools'
if (Test-Path -LiteralPath $streamDeckBuildTools) {
    Remove-Item -LiteralPath $streamDeckBuildTools -Recurse -Force
}
Get-ChildItem -LiteralPath $sourceStaging -Directory -Recurse -Force |
    Where-Object { $_.Name -eq '__pycache__' } |
    Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath $sourceStaging -File -Recurse -Force -Filter '*.pyc' |
    Remove-Item -Force
Compress-Archive -Path (Join-Path $sourceStaging '*') -DestinationPath $sourceZip -CompressionLevel Optimal
Remove-Item -LiteralPath $sourceStaging -Recurse -Force

$checksumLines = @($appExe, $setupExe, $updaterExe, $sourceZip) | ForEach-Object {
    $artifactHash = (Get-FileHash -LiteralPath $_ -Algorithm SHA256).Hash.ToLowerInvariant()
    "$artifactHash  $(Split-Path -Leaf $_)"
}
$checksumLines | Set-Content -LiteralPath $checksumsPath -Encoding ascii

Write-Host ''
Write-Host "Unsigned release $Version is ready."
Write-Host "App:       $appExe"
Write-Host "Installer: $setupExe"
Write-Host "Updater:   $updaterExe"
Write-Host "Source:    $sourceZip"
Write-Host "Checksums: $checksumsPath"
Write-Host "Manifest:  $manifestPath"
