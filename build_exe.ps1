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

param([string]$FreeCAD = "", [switch]$Torch)

# The microphone recorder needs the sounddevice package. Install it first:
#   pip install sounddevice

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# --- keep the split modules in the spec files --------------------------------
# PyInstaller writes new .spec files on every build. Put these names back when
# a build leaves any of them out.
$splitHiddenImports = @("omp_engine", "omp_tab_3d", "omp_tab_audio",
                        "omp_tab_video", "omp_app", "omp_creator",
                        "omp_create_codes", "omp_core.runtime")

function Repair-SpecHiddenImports([string]$SpecPath) {
    if (-not (Test-Path $SpecPath)) { return }
    $text = Get-Content -Raw $SpecPath
    $missing = @()
    $quoteChars = '[''"]'
    foreach ($name in $splitHiddenImports) {
        if ($text -notmatch ($quoteChars + [regex]::Escape($name) + $quoteChars)) {
            $missing += "'" + $name + "'"
        }
    }
    if ($missing.Count -eq 0) { return }
    $line = "hiddenimports += [" + ($missing -join ", ") + "]"
    $pattern = [regex]'(?s)(hiddenimports\s*=\s*\[[^\]]*\])'
    $text = $pattern.Replace($text, "`$1`r`n$line", 1)
    Set-Content -Path $SpecPath -Value $text -NoNewline
    Write-Host "Added hidden imports back to $SpecPath."
}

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

# --- the card packages ------------------------------------------------------
# ONNX Runtime with DirectML reaches AMD, Intel and NVIDIA cards on Windows 10
# and 11. It is small, so every build carries it.
$cardFlags = @()
$onnxVersion = ""
try {
    $onnxVersion = (python -c "import onnxruntime; print(onnxruntime.__version__)" 2>$null)
} catch {
    $onnxVersion = ""
}
if ($onnxVersion) {
    $cardFlags += "--collect-all", "onnxruntime"
    Write-Host "Picture work on a card: onnxruntime $onnxVersion goes into the build."
} else {
    Write-Host "Picture work on a card: onnxruntime is not installed, so this build uses the CPU."
    Write-Host "Install it and build again: pip install onnxruntime-directml"
}

# Numba compiles the layer blend for big pictures. It is optional, so it only
# goes in when it is installed.
$numbaFlags = @()
$numbaVersion = ""
try {
    $numbaVersion = (python -c "import numba; print(numba.__version__)" 2>$null)
} catch {
    $numbaVersion = ""
}
if ($numbaVersion) {
    $numbaFlags += "--collect-all", "numba"
    Write-Host "Compiled blend kernel: numba $numbaVersion goes into the build."
} else {
    Write-Host "Compiled blend kernel: numba is not installed, so the NumPy path is used."
    Write-Host "Install it and build again: pip install numba"
}

# PyTorch is a second card path for NVIDIA and Apple cards. It is about 490 MB
# in the build, so it only goes in when you ask for it with -Torch.
$torchFlags = @()
if ($Torch) {
    $torchVersion = ""
    try {
        $torchVersion = (python -c "import torch; print(torch.__version__)" 2>$null)
    } catch {
        $torchVersion = ""
    }
    if ($torchVersion) {
        $torchFlags += "--collect-all", "torch"
        Write-Host "Second card path: torch $torchVersion goes into the build."
    } else {
        Write-Host "Second card path: torch is not installed, so it stays out."
    }
} else {
    Write-Host "Second card path: PyTorch stays out of the build. Add -Torch to carry it."
}

Write-Host "Building the folder version..."
python -m PyInstaller --noconfirm --onedir --windowed `
    --name OmniPixelStudio --icon omnipixel.ico `
    --add-data "assets/freecad-icons;assets/freecad-icons" `
    --add-data "assets/soundfonts;assets/soundfonts" `
    --hidden-import PyQt6.QtMultimedia `
    --hidden-import omp_create_image --hidden-import omp_create_font `
    --hidden-import omp_create_3d --hidden-import omp_create_codes `
    --hidden-import omp_create_audio `
    --hidden-import omp_audio_formats --hidden-import omp_audio_dialogs `
    --collect-all imageio_ffmpeg --collect-all sounddevice `
    --hidden-import omp_card --hidden-import omp_blend `
    --hidden-import omp_preview_cache --hidden-import omp_support `
    --hidden-import omp_video_proxy --hidden-import omp_freecad_pool `
    --hidden-import omp_video_worker `
    --hidden-import omp_engine --hidden-import omp_tab_3d `
    --hidden-import omp_tab_audio --hidden-import omp_tab_video `
    --hidden-import omp_app --hidden-import omp_creator `
    --hidden-import omp_core.formats --hidden-import omp_core.widgets `
    --hidden-import omp_core.model --hidden-import omp_core.lazy `
    --hidden-import omp_core.runtime `
    --add-data "assets/omp_tone_colour.onnx;assets" `
    --add-data "assets/omp_tone_colour_light.onnx;assets" `
    --add-data "assets/omp_tone_colour_hue.onnx;assets" `
    --add-data "assets/omp_tone_colour_detail.onnx;assets" `
    --add-data "assets/omp_tone_colour_hue_detail.onnx;assets" `
    --add-data "assets/omp_blend.onnx;assets" `
    @cardFlags @torchFlags @numbaFlags omnipixel-v5.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed for the folder build." }
