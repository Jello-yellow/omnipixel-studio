# OmniPixel Studio

![OmniPixel Studio](docs/screenshot.png)

A PyQt6 image editor in one Python file.

## Download the Windows build

Get the ready-to-run app from the v1.0.0 release:

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.0.0/OmniPixelStudio-v1.0.0-win64.zip

1. Unpack the zip.
2. Run `OmniPixelStudio.exe` from the `OmniPixelStudio` folder.

Keep the `_internal` folder beside the exe. The app needs it.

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

## Build the exe

You need Windows and PyInstaller.

1. Install PyInstaller:

   ```
   pip install pyinstaller
   ```

2. Run the build script from the repo folder:

   ```
   powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1
   ```

3. Find the result in `dist\OmniPixelStudio\`. Start the app with `dist\OmniPixelStudio\OmniPixelStudio.exe`.

The script makes `omnipixel.ico` first if the file is missing. The build is a folder, not one file. Keep the `_internal` folder beside the exe.

## Tests

The tests run without a screen:

```
QT_QPA_PLATFORM=offscreen python tests/test_editor.py < /dev/null
```

In PowerShell:

```
$env:QT_QPA_PLATFORM="offscreen"; python tests/test_editor.py
```
