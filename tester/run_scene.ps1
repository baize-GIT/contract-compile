# Runs the whole SonicIntent pipeline on one Unity scene.
#   powershell -ExecutionPolicy Bypass -File tester\run_scene.ps1 `
#       -Unity "C:\Program Files\Unity\Hub\Editor\2022.3.62f3c1\Editor\Unity.exe" `
#       -Project "D:\work\City" -Scene "Assets/Scenes/City.unity" [-Name city] [-Seconds 20] [-Step all]
#
# -Step X starts at X and continues to the end; add -Only to run just that step.
# Steps:
#   prepare  add the toolkit + Steam Audio to the project (once; asks before changing the project)
#   capture  scan the scene + 20 s simulated preview -> <Root>\runs\<Name>\bundle.json
#   plan     rule planner + review sheet               -> audio_program.json, review.csv
#   generate MMAudio per unit (GPU)                    -> generated\*.wav
#   compile  post-process + package                    -> audioworld\, AudioWorld_<scene>.zip
#   deploy   import into a copy <scene>_SonicIntent.unity (the original scene is not modified)
#   all      everything above; stops after `plan` so the review sheet can be filled (-NoReview skips that)
param(
    [Parameter(Mandatory)][string]$Unity,
    [Parameter(Mandatory)][string]$Project,
    [Parameter(Mandatory)][string]$Scene,
    [string]$Name = "",
    [int]$Seconds = 20,
    [ValidateSet("all", "prepare", "capture", "plan", "generate", "compile", "deploy")][string]$Step = "all",
    [switch]$NoReview,
    [switch]$Only,
    [switch]$Yes,
    [string]$Root = $(if ($env:SI_ROOT) { $env:SI_ROOT } else { "D:\si_test" })
)
# "Continue": native tools write to stderr; failures are detected via $LASTEXITCODE
$ErrorActionPreference = "Continue"
$Repo = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path "$Root\si_env.ps1")) { Write-Host "run tester\setup.ps1 first ($Root\si_env.ps1 missing)" -ForegroundColor Red; exit 1 }
. "$Root\si_env.ps1"
$py = "$Root\env\python.exe"
if (-not $Name) { $Name = [IO.Path]::GetFileNameWithoutExtension($Scene) -replace '[^A-Za-z0-9_-]', '_' }
$Run = "$Root\runs\$Name"
New-Item -ItemType Directory -Force $Run, "$Run\logs" | Out-Null
$SteamPkg = "$Root\SteamAudio.unitypackage"
if (Test-Path "$Repo\third_party\SteamAudio.unitypackage") {
    $SteamPkg = "$Repo\third_party\SteamAudio.unitypackage"
}

function Step($m) { Write-Host "`n=== $m" -ForegroundColor Cyan }
function Fail($m) { Write-Host "FAILED: $m" -ForegroundColor Red; Write-Host "logs: $Run\logs" -ForegroundColor Red; exit 1 }
function Py([string[]]$a, [string]$log) {
    Push-Location "$Repo\python"
    try { & $py @a 2>&1 | Tee-Object -FilePath "$Run\logs\$log" -Append; $rc = $LASTEXITCODE } finally { Pop-Location }
    if ($rc -ne 0) { Fail "python $($a -join ' ') (see logs\$log)" }
}
function UnityBatch([string]$log, [string[]]$a, [switch]$NoQuit) {
    if (Get-Process Unity -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq (Resolve-Path $Unity).Path }) {
        $open = (Get-CimInstance Win32_Process -Filter "Name='Unity.exe'" | Where-Object { $_.CommandLine -match [regex]::Escape($Project) })
        if ($open) { Fail "Unity has this project open; close the editor first" }
    }
    $args_ = @("-batchmode", "-projectPath", $Project, "-logFile", "$Run\logs\$log") + $a
    if (-not $NoQuit) { $args_ = @("-quit") + $args_ }
    # Start-Process joins ArgumentList without escaping; quote paths containing spaces explicitly.
    $quoted = $args_ | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }
    $p = Start-Process -FilePath $Unity -ArgumentList $quoted -PassThru -Wait
    $l = Get-Content "$Run\logs\$log" -ErrorAction SilentlyContinue
    $l | Select-String "\[SonicIntent\]" | ForEach-Object { Write-Host $_.Line }
    $bad = $l | Select-String "error CS\d+|Scripts have compiler errors|could not be added|executeMethod.*threw|Exception:" | Select-Object -First 8
    if ($p.ExitCode -ne 0 -or $bad) {
        $bad | ForEach-Object { Write-Host "  $($_.Line)" -ForegroundColor Red }
        $l | Select-Object -Last 6 | ForEach-Object { Write-Host "  $_" -ForegroundColor DarkGray }
        Fail "Unity exited $($p.ExitCode) (see logs\$log)"
    }
}