Repair-SpecHiddenImports (Join-Path $PSScriptRoot "OmniPixelStudio.spec")

Write-Host "Copying the source next to the app..."
$sourceFolder = Join-Path $PSScriptRoot "dist\OmniPixelStudio\source"
New-Item -ItemType Directory -Force $sourceFolder | Out-Null
foreach ($name in @("omnipixel-v5.py", "omp_create_image.py",
                    "omp_create_font.py", "omp_create_codes.py",
                    "omp_create_3d.py",
                    "omp_create_audio.py", "omp_audio_formats.py",
                    "omp_audio_dialogs.py", "omp_card.py", "omp_blend.py",
                    "omp_preview_cache.py", "omp_support.py",
                    "omp_video_proxy.py", "omp_video_worker.py",
                    "omp_engine.py", "omp_tab_3d.py", "omp_tab_audio.py",
                    "omp_tab_video.py", "omp_app.py", "omp_creator.py",
                    "omp_freecad_pool.py", "README.md",
                    "build_exe.ps1", "OmniPixelStudio.iss", "requirements.txt",
                    "requirements-gpu.txt")) {
    $file = Join-Path $PSScriptRoot $name
    if (Test-Path $file) { Copy-Item -Force $file $sourceFolder }
}
if (Test-Path "omp_core") {
    $coreFolder = Join-Path $sourceFolder "omp_core"
    New-Item -ItemType Directory -Force $coreFolder | Out-Null
    Copy-Item -Force "omp_core\*.py" $coreFolder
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
if (Test-Path "assets\soundfonts") {
    $bankFolder = Join-Path $sourceFolder "assets\soundfonts"
    New-Item -ItemType Directory -Force $bankFolder | Out-Null
    Copy-Item -Force "assets\soundfonts\*" $bankFolder
}
if (Test-Path "assets") {
    # Card graphs: the source copy can run with card support too.
    $onnxFiles = Get-ChildItem -Path "assets" -Filter "*.onnx" -File
    if ($onnxFiles) {
        $modelFolder = Join-Path $sourceFolder "assets"
        New-Item -ItemType Directory -Force $modelFolder | Out-Null
        $onnxFiles | Copy-Item -Destination $modelFolder -Force
    }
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
    --add-data "assets/soundfonts;assets/soundfonts" `
    --hidden-import PyQt6.QtMultimedia `
    --hidden-import omp_create_image --hidden-import omp_create_font `
    --hidden-import omp_create_3d --hidden-import omp_create_codes `
    --hidden-import omp_create_audio `
    --hidden-import omp_audio_formats --hidden-import omp_audio_dialogs `
    --collect-all imageio_ffmpeg --collect-all sounddevice `
    --hidden-import omp_card --hidden-import omp_blend `
    --hidden-import omp_preview_cache --hidden-import omp_support `
    --hidden-import omp_video_proxy --hidden-import omp_freecad_pool `
    --hidden-import omp_video_worker `
    --hidden-import omp_engine --hidden-import omp_tab_3d `
    --hidden-import omp_tab_audio --hidden-import omp_tab_video `
    --hidden-import omp_app --hidden-import omp_creator `
    --hidden-import omp_core.formats --hidden-import omp_core.widgets `
    --hidden-import omp_core.model --hidden-import omp_core.lazy `
    --hidden-import omp_core.runtime `
    --add-data "assets/omp_tone_colour.onnx;assets" `
    --add-data "assets/omp_tone_colour_light.onnx;assets" `
    --add-data "assets/omp_tone_colour_hue.onnx;assets" `
    --add-data "assets/omp_tone_colour_detail.onnx;assets" `
    --add-data "assets/omp_tone_colour_hue_detail.onnx;assets" `
    --add-data "assets/omp_blend.onnx;assets" `
    @cardFlags @torchFlags @numbaFlags omnipixel-v5.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed for the one-file build." }
Repair-SpecHiddenImports (Join-Path $PSScriptRoot "OmniPixelStudioOneFile.spec")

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
$appVersion = "1.5.2"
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
