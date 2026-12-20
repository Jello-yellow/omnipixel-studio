# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('assets/freecad-icons', 'assets/freecad-icons'), ('assets/soundfonts', 'assets/soundfonts'), ('assets/omp_tone_colour.onnx', 'assets'), ('assets/omp_tone_colour_light.onnx', 'assets'), ('assets/omp_tone_colour_hue.onnx', 'assets'), ('assets/omp_tone_colour_detail.onnx', 'assets'), ('assets/omp_tone_colour_hue_detail.onnx', 'assets'), ('assets/omp_blend.onnx', 'assets')]
binaries = []
hiddenimports = ['PyQt6.QtMultimedia', 'omp_create_image', 'omp_create_font', 'omp_create_3d', 'omp_create_codes', 'omp_create_audio', 'omp_audio_formats', 'omp_audio_dialogs', 'omp_card', 'omp_blend', 'omp_preview_cache', 'omp_support', 'omp_video_proxy', 'omp_freecad_pool', 'omp_video_worker', 'omp_engine', 'omp_tab_3d', 'omp_tab_audio', 'omp_tab_video', 'omp_app', 'omp_creator', 'omp_core.formats', 'omp_core.widgets', 'omp_core.model', 'omp_core.lazy', 'omp_core.runtime']
tmp_ret = collect_all('imageio_ffmpeg')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('sounddevice')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('onnxruntime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('numba')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['omnipixel-v5.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='OmniPixelStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['omnipixel.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='OmniPixelStudio',
)
