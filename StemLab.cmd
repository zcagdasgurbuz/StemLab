@echo off
setlocal
cd /d "%~dp0"
set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\Documents\ComfyUI-Easy-Install\ComfyUI-Easy-Install\python_embeded\python.exe"
if not exist "%PY%" set "PY=python"
node --disable-warning=ExperimentalWarning -e "const fs=require('fs');fs.writeFileSync('frontend/mixer.js',require('node:module').stripTypeScriptTypes(['mixer','models','actions','storage','harmony','tablature','score','analysis'].map(n=>fs.readFileSync('frontend/'+n+'.ts','utf8')).join('\n')))"
if errorlevel 1 goto fail
if "%~1"=="--build-only" exit /b 0
"%PY%" -X utf8 backend\desktop.py
if not errorlevel 1 exit /b 0
:fail
echo Check the prerequisites in README.md.
if not defined STEMLAB_NO_PAUSE pause
exit /b 1