# basic input checks
if (-not (Test-Path $Unity)) { Fail "Unity.exe not found: $Unity" }
if (-not (Test-Path "$Project\Assets")) { Fail "not a Unity project (no Assets folder): $Project" }
if (-not (Test-Path (Join-Path $Project $Scene))) { Fail "scene not found: $Project\$Scene" }
$pv = (Get-Content "$Project\ProjectSettings\ProjectVersion.txt" -ErrorAction SilentlyContinue | Select-String "m_EditorVersion:") -replace '.*:\s*', ''
$uv = (Get-Item $Unity).VersionInfo.ProductVersion -replace '_.*', ''
Write-Host "project Unity $pv, editor $uv, scene $Scene -> $Run"
if ($pv -and $uv -and ($pv.Split(".")[0..1] -join ".") -ne ($uv.Split(".")[0..1] -join ".")) {
    Write-Host "WARNING: project was made with $pv; opening it with $uv upgrades the project irreversibly." -ForegroundColor Yellow
    if (-not $Yes -and (Read-Host "continue? (y/N)") -ne "y") { exit 1 }
}
@{ unity = $uv; project_unity = $pv; project = $Project; scene = $Scene; seconds = $Seconds; started = (Get-Date -Format s) } |
    ConvertTo-Json | Set-Content "$Run\run_info.json" -Encoding utf8

# -Step X runs X and every later step; -Only runs just X. "all" = from prepare, pausing after plan
# for the review sheet unless -NoReview.
$Order = @("prepare", "capture", "plan", "generate", "compile", "deploy")
$from = if ($Step -eq "all") { 0 } else { [array]::IndexOf($Order, $Step) }
$to = if ($Only) { $from } else { $Order.Count - 1 }
$do = { param($s) $i = [array]::IndexOf($Order, $s); $i -ge $from -and $i -le $to }

