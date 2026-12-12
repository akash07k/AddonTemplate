@echo off
setlocal EnableExtensions DisableDelayedExpansion

pushd "%~dp0" >nul 2>&1
if errorlevel 1 (
	>&2 echo Error: Could not open the add-on directory.
	exit /b 1
)

where uv >nul 2>&1
if errorlevel 1 (
	>&2 echo Error: uv was not found on PATH.
	popd
	exit /b 1
)

call uv sync --only-group build --no-install-project --inexact
set "exit_code=%ERRORLEVEL%"
if not "%exit_code%"=="0" goto finished

call uv run --no-sync scons %*
set "exit_code=%ERRORLEVEL%"

:finished
popd
endlocal & exit /b %exit_code%
