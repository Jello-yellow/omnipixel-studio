# OmniPixel Studio

![OmniPixel Studio](docs/screenshot.png)

A PyQt6 image editor in one Python file.

## Download for Windows

Get any of these from the v1.0.1 release:
https://github.com/Jello-yellow/omnipixel-studio/releases/tag/v1.0.1

### Easiest: the installer (about 96 MB)

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.0.1/OmniPixelStudio-Setup-1.0.1.exe

1. Download the Setup file.
2. Run it. It installs for your user account, so it needs no admin rights.
3. Start the app from the desktop shortcut or the Start menu.

The installer also adds an uninstaller to the Start menu.

### One file, no install (about 136 MB)

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.0.1/OmniPixelStudio.exe

Download the single exe and double-click it. It unpacks itself at each start,
so the window takes about 5 seconds to show.

### Folder build (about 137 MB)

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.0.1/OmniPixelStudio-v1.0.1-win64.zip

1. Unpack the zip.
2. Run `OmniPixelStudio.exe` from the `OmniPixelStudio` folder.

Keep the `_internal` folder beside the exe. The app needs it.

## Updates

The app asks GitHub for a newer release 6 seconds after it opens. Help >
Check for Updates does the same on demand.

Every file it downloads must match the `sha256` checksum that GitHub reports
for the release. A file that does not match is refused and deleted, and
nothing is installed.

Set `OMNIPIXEL_NO_UPDATE=1` to stop the start-up check.

All releases: https://github.com/Jello-yellow/omnipixel-studio/releases

## Run from source

1. Install Python 3.10 or newer. Use 64-bit Python on Windows.
2. Install the packages:

   ```
   pip install PyQt6 numpy opencv-python pillow imageio-ffmpeg
   ```

3. Start the app:

   ```
   python omnipixel-v5.py
   ```

`rawpy` is optional. Install it to open camera RAW files:

```
pip install rawpy
```

## Build for Windows

You need Windows and PyInstaller.

1. Install PyInstaller:

   ```
   pip install pyinstaller
   ```

2. Run the build script from the repo folder:

   ```
   powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1
   ```

3. Find the results in `dist\`:
   - `OmniPixelStudio\OmniPixelStudio.exe`: folder build
   - `OmniPixelStudioOneFile.exe`: one-file build
   - `OmniPixelStudio-Setup-<version>.exe`: installer

The script makes `omnipixel.ico` first if the file is missing.

The installer needs Inno Setup 6. Get it from https://jrsoftware.org/isdl.php.
Without it the script still makes the two exe builds and says so.

## Tests

The tests run without a screen:

```
QT_QPA_PLATFORM=offscreen python tests/test_editor.py < /dev/null
```

In PowerShell:

```
$env:QT_QPA_PLATFORM="offscreen"; python tests/test_editor.py
```