if (& $do "prepare") {
    Step "prepare: toolkit + Steam Audio in $Project"
    $man = "$Project\Packages\manifest.json"
    $j = Get-Content $man -Raw | ConvertFrom-Json
    $want = "file:" + ("$Repo\unity\com.sonicintent.toolkit" -replace '\\', '/')
    $needToolkit = $j.dependencies.'com.sonicintent.toolkit' -ne $want
    $needSteam = -not (Test-Path "$Project\Assets\Plugins\SteamAudio")
    if ($needToolkit -or $needSteam) {
        Write-Host "will change the project:" -ForegroundColor Yellow
        if ($needToolkit) { Write-Host "  - Packages/manifest.json: add com.sonicintent.toolkit (backup manifest.json.si_bak)" }
        if ($needSteam) { Write-Host "  - import Steam Audio 4.8.1 into Assets/Plugins/SteamAudio" }
        Write-Host "  (back up or commit the project first if it is not a copy)"
        if (-not $Yes -and (Read-Host "continue? (y/N)") -ne "y") { exit 1 }
    }
    if ($needToolkit) {
        Copy-Item $man "$man.si_bak" -Force
        $j.dependencies | Add-Member -NotePropertyName 'com.sonicintent.toolkit' -NotePropertyValue $want -Force
        $j | ConvertTo-Json -Depth 10 | Set-Content $man -Encoding utf8
    }
    if ($needSteam) {
        if (-not (Test-Path $SteamPkg)) {
            Write-Host "downloading Steam Audio 4.8.1 Unity package (~140 MB)"
            $z = "$Root\steamaudio_unity_4.8.1.zip"
            & curl.exe -L --fail --retry 3 -o $z "https://github.com/ValveSoftware/steam-audio/releases/download/v4.8.1/steamaudio_unity_4.8.1.zip"
            if ($LASTEXITCODE -ne 0) { Fail "Steam Audio download failed" }
            Expand-Archive -Force $z "$Root\_sa"
            Move-Item "$Root\_sa\steamaudio_unity\unity\SteamAudio.unitypackage" $SteamPkg
            Remove-Item -Recurse -Force "$Root\_sa", $z
        }
        UnityBatch "prepare.log" @("-importPackage", $SteamPkg)
    } else {
        UnityBatch "prepare.log" @()      # compile check only
    }
    New-Item -ItemType Directory -Force "$Project\Assets\SonicIntent" | Out-Null
    Copy-Item "$Repo\tester\transmission_mlp.json" "$Project\Assets\SonicIntent\transmission_mlp.json" -Force
}

if (& $do "capture") {
    Step "capture: scan + ${Seconds}s simulated preview"
    UnityBatch "capture.log" @("-executeMethod", "SonicIntent.EditorTools.BatchCapture.Run", "-siScene", $Scene,
        "-siOut", $Run, "-siSeconds", "$Seconds")
    Py @("-m", "sonicintent.contracts.check", $Run, "--bundle", "$Run\bundle.json", "-q") "check.log"
}

if (& $do "plan") {
    Step "plan: rule planner + review sheet"
    Py @("-m", "sonicintent.plan", $Run, "--planner", "rule") "plan.log"
    Py @("-m", "sonicintent.contracts.review", "export", $Run) "plan.log"
    if (-not $NoReview -and -not $Only) {
        Write-Host "`nOpen $Run\review.csv, fill the decision column (accept / reject / edit), save, then run:" -ForegroundColor Green
        Write-Host "  powershell -ExecutionPolicy Bypass -File tester\run_scene.ps1 -Unity `"$Unity`" -Project `"$Project`" -Scene `"$Scene`" -Name $Name -Step generate"
        Write-Host "(-Step generate applies the sheet, then generates, compiles and deploys)"
        exit 0
    }
}

if (& $do "generate") {
    if ((Test-Path "$Run\review.csv") -and -not $NoReview) {
        Step "apply review sheet"
        Py @("-m", "sonicintent.contracts.review", "apply", $Run, "$Run\review.csv", "--reviewer", $env:USERNAME) "review.log"
    }
    Step "generate: MMAudio, text-only, 25 steps"
    Py @("-m", "sonicintent.generate", $Run, "--no-video", "--mmaudio-root", $env:MMAUDIO_ROOT) "generate.log"
}

if (& $do "compile") {
    Step "compile"
    Py @("-m", "sonicintent.compiler.compile", $Run, "--zip") "compile.log"
}

if (& $do "deploy") {
    Step "deploy to a copy of the scene"
    $zip = Get-ChildItem $Run -Filter "AudioWorld_*.zip" | Select-Object -First 1
    if (-not $zip) { Fail "no AudioWorld zip in $Run; run -Step compile" }
    UnityBatch "deploy.log" @("-executeMethod", "SonicIntent.EditorTools.BatchDeploy.Run", "-siScene", $Scene, "-siZip", $zip.FullName) -NoQuit
    $copy = ($Scene -replace '\.unity$', '_SonicIntent.unity')
    Write-Host "`nDONE. In Unity open $copy and press Play. Audition page: $Run\audioworld\index.html" -ForegroundColor Green
    Write-Host "Then fill tester\feedback.md and run tester\collect.ps1 -Name $Name"
}
