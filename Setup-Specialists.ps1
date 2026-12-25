$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$uv = Join-Path $PSScriptRoot "Cache\separator-packages\bin\uv.exe"
if (!(Test-Path $uv)) { $uv = (Get-Command uv).Source }
$python = "Cache\separator-env\Scripts\python.exe"
if (!(Test-Path $python)) { throw "Run Setup-Separator.ps1 first." }
$env:UV_CACHE_DIR = "$PSScriptRoot\Cache\uv"
$env:UV_SYSTEM_CERTS = "true"
# Keep the optional inference dependencies outside the shared PyTorch environment.
& $uv pip install --python $python --target Cache\specialists\packages --no-deps pretty_midi==0.2.11 mido==1.3.3 importlib_resources==6.5.2
if ($LASTEXITCODE) { throw "Failed to install specialist dependencies." }
& $python -X utf8 backend\specialists.py
if ($LASTEXITCODE) { throw "Specialist setup failed." }
