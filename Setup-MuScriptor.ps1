$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$uv = Join-Path $PSScriptRoot "Cache\separator-packages\bin\uv.exe"
if (!(Test-Path $uv)) { $uv = (Get-Command uv).Source }
$python = "Cache\separator-env\Scripts\python.exe"
if (!(Test-Path $python)) { throw "Run Setup-Separator.ps1 first." }
$env:UV_CACHE_DIR = "$PSScriptRoot\Cache\uv"
$env:UV_SYSTEM_CERTS = "true"
$target = "Cache\muscriptor-packages"
if (Test-Path "$target\.ready") { Remove-Item -LiteralPath "$target\.ready" }
# Reuse the separator's PyTorch. Skip the standalone web server and CLI.
& $uv pip install --python $python --target $target --no-deps "muscriptor==0.4.0"
if ($LASTEXITCODE) { throw "Failed to install MuScriptor." }
& $uv pip install --python $python --target $target "huggingface-hub==0.36.0" "mido==1.3.3" "safetensors==0.6.2"
if ($LASTEXITCODE) { throw "Failed to install transcription dependencies." }
& $python -X utf8 -c "import sys; sys.path.insert(0, r'Cache\muscriptor-packages'); import muscriptor,torch; print('MuScriptor runtime ready on', 'CUDA' if torch.cuda.is_available() else 'CPU')"
if ($LASTEXITCODE) { throw "MuScriptor runtime check failed." }
Set-Content -LiteralPath "$target\.ready" -Value "0.4.0"
