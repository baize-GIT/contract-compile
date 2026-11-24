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
# "Continue": native tools write progress to stderr, which "Stop" would turn into a terminating
# error in Windows PowerShell 5.1. Every native call is checked through $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"
$Repo = Split-Path -Parent $PSScriptRoot
if ($Root -match "[\s'\u0080-\uFFFF]" -or $Repo -match "'") {
    Write-Error "Use an ASCII installation path without spaces or apostrophes, e.g. D:\si_test."
    exit 1
}
New-Item -ItemType Directory -Force $Root | Out-Null
Start-Transcript -Append -Path "$Root\setup.log" | Out-Null
$MMAUDIO_COMMIT = "974010a026c731054592d8f777218bd9d85a6c24"

function Step($msg) { Write-Host "`n=== $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "FAILED: $msg" -ForegroundColor Red; Stop-Transcript | Out-Null; exit 1 }
function Run($exe, [string[]]$a) { & $exe @a; if ($LASTEXITCODE -ne 0) { Fail "$exe $($a -join ' ') (exit $LASTEXITCODE)" } }
function Fetch([string]$out, [string[]]$urls) {
    # tries each URL in order (mirrors first); resumes partial downloads
    foreach ($u in $urls) {
        Write-Host "  downloading $u"
        $a = @("-L", "--fail", "--retry", "3", "--connect-timeout", "20", "-C", "-", "-o", $out, $u)
        if ($Proxy) { $a = @("-x", $Proxy) + $a }
        & curl.exe @a
        if ($LASTEXITCODE -eq 0 -and (Test-Path $out) -and (Get-Item $out).Length -gt 0) { return }
        Remove-Item $out -ErrorAction SilentlyContinue
    }
    Fail "could not download $(Split-Path -Leaf $out) from any of: $($urls -join ', ')"
}
function PipIdx { if ($Proxy) { @() } else { @("-i", "https://pypi.tuna.tsinghua.edu.cn/simple") } }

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
# connectivity report only; each download below has mirrors and fails with its own message
foreach ($u in "https://mirrors.tuna.tsinghua.edu.cn", "https://download.pytorch.org/whl/cu126/", "https://hf-mirror.com", "https://codeload.github.com", "https://pypi.org") {
    $args_ = @("-s", "-o", "NUL", "-w", "%{http_code}", "--max-time", "20", "$u")
    if ($Proxy) { $args_ = @("-x", $Proxy) + $args_ }
    $c = & curl.exe @args_
    Write-Host ("  {0,-42} {1}" -f $u, $(if ($c -eq "000") { "unreachable" } else { "ok ($c)" }))
}

# ------------------------------------------------------------------ 1. conda
Step "1/7 Miniforge"
$conda = "$Root\miniforge3\Scripts\conda.exe"
if (-not (Test-Path $conda)) {
    $inst = "$Root\Miniforge3.exe"
    Fetch $inst @("https://mirrors.tuna.tsinghua.edu.cn/github-release/conda-forge/miniforge/LatestRelease/Miniforge3-Windows-x86_64.exe",
                  "https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Windows-x86_64.exe")
    Start-Process -Wait -FilePath $inst -ArgumentList "/InstallationType=JustMe", "/RegisterPython=0", "/AddToPath=0", "/S", "/D=$Root\miniforge3"
    Remove-Item $inst
    if (-not (Test-Path $conda)) { Fail "Miniforge did not install" }
}

# ------------------------------------------------------------------ 2. env
Step "2/7 Python 3.11 + ffmpeg 7"
$py = "$Root\env\python.exe"
if (-not (Test-Path $py)) {
    $ch = if ($Proxy) { @("-c", "conda-forge") } else { @("--override-channels", "-c", "https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge") }
    & $conda create -y -p "$Root\env" @ch "python=3.11" "ffmpeg>=7,<8"
    if ($LASTEXITCODE -ne 0 -and -not $Proxy) { Run $conda @("create", "-y", "-p", "$Root\env", "-c", "conda-forge", "python=3.11", "ffmpeg>=7,<8") }
    if (-not (Test-Path $py)) { Fail "conda environment was not created" }
}
$env:Path = "$Root\env;$Root\env\Scripts;$Root\env\Library\bin;$env:Path"

# ------------------------------------------------------------------ 3. torch + deps
Step "3/7 PyTorch 2.14.1 (CUDA 12.6) and dependencies"
$have = (& $py -c "import torch;print(torch.__version__, torch.cuda.is_available())" 2>&1 | Out-String).Trim()
if ($have -notmatch "^2\.14\.1\+cu126 True") {
    Run $py (@("-m", "pip", "install", "--upgrade", "pip") + (PipIdx))
    Run $py @("-m", "pip", "install", "torch==2.14.1", "torchvision==0.29.1", "torchaudio==2.11.0", "--index-url", "https://download.pytorch.org/whl/cu126")
}
# torch is already satisfied from the CUDA index, so the lock only pulls pure-PyPI packages here
Run $py (@("-m", "pip", "install", "-r", "$PSScriptRoot\requirements-lock.txt") + (PipIdx))

# ------------------------------------------------------------------ 4. MMAudio
Step "4/7 MMAudio @ $($MMAUDIO_COMMIT.Substring(0,7))"
$mm = "$Root\MMAudio"
if (-not (Test-Path "$mm\mmaudio")) {
    $zip = "$Root\mmaudio.zip"
    Fetch $zip @("https://codeload.github.com/hkchengrex/MMAudio/zip/$MMAUDIO_COMMIT",
                 "https://github.com/hkchengrex/MMAudio/archive/$MMAUDIO_COMMIT.zip")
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
    # MMAudio's own downloader uses huggingface.co and GitHub releases; fetch from hf-mirror first
    # (same files, MD5 from mmaudio/utils/download_utils.py), then let MMAudio verify / fill gaps.
    $W = @(
        @("weights\mmaudio_large_44k_v2.pth", "weights/mmaudio_large_44k_v2.pth", "01ad4464f049b2d7efdaa4c1a59b8dfe"),
        @("ext_weights\v1-44.pth", "ext_weights/v1-44.pth", "fab020275fa44c6589820ce025191600"),
        @("ext_weights\synchformer_state_dict.pth", "ext_weights/synchformer_state_dict.pth", "5b2f5594b0730f70e41e549b7c94390c")
    )
    foreach ($w in $W) {
        $dst = Join-Path $mm $w[0]
        New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null
        $ok = (Test-Path $dst) -and ((Get-FileHash $dst -Algorithm MD5).Hash.ToLower() -eq $w[2])
        if (-not $ok) {
            Fetch $dst @("https://hf-mirror.com/hkchengrex/MMAudio/resolve/main/$($w[1])",
                         "https://huggingface.co/hkchengrex/MMAudio/resolve/main/$($w[1])")
            if ((Get-FileHash $dst -Algorithm MD5).Hash.ToLower() -ne $w[2]) { Remove-Item $dst; Fail "MD5 mismatch for $($w[0]); re-run setup" }
        }
        Write-Host "  $($w[0]) OK"
    }
    Push-Location $mm
    try {
        # also caches CLIP (apple/DFN5B) and BigVGAN through hf-mirror
        $env:HF_HUB_OFFLINE = "0"
        Run $py @("-c", "from mmaudio.eval_utils import all_model_cfg; c=all_model_cfg['large_44k_v2']; c.download_if_needed(); " +
                         "from mmaudio.model.utils.features_utils import FeaturesUtils; " +
                         "FeaturesUtils(tod_vae_ckpt=c.vae_path, synchformer_ckpt=c.synchformer_ckpt, enable_conditions=True, mode=c.mode, bigvgan_vocoder_ckpt=c.bigvgan_16k_path, need_vae_encoder=False); print('weights OK')")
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
Write-Host "`nSETUP OK. Next: tester\run_scene.ps1 (see tester/TEST_CITY.md)" -ForegroundColor Green
Stop-Transcript | Out-Null
