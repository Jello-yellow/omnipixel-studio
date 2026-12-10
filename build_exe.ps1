# Build OmniPixel Studio as a Windows app folder.
# Run:  powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1
#
# Result: dist\OmniPixelStudio\OmniPixelStudio.exe

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path "omnipixel.ico")) {
    python make_icon.py
}

python -m PyInstaller --noconfirm --clean --onedir --windowed `
    --name OmniPixelStudio --icon omnipixel.ico `
    --collect-all imageio_ffmpeg omnipixel-v5.py

Write-Host ""
Write-Host "Build done. Start the app with dist\OmniPixelStudio\OmniPixelStudio.exe"
