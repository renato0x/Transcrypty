@echo off
cd /d "%~dp0.."
setlocal enabledelayedexpansion

REM Read version from version.py
for /f "tokens=3 delims= " %%a in ('findstr /b "VERSION" version.py') do (
    set VER=%%a
)
set VER=%VER:"=%
if "%VER%"=="" (
    echo ERROR: Could not read version from version.py
    exit /b 1
)
echo ============================================
echo  Building Transcrypty %VER%
echo ============================================
echo.

REM Step 1: Generate logo assets
echo [1/4] Generating logo assets...
python logo_source.py
if %errorlevel% neq 0 (
    echo ERROR: Logo generation failed with code %errorlevel%
    exit /b %errorlevel%
)
echo Done.
echo.

REM Step 2: Clean previous builds
echo [2/4] Cleaning previous builds...
if exist build rmdir /s /q build
if exist "dist\Transcrypty" rmdir /s /q dist\Transcrypty
if exist "Transcrypty_v%VER%_Setup.exe" del "Transcrypty_v%VER%_Setup.exe"
if exist "Transcrypty_v%VER%_Installer.exe" del "Transcrypty_v%VER%_Installer.exe"
echo Done.
echo.

REM Step 3: PyInstaller
echo [3/4] Running PyInstaller...
pyinstaller Transcrypty.spec
if %errorlevel% neq 0 (
    echo ERROR: PyInstaller failed with code %errorlevel%
    exit /b %errorlevel%
)
echo Done.
echo.

REM Step 4: Inno Setup
echo [4/4] Running Inno Setup...
set "ISCC_EXE="
for /f "delims=" %%i in ('where iscc 2^>nul') do (
    if not defined ISCC_EXE set "ISCC_EXE=%%i"
)
if not defined ISCC_EXE if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" (
    set "ISCC_EXE=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
)
if not defined ISCC_EXE if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" (
    set "ISCC_EXE=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
)
if not defined ISCC_EXE if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" (
    set "ISCC_EXE=%ProgramFiles%\Inno Setup 6\ISCC.exe"
)
if not defined ISCC_EXE (
    echo ERROR: ISCC.exe not found in PATH or standard Inno Setup 6 directories.
    exit /b 1
)
echo Using Inno Setup compiler: "%ISCC_EXE%"
"%ISCC_EXE%" /DMyAppVersion="%VER%" setup.iss
if %errorlevel% neq 0 (
    echo ERROR: Inno Setup failed with code %errorlevel%
    exit /b %errorlevel%
)
echo Done.
echo.

echo Generating SHA-256 checksum...
powershell -NoProfile -Command "$h = (Get-FileHash -Algorithm SHA256 'Transcrypty_v%VER%_Setup.exe').Hash.ToLower(); \"$h  Transcrypty_v%VER%_Setup.exe\" | Set-Content -NoNewline -Encoding ascii 'Transcrypty_v%VER%_Setup.exe.sha256'"
if %errorlevel% neq 0 (
    echo ERROR: SHA-256 generation failed with code %errorlevel%
    exit /b %errorlevel%
)

echo ============================================
echo  SUCCESS: Transcrypty_v%VER%_Setup.exe
echo ============================================
