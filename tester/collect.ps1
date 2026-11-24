# Collects everything needed to diagnose a test run into one small zip to send back.
#   powershell -ExecutionPolicy Bypass -File tester\collect.ps1 -Name city [-Root D:\si_test] [-WithAudio]
# Included: run_info, bundle/program/graph/manifest, plan_report, review.csv, compile_report,
# contract check report, all logs, captured stills, machine info, feedback form.
# Not included by default: audio (add -WithAudio), the Unity project, model weights.
param(
    [Parameter(Mandatory)][string]$Name,
    [string]$Root = $(if ($env:SI_ROOT) { $env:SI_ROOT } else { "D:\si_test" }),
    [switch]$WithAudio
)
# "Continue": native tools write to stderr; failures are detected via $LASTEXITCODE
$ErrorActionPreference = "Continue"
$Repo = Split-Path -Parent $PSScriptRoot
$Run = "$Root\runs\$Name"
if (-not (Test-Path $Run)) { Write-Host "no run at $Run" -ForegroundColor Red; exit 1 }
$stage = Join-Path $env:TEMP "si_collect_$Name"
Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $stage | Out-Null
New-Item -ItemType Directory -Force "$stage\logs" | Out-Null

foreach ($f in "run_info.json", "bundle.json", "audio_program.json", "scene_graph.json", "plan_report.json", "review.csv", "preview_log.json") {
    if (Test-Path "$Run\$f") { Copy-Item "$Run\$f" $stage }
}
foreach ($d in "logs", "images") { if (Test-Path "$Run\$d") { Copy-Item -Recurse "$Run\$d" "$stage\$d" } }
if (Test-Path "$Run\audioworld") {
    New-Item -ItemType Directory -Force "$stage\audioworld" | Out-Null
    foreach ($f in "manifest.json", "compile_report.json", "index.html") { if (Test-Path "$Run\audioworld\$f") { Copy-Item "$Run\audioworld\$f" "$stage\audioworld" } }
    if ($WithAudio) { Copy-Item -Recurse "$Run\audioworld\audio" "$stage\audioworld\audio" }
}
if (Test-Path "$Run\generated\generation_log.json") { Copy-Item "$Run\generated\generation_log.json" $stage }

# contract check over whatever exists
& "$Root\env\python.exe" -m sonicintent.contracts.check $Run --json "$stage\contract_check.json" -q 2>&1 | Out-File "$stage\contract_check.txt" -Encoding utf8

# machine info (no user files, no tokens)
$gpu = & nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>$null
$info = [ordered]@{
    os = (Get-CimInstance Win32_OperatingSystem).Caption; cpu = (Get-CimInstance Win32_Processor).Name
    ram_gb = [math]::Round((Get-CimInstance Win32_PhysicalMemory | Measure-Object Capacity -Sum).Sum / 1GB)
    gpu = $gpu; python = (& "$Root\env\python.exe" --version)
    torch = (& "$Root\env\python.exe" -c "import torch;print(torch.__version__, torch.cuda.is_available())")
    repo_commit = (Get-Content "$Repo\tester\VERSION.txt" -ErrorAction SilentlyContinue)
}
$info | ConvertTo-Json | Set-Content "$stage\machine.json" -Encoding utf8
if (Test-Path "$Root\setup.log") { Copy-Item "$Root\setup.log" "$stage\logs\setup.log" }
if (Test-Path "$Repo\tester\feedback.md") { Copy-Item "$Repo\tester\feedback.md" $stage }

$out = "$Root\SonicIntent_feedback_${Name}_$(Get-Date -Format yyyyMMdd_HHmm).zip"
Compress-Archive -Path "$stage\*" -DestinationPath $out -Force
Remove-Item -Recurse -Force $stage
Write-Host "send this file back: $out ($([math]::Round((Get-Item $out).Length/1MB,1)) MB)" -ForegroundColor Green
