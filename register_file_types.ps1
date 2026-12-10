# Let Windows open OmniPixel Studio with a double-click.
# Run it once:  powershell -NoProfile -ExecutionPolicy Bypass -File register_file_types.ps1
#
# This changes only your own user settings (HKEY_CURRENT_USER), not the whole computer.
# It needs the built app at dist\OmniPixelStudio\OmniPixelStudio.exe.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$exe = Join-Path $PSScriptRoot "dist\OmniPixelStudio\OmniPixelStudio.exe"
if (-not (Test-Path $exe)) {
    Write-Host "Build the app first: powershell -File build_exe.ps1"
    exit 1
}

$app = "OmniPixel.Studio"
$cmd = '"' + $exe + '" "%1"'

New-Item -Path "HKCU:\Software\Classes\$app" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\Classes\$app" -Name "(Default)" -Value "OmniPixel Project"
New-Item -Path "HKCU:\Software\Classes\$app\DefaultIcon" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\Classes\$app\DefaultIcon" -Name "(Default)" -Value $exe
New-Item -Path "HKCU:\Software\Classes\$app\shell\open\command" -Force | Out-Null
Set-ItemProperty -Path "HKCU:\Software\Classes\$app\shell\open\command" -Name "(Default)" -Value $cmd

foreach ($ext in @(".omp", ".psd", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp")) {
    New-Item -Path "HKCU:\Software\Classes\$app\OpenWithProgids" -Force | Out-Null
    New-ItemProperty -Path "HKCU:\Software\Classes\$app\OpenWithProgids" -Name $ext `
        -Value "" -PropertyType String -Force | Out-Null
    New-Item -Path "HKCU:\Software\Classes\$ext\OpenWithProgids" -Force | Out-Null
    New-ItemProperty -Path "HKCU:\Software\Classes\$ext\OpenWithProgids" -Name $app `
        -Value "" -PropertyType String -Force | Out-Null
}

Write-Host "Done. Right-click a file and use 'Open with' > OmniPixel Project."
Write-Host "For .omp files Windows may still ask once; pick the app and tick 'Always'."
