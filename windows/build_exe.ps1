# Bouwt een zelfstandige Windows .exe (dist\MuziekScan\MuziekScan.exe) met PyInstaller
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Lokale Python 3.12 omgeving en pakketten installeren..."
    uv venv --python 3.12 .venv
    uv pip install --python .venv\Scripts\python.exe -e ".[desktop]"
}

Write-Host "Lokale homr-modellen vooraf downloaden voor 100% offline installer..."
.\.venv\Scripts\homr.exe --no-title --init

Write-Host "PyInstaller installeren in .venv..."
uv pip install --python .venv\Scripts\python.exe pyinstaller

Write-Host "MuziekScan.exe bouwen..."
$extraArgs = @()
if (Test-Path ".venv\Lib\site-packages\verovio.libs") {
    $extraArgs += @("--add-binary", ".venv\Lib\site-packages\verovio.libs\*.dll;verovio.libs")
    $extraArgs += @("--add-binary", ".venv\Lib\site-packages\verovio.libs\*.dll;.")
}

.\.venv\Scripts\pyinstaller.exe `
    --noconfirm `
    --clean `
    --windowed `
    --name "MuziekScan" `
    --icon "windows\muziekscan.ico" `
    --paths "src" `
    --add-data "src\muziekscan\web\static;muziekscan\web\static" `
    @extraArgs `
    --collect-all "muziekscan" `
    --collect-all "verovio" `
    --collect-all "rapidocr" `
    --collect-all "rapidocr_onnxruntime" `
    --collect-all "homr" `
    --collect-all "onnxruntime" `
    --collect-all "pypdfium2" `
    --collect-all "pypdfium2_raw" `
    --collect-all "music21" `
    --collect-all "webview" `
    --collect-all "clr_loader" `
    --collect-all "pythonnet" `
    --hidden-import "uvicorn.logging" `
    --hidden-import "uvicorn.loops.auto" `
    --hidden-import "uvicorn.protocols.http.auto" `
    --hidden-import "uvicorn.lifespan.on" `
    "windows\launcher_entry.py"

Write-Host ""
Write-Host "Klaar! Je Windows-app staat in: dist\MuziekScan\MuziekScan.exe" -ForegroundColor Green
