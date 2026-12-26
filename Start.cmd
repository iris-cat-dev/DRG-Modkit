@echo off
setlocal
pushd "%~dp0" || exit /b 1
call modkit.cmd doctor || goto failed
call modkit.cmd build HelloMiner || goto failed
call modkit.cmd verify HelloMiner || goto failed
echo Ready: %CD%\dist\HelloMiner.pak
popd
pause
exit /b 0
:failed
echo Stopped. See the error above and README.md.
popd
pause
exit /b 1
