@echo off
setlocal EnableExtensions DisableDelayedExpansion

echo 1. Build with the next local version
echo 2. Build with an explicit version
echo 3. Build a date-based development version
echo 4. Build a debug version with the next local version
echo Q. Quit
set "build_choice="
set /P "build_choice=Choose an option: "
if not defined build_choice goto choice_error
set build_choice| findstr /R /I /X "build_choice=[1234Q]" >nul
if errorlevel 1 goto choice_error
if /I "%build_choice%"=="Q" goto quit
if "%build_choice%"=="3" goto development
if "%build_choice%"=="4" goto debug
if "%build_choice%"=="2" goto explicit_version
goto automatic

:automatic
call "%~dp0build-addon.bat"
exit /b %ERRORLEVEL%

:development
call "%~dp0build-addon.bat" dev=true
exit /b %ERRORLEVEL%

:debug
call "%~dp0build-addon.bat" debug=true
exit /b %ERRORLEVEL%

:explicit_version
set "ADDON_BUILD_VERSION="
set /P "ADDON_BUILD_VERSION=Version: "
if not defined ADDON_BUILD_VERSION (
	>&2 echo Error: A version is required.
	exit /b 1
)
set ADDON_BUILD_VERSION| findstr /R /X "ADDON_BUILD_VERSION=[A-Za-z0-9._+-][A-Za-z0-9._+-]*" >nul
if errorlevel 1 (
	>&2 echo Error: The version may contain only letters, digits, dots, underscores, plus and hyphen.
	exit /b 1
)
call "%~dp0build-addon.bat" "version=%ADDON_BUILD_VERSION%"
exit /b %ERRORLEVEL%

:quit
exit /b 0

:choice_error
>&2 echo Error: Could not read a build selection.
exit /b 1
