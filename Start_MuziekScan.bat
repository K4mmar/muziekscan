@echo off
setlocal EnableDelayedExpansion

echo ==================================================
echo   MuziekScan - Zelfstandige Windows Desktop App
echo ==================================================

set "APP_LOCAL=%LOCALAPPDATA%\MuziekScan"
set "VENV_DIR=%APP_LOCAL%\.venv"
set "SRC_UNC=%~dp0"
set "SAMPLES_UNC=%~dp0samples"
set "OUTPUT_UNC=%~dp0output"
if not exist "%APP_LOCAL%" mkdir "%APP_LOCAL%"

REM 1. Zorg dat uv beschikbaar is
where uv >nul 2>&1
if errorlevel 1 (
    if exist "%USERPROFILE%\.local\bin\uv.exe" (
        set "PATH=%USERPROFILE%\.local\bin;%PATH%"
    ) else (
        echo [1/3] uv installeren...
        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
        set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
    )
)

REM 2. Maak lokale Python 3.12 omgeving aan op C:
if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo [2/3] Lokale Python 3.12 omgeving aanmaken...
    uv venv --python 3.12 "%VENV_DIR%"
    if errorlevel 1 (
        echo Fout bij aanmaken van %VENV_DIR%.
        pause
        exit /b 1
    )
)

REM 3. Test vanaf C: (buiten de NAS!) of muziekscan + alle deps echt vast op C: staan
pushd "%APP_LOCAL%"
"%VENV_DIR%\Scripts\python.exe" -c "import muziekscan.desktop, muziekscan.render_preview, fastapi, homr" >nul 2>&1
set "IMPORT_ERR=!ERRORLEVEL!"
popd

if not "!IMPORT_ERR!"=="0" (
    echo [2/3] MuziekScan pakketten installeren/bijwerken op C: ...
    pushd "%SRC_UNC%"
    uv pip install --python "%VENV_DIR%\Scripts\python.exe" --reinstall-package muziekscan ".[desktop]"
    if errorlevel 1 (
        echo Fout bij installeren van pakketten.
        popd
        pause
        exit /b 1
    )
    popd
    echo [3/3] OMR-modellen controleren...
    "%VENV_DIR%\Scripts\homr.exe" --init
) else (
    REM Werk alleen het muziekscan-pakket razendsnel bij (~0.3s) zodat updates direct meegaan
    pushd "%SRC_UNC%"
    uv pip install --python "%VENV_DIR%\Scripts\python.exe" --no-deps --reinstall-package muziekscan . >nul 2>&1
    popd
)

if not exist "%SAMPLES_UNC%" mkdir "%SAMPLES_UNC%"
if not exist "%OUTPUT_UNC%" mkdir "%OUTPUT_UNC%"

REM Laatste check vanaf C: (toont eventuele fout direct in beeld i.p.v. stil te sluiten!)
pushd "%APP_LOCAL%"
"%VENV_DIR%\Scripts\python.exe" -c "import muziekscan.desktop"
if errorlevel 1 (
    echo.
    echo Opstartfout gedetecteerd! Zie bovenstaande melding.
    popd
    pause
    exit /b 1
)

set "PATH=%VENV_DIR%\Scripts;%PATH%"
echo MuziekScan wordt geopend... (sluit dit venster niet zolang de app open staat)
"%VENV_DIR%\Scripts\python.exe" -m muziekscan.desktop --samples-dir "%SAMPLES_UNC%" --output-dir "%OUTPUT_UNC%"
if errorlevel 1 (
    echo.
    echo MuziekScan is gestopt met een fout. Zie bovenstaande melding.
    popd
    pause
    exit /b 1
)
popd
exit /b 0
