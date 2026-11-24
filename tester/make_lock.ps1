# Regenerates requirements-lock.txt from a working environment.
#   powershell -ExecutionPolicy Bypass -File tester\make_lock.ps1 -Python D:\sonicintent\envs\mmaudio\python.exe
param([Parameter(Mandatory)][string]$Python)
$lines = & $Python -m pip freeze --exclude-editable | Where-Object { $_ -notmatch '^(-e |gdown==|setuptools==|pip==|wheel==)' -and $_ -notmatch ' @ ' }
$hdr = @(
    "# Generated from a working environment by tester\make_lock.ps1 on $(Get-Date -Format yyyy-MM-dd).",
    "# setup.ps1 installs torch/torchvision/torchaudio from the CUDA 12.6 index first; the rest from PyPI."
)
# strip the +cuXXX local tag so the pins also resolve against the PyPI index for non-torch wheels
$lines = $lines -replace '^(torch|torchaudio|torchvision)==([\d.]+)\+cu\d+$', '$1==$2'
($hdr + $lines) | Set-Content "$PSScriptRoot\requirements-lock.txt" -Encoding utf8
Write-Host "wrote $($lines.Count) pins"
