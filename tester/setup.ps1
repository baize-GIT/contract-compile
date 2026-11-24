# SonicIntent tester setup (Windows, NVIDIA GPU). Run once:
#   powershell -ExecutionPolicy Bypass -File tester\setup.ps1 [-Root D:\si_test] [-Proxy http://127.0.0.1:7890] [-SkipWeights]
#
# Installs into $Root only (no admin, no system PATH changes):
#   $Root\miniforge3   conda          $Root\env       Python 3.11 + torch cu126 + deps + ffmpeg 7
#   $Root\MMAudio      MMAudio @ 974010a + weights     $Root\hf_cache  CLIP / BigVGAN cache
# Safe to re-run: finished steps are skipped. Log: $Root\setup.log
param(
    [string]$Root = "D:\si_test",
    [string]$Proxy = "",
    [switch]$SkipWeights
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
New-Item -ItemType Directory -Force $Root | Out-Null
Start-Transcript -Append -Path "$Root\setup.log" | Out-Null
$MMAUDIO_COMMIT = "974010a026c731054592d8f777218bd9d85a6c24"

function Step($msg) { Write-Host "`n=== $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "FAILED: $msg" -ForegroundColor Red; Stop-Transcript | Out-Null; exit 1 }
function Run($exe, [string[]]$a) { & $exe @a; if ($LASTEXITCODE -ne 0) { Fail "$exe $($a -join ' ') (exit $LASTEXITCODE)" } }

if ($Proxy) { $env:HTTP_PROXY = $Proxy; $env:HTTPS_PROXY = $Proxy } else { Remove-Item Env:HTTP_PROXY, Env:HTTPS_PROXY -ErrorAction SilentlyContinue }
$env:HF_ENDPOINT = "https://hf-mirror.com"
$env:HF_HOME = "$Root\hf_cache"
$env:PYTHONIOENCODING = "utf-8"

# ------------------------------------------------------------------ 0. checks
Step "0/7 checking machine"
$nv = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if (-not $nv) { Fail "nvidia-smi not found: an NVIDIA GPU and driver are required" }
$gpu = (& nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader) -split ","
Write-Host "GPU: $($gpu[0].Trim()), $($gpu[1].Trim()), driver $($gpu[2].Trim())"
if ([int]($gpu[1] -replace '[^\d]', '') -lt 7500) { Write-Host "WARNING: < 8 GB VRAM; MMAudio needs about 6 GB" -ForegroundColor Yellow }
if ([double]$gpu[2].Trim().Split(".")[0] -lt 560) { Fail "driver $($gpu[2].Trim()) is too old for CUDA 12.6; update to 560 or newer" }
$drive = (Get-Item $Root).PSDrive
if ($drive.Free / 1GB -lt 25) { Fail "need 25 GB free on $($drive.Name):, have $([int]($drive.Free/1GB)) GB" }
foreach ($u in "https://conda.anaconda.org", "https://download.pytorch.org", "https://pypi.org", "https://hf-mirror.com", "https://github.com") {
    $args_ = @("-s", "-o", "NUL", "-w", "%{http_code}", "--max-time", "20", "$u")
    if ($Proxy) { $args_ = @("-x", $Proxy) + $args_ }
    $c = & curl.exe @args_
    Write-Host ("  {0,-32} {1}" -f $u, $c)
    if ($c -eq "000") { Fail "cannot reach $u (try with or without -Proxy)" }
}

# ------------------------------------------------------------------ 1. conda
Step "1/7 Miniforge"
$conda = "$Root\miniforge3\Scripts\conda.exe"
if (-not (Test-Path $conda)) {
    $inst = "$Root\Miniforge3.exe"
    Run curl.exe @("-L", "--fail", "--retry", "3", "-o", $inst, "https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Windows-x86_64.exe")
    Start-Process -Wait -FilePath $inst -ArgumentList "/InstallationType=JustMe", "/RegisterPython=0", "/AddToPath=0", "/S", "/D=$Root\miniforge3"
    Remove-Item $inst
    if (-not (Test-Path $conda)) { Fail "Miniforge did not install" }
}

# ------------------------------------------------------------------ 2. env
Step "2/7 Python 3.11 + ffmpeg 7"
$py = "$Root\env\python.exe"
if (-not (Test-Path $py)) { Run $conda @("create", "-y", "-p", "$Root\env", "-c", "conda-forge", "python=3.11", "ffmpeg>=7,<8") }
$env:Path = "$Root\env;$Root\env\Scripts;$Root\env\Library\bin;$env:Path"

# ------------------------------------------------------------------ 3. torch + deps
Step "3/7 PyTorch 2.14.1 (CUDA 12.6) and dependencies"
$have = & $py -c "import torch;print(torch.__version__, torch.cuda.is_available())" 2>$null
if ($have -notmatch "^2\.14\.1\+cu126 True") {
    Run $py @("-m", "pip", "install", "--upgrade", "pip")
    Run $py @("-m", "pip", "install", "torch==2.14.1", "torchvision==0.29.1", "torchaudio==2.11.0", "--index-url", "https://download.pytorch.org/whl/cu126")
}
Run $py @("-m", "pip", "install", "-r", "$PSScriptRoot\requirements-lock.txt", "--extra-index-url", "https://download.pytorch.org/whl/cu126")

# ------------------------------------------------------------------ 4. MMAudio
Step "4/7 MMAudio @ $($MMAUDIO_COMMIT.Substring(0,7))"
$mm = "$Root\MMAudio"
if (-not (Test-Path "$mm\mmaudio")) {
    $zip = "$Root\mmaudio.zip"
    Run curl.exe @("-L", "--fail", "--retry", "3", "-o", $zip, "https://github.com/hkchengrex/MMAudio/archive/$MMAUDIO_COMMIT.zip")
    Expand-Archive -Force $zip "$Root\_mm"
    Move-Item "$Root\_mm\MMAudio-$MMAUDIO_COMMIT" $mm
    Remove-Item -Recurse -Force "$Root\_mm", $zip
}
# --no-deps: MMAudio's own pins would replace the CUDA torch with a CPU build
Run $py @("-m", "pip", "install", "--no-deps", "-e", $mm)
Run $py @("-m", "pip", "install", "--no-deps", "-e", "$Repo\python")
Run $py @("-m", "pip", "check")

# ------------------------------------------------------------------ 5. weights
Step "5/7 MMAudio weights (~6 GB, MD5-checked; resumable by re-running)"
if ($SkipWeights) { Write-Host "skipped (-SkipWeights)" } else {
    Push-Location $mm
    try {
        Run $py @("-c", "from mmaudio.eval_utils import all_model_cfg; all_model_cfg['large_44k_v2'].download_if_needed(); print('weights OK')")
    } finally { Pop-Location }
}

# ------------------------------------------------------------------ 6. self-test
Step "6/7 self-test (contracts, compiler, GPU)"
Push-Location $Repo
try {
    Run $py @("contracts\tests\run_all.py")
    Push-Location python; Run $py @("-m", "unittest", "discover", "-s", "tests"); Pop-Location
} finally { Pop-Location }
if (-not $SkipWeights) {
    $smoke = "$Root\smoke"
    New-Item -ItemType Directory -Force $smoke | Out-Null
    Push-Location $mm
    try { Run $py @("demo.py", "--duration=2", "--prompt", "a ceramic cup placed on a wooden table", "--output", $smoke) } finally { Pop-Location }
    if (-not (Get-ChildItem $smoke -Filter *.flac)) { Fail "MMAudio smoke test produced no audio" }
}

# ------------------------------------------------------------------ 7. env file
Step "7/7 writing $Root\si_env.ps1"
@"
`$env:SI_ROOT = '$Root'
`$env:SI_REPO = '$Repo'
`$env:MMAUDIO_ROOT = '$mm'
`$env:HF_HOME = '$Root\hf_cache'
`$env:HF_ENDPOINT = 'https://hf-mirror.com'
`$env:HF_HUB_OFFLINE = '1'
`$env:PYTHONIOENCODING = 'utf-8'
`$env:Path = '$Root\env;$Root\env\Scripts;$Root\env\Library\bin;' + `$env:Path
"@ | Set-Content "$Root\si_env.ps1" -Encoding utf8
Write-Host "`nSETUP OK. Next: tester\run_scene.ps1 (see 测试说明.md)" -ForegroundColor Green
Stop-Transcript | Out-Null
