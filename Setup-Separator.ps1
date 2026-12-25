param([Parameter(Mandatory)][ValidateSet("cpu","cuda")][string]$Device)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$uv = Join-Path $PSScriptRoot "Cache\separator-packages\bin\uv.exe"
if (!(Test-Path $uv)) { $uv = (Get-Command uv).Source }
$env:UV_PYTHON_INSTALL_DIR = "$PSScriptRoot\Cache\python"
$env:UV_PYTHON_BIN_DIR = "$PSScriptRoot\Cache\bin"
$env:UV_CACHE_DIR = "$PSScriptRoot\Cache\uv"
$env:UV_HTTP_TIMEOUT = "180"
$env:UV_SYSTEM_CERTS = "true"
$python = "Cache\separator-env\Scripts\python.exe"
if (!(Test-Path $python)) {
    & $uv venv --python 3.12 --managed-python Cache\separator-env
    if ($LASTEXITCODE) { throw "Failed to create the separator environment." }
}
$build = if ($Device -eq "cuda") { "cu130" } else { "cpu" }
& $uv pip install --python $python --index "https://download.pytorch.org/whl/$build" --index-strategy unsafe-best-match `
    "torch==2.11.0+$build" "torchvision==0.26.0+$build" "torchaudio==2.11.0+$build" "audio-separator[cpu]==0.49.2" imageio-ffmpeg
if ($LASTEXITCODE) { throw "Dependency installation failed." }
& $python -X utf8 backend\separator_worker.py - probe
if ($LASTEXITCODE) { throw "The installed worker failed its runtime check." }
