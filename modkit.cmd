@echo off
setlocal
if not defined DRG_UE for /f "tokens=2,*" %%A in ('reg query "HKLM\SOFTWARE\EpicGames\Unreal Engine\4.27" /v InstalledDirectory /reg:64 2^>nul') do set "DRG_UE=%%B"
if not defined DRG_UE if exist "%ProgramFiles%\Epic Games\UE_4.27\Engine" set "DRG_UE=%ProgramFiles%\Epic Games\UE_4.27"
set "UE_PY=%DRG_UE%\Engine\Binaries\ThirdParty\Python3\Win64\python.exe"
if exist "%UE_PY%" goto embedded
where py.exe >nul 2>&1
if not errorlevel 1 goto launcher
where python.exe >nul 2>&1
if not errorlevel 1 goto desktop
echo Install Unreal Engine 4.27.2 and set DRG_UE to its UE_4.27 directory. See README.md.
exit /b 1
:embedded
"%UE_PY%" -B -X utf8 "%~dp0Tools\modkit.py" %*
exit /b %errorlevel%
:launcher
py -3 -B -X utf8 "%~dp0Tools\modkit.py" %*
exit /b %errorlevel%
:desktop
python -B -X utf8 "%~dp0Tools\modkit.py" %*
exit /b %errorlevel%
