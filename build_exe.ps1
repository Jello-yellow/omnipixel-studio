# Build OmniPixel Studio for Windows.
# Run:  powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1
#
# Result:
#   dist\OmniPixelStudio\OmniPixelStudio.exe      folder build (starts fast)
#   dist\OmniPixelStudioOneFile.exe               one file, no install needed
#   dist\OmniPixelStudio-Setup-<version>.exe      Windows installer, if Inno Setup is installed

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path "omnipixel.ico")) {
    python make_icon.py
}

Write-Host "Building the folder version..."
python -m PyInstaller --noconfirm --onedir --windowed `
    --name OmniPixelStudio --icon omnipixel.ico `
    --collect-all imageio_ffmpeg omnipixel-v5.py

Write-Host "Building the one-file version..."
python -m PyInstaller --noconfirm --onefile --windowed `
    --name OmniPixelStudioOneFile --icon omnipixel.ico `
    --collect-all imageio_ffmpeg omnipixel-v5.py

$isccPath = ""
$cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if ($cmd) {
    $isccPath = $cmd.Source
} else {
    foreach ($guess in @(
            (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
            (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"))) {
        if (Test-Path $guess) { $isccPath = $guess; break }
    }
}

$versionLine = Select-String -Path "omnipixel-v5.py" -Pattern '^APP_VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1
$appVersion = "1.0.1"
if ($versionLine) { $appVersion = $versionLine.Matches[0].Groups[1].Value }

if ($isccPath -ne "") {
    Write-Host "Building the installer for version $appVersion..."
    & $isccPath "/DMyAppVersion=$appVersion" "OmniPixelStudio.iss"
} else {
    Write-Host ""
    Write-Host "Inno Setup is not installed, so there is no Setup.exe."
    Write-Host "Get it from https://jrsoftware.org/isdl.php and run this script again."
}

Write-Host ""
Write-Host "Done. The files are in dist\."
