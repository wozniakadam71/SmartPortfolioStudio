@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Smart Portfolio Studio - tworzenie skrotu

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$desktop = [Environment]::GetFolderPath('Desktop');" ^
  "$lnkPath = Join-Path $desktop 'Smart Portfolio Studio.lnk';" ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "$sc = $ws.CreateShortcut($lnkPath);" ^
  "$sc.TargetPath = Join-Path '%APP_DIR%' 'start_app.bat';" ^
  "$sc.WorkingDirectory = '%APP_DIR%';" ^
  "$sc.IconLocation = (Join-Path '%APP_DIR%' 'assets\app_icon.ico') + ',0';" ^
  "$sc.Description = 'Smart Portfolio Studio';" ^
  "$sc.Save();" ^
  "Write-Host ('Utworzono skrot na Pulpicie: ' + $lnkPath) -ForegroundColor Green;"

echo.
pause
