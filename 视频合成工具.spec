# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['video_compare_tool.py'],
    pathex=[],
    # 打包前把本机 ffmpeg.exe / ffprobe.exe 放到本 spec 同目录（二进制不进 git）；
    # 路径按打包机现场实际填，不要写死别人机器的用户名路径。
    binaries=[('ffmpeg.exe', '.'), ('ffprobe.exe', '.')],
    datas=[],
    hiddenimports=[],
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
    a.binaries,
    a.datas,
    [],
    name='视频合成工具',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
