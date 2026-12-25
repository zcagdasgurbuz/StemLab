$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $compiler /nologo /target:winexe /optimize+ "/win32icon:$PSScriptRoot\frontend\StemLab.ico" /reference:System.Windows.Forms.dll "/out:$PSScriptRoot\StemLab.exe" "$PSScriptRoot\backend\Launcher.cs"
if ($LASTEXITCODE -ne 0) { throw 'Could not build the StemLab launcher.' }
