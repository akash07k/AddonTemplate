@echo off
setlocal EnableExtensions DisableDelayedExpansion

where uv >nul 2>&1
if errorlevel 1 (
	>&2 echo Error: uv was not found on PATH. Install uv before continuing.
	set "exit_code=1"
	goto finished
)

set "setup_args="
if exist "%~dp0tests\.addon-template-source" set "setup_args=--setup-template-dir "%~dp0.""
call uv run --no-project --with tomlkit python "%~dp0syncAddonTool" --prompt-target %setup_args% & call set "exit_code=%%ERRORLEVEL%%" & echo. & pause & call exit /b %%exit_code%%

:finished
echo.
pause
endlocal & exit /b %exit_code%
