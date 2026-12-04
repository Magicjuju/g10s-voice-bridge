# -*- coding: utf-8 -*-
# PyInstaller 打包脚本：生成单文件 exe 到 dist\
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = "python"
if (Test-Path "D:\python\python.exe") { $py = "D:\python\python.exe" }

& $py -m PyInstaller --noconfirm --clean --onefile --noconsole `
    --name G10SVoice `
    --icon "assets\g10s.ico" `
    --collect-all hid --collect-all sounddevice `
    --distpath "dist" --workpath "build" --specpath "build" `
    "src\g10s_voice.py"

if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Write-Host "`n完成：dist\G10SVoice.exe" -ForegroundColor Green