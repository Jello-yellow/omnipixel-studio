# Build OmniPixel Studio for Windows.
# Run:  powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1
#       powershell ... -File build_exe.ps1 -FreeCAD "C:\Program Files\FreeCAD 1.0"
#
# Result:
#   dist\OmniPixelStudio\OmniPixelStudio.exe      folder build (starts fast)
#   dist\OmniPixelStudio\source\                  the app source, for reading and rebuilding
#   dist\OmniPixelStudio\freecad\                 the engine, when it is available
#   dist\OmniPixelStudioOneFile.exe               one file, no install needed
#   dist\OmniPixelStudio-Setup-<version>.exe      Windows installer, if Inno Setup is installed

param([string]$FreeCAD = "")

# The microphone recorder needs the sounddevice package. Install it first:
#   pip install sounddevice

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path "omnipixel.ico")) {
    python make_icon.py
}

# --- the FreeCAD engine -----------------------------------------------------
$engineFolder = Join-Path $PSScriptRoot "freecad"
if ($FreeCAD -ne "") {
    if (-not (Test-Path (Join-Path $FreeCAD "FreeCADCmd.exe")) -and
        -not (Test-Path (Join-Path $FreeCAD "bin\FreeCADCmd.exe"))) {
        throw "No FreeCADCmd.exe in $FreeCAD. Point -FreeCAD at a FreeCAD install."
    }
    Write-Host "Copying the FreeCAD engine from $FreeCAD..."
    if (Test-Path $engineFolder) { Remove-Item -Recurse -Force $engineFolder }
    Copy-Item -Recurse -Force $FreeCAD $engineFolder
}
if (Test-Path $engineFolder) {
    # An uninstaller inside the app would delete the engine. Take it out.
    foreach ($drop in @("Uninstall-FreeCAD.exe", "install.log")) {
        foreach ($place in @($engineFolder, (Join-Path $engineFolder "bin"))) {
            $target = Join-Path $place $drop
            if (Test-Path $target) { Remove-Item -Force $target }
        }
    }
    # Debug tools and caches are not needed, and their deep paths break Inno Setup.
    foreach ($drop in @((Join-Path $engineFolder "bin/Lib/site-packages/debugpy"),
                        (Join-Path $engineFolder "bin/Lib/site-packages/pydevd"),
                        (Join-Path $engineFolder "bin/Lib/site-packages/pkg_resources/tests"))) {
        if (Test-Path $drop) { Remove-Item -Recurse -Force $drop }
    }
    Get-ChildItem -Recurse -Force -Directory -Filter "__pycache__" $engineFolder |
        Remove-Item -Recurse -Force
    $engineMB = [math]::Round(((Get-ChildItem -Recurse $engineFolder -File |
        Measure-Object Length -Sum).Sum) / 1MB)
    Write-Host "The build carries the FreeCAD engine ($engineMB MB)."
} else {
    Write-Host "No FreeCAD engine in the build. Exact Solid will ask the user to install it."
    Write-Host "To carry it, install FreeCAD and run: build_exe.ps1 -FreeCAD ""C:\Program Files\FreeCAD 1.0"""
}

$micVersion = ""
try {
    $micVersion = (python -c "import sounddevice; print(sounddevice.__version__)" 2>$null)
} catch {
    $micVersion = ""
}
if ($micVersion) {
    Write-Host "Microphone recording: sounddevice $micVersion goes into the build."
} else {
    Write-Host "Microphone recording: sounddevice is not installed, so this build cannot record."
    Write-Host "Install it and build again: pip install sounddevice"
}

Write-Host "Building the folder version..."
python -m PyInstaller --noconfirm --onedir --windowed `
    --name OmniPixelStudio --icon omnipixel.ico `
    --add-data "assets/freecad-icons;assets/freecad-icons" `
    --collect-all imageio_ffmpeg --collect-all torch --collect-all sounddevice omnipixel-v5.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed for the folder build." }

Write-Host "Copying the source next to the app..."
$sourceFolder = Join-Path $PSScriptRoot "dist\OmniPixelStudio\source"
New-Item -ItemType Directory -Force $sourceFolder | Out-Null
foreach ($name in @("omnipixel-v5.py", "README.md", "build_exe.ps1",
                    "OmniPixelStudio.iss", "requirements.txt", "requirements-gpu.txt")) {
    $file = Join-Path $PSScriptRoot $name
    if (Test-Path $file) { Copy-Item -Force $file $sourceFolder }
}
if (Test-Path "docs") {
    New-Item -ItemType Directory -Force (Join-Path $sourceFolder "docs") | Out-Null
    Copy-Item -Force "docs\*" (Join-Path $sourceFolder "docs")
}
if (Test-Path "assets\freecad-icons") {
    $iconFolder = Join-Path $sourceFolder "assets\freecad-icons"
    New-Item -ItemType Directory -Force $iconFolder | Out-Null
    Copy-Item -Force "assets\freecad-icons\*" $iconFolder
}
if (Test-Path $engineFolder) {
    Write-Host "Copying the engine next to the app..."
    if (Test-Path "dist\OmniPixelStudio\freecad") {
        Remove-Item -Recurse -Force "dist\OmniPixelStudio\freecad"
    }
    Copy-Item -Recurse -Force $engineFolder "dist\OmniPixelStudio\freecad"
}

Write-Host "Building the one-file version..."
python -m PyInstaller --noconfirm --onefile --windowed `
    --name OmniPixelStudioOneFile --icon omnipixel.ico `
    --add-data "assets/freecad-icons;assets/freecad-icons" `
    --collect-all imageio_ffmpeg --collect-all torch --collect-all sounddevice omnipixel-v5.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed for the one-file build." }

Write-Host "The one-file exe has no freecad folder beside it, so Exact Solid there needs an installed FreeCAD."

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
$appVersion = "1.2.1"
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
