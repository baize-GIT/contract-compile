# SonicIntent 复现环境。用法：在 PowerShell 中执行  . D:\sonicintent\repro\env.ps1
# 若提示“禁止运行脚本”，先执行：Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
$env:HTTP_PROXY  = 'http://127.0.0.1:7890'      # 下载模型/数据集时才需要
$env:HTTPS_PROXY = 'http://127.0.0.1:7890'
$env:HF_ENDPOINT = 'https://hf-mirror.com'
$env:HF_HOME     = 'D:\sonicintent\hf_cache'
$env:HF_HUB_OFFLINE = '1'                       # 权重已下载；需要重新下载时删掉这一行
$env:PYTHONIOENCODING = 'utf-8'
$env:MMAUDIO_ROOT = 'D:\sonicintent\MMAudio'
$env:Path = "D:\sonicintent\envs\mmaudio;D:\sonicintent\envs\mmaudio\Scripts;D:\sonicintent\envs\mmaudio\Library\bin;D:\Git\cmd;$env:Path"
# 云端 VLM 准备好后在本机设置（不要写进代码仓库）：
# $env:SONICINTENT_VLM_BASE_URL = '...'
# $env:SONICINTENT_VLM_API_KEY  = '...'
# $env:SONICINTENT_VLM_MODEL    = '...'
Write-Host "SonicIntent env ready: python=$((Get-Command python).Source)"
