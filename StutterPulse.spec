# -*- mode: python ; coding: utf-8 -*-
"""Build PyInstaller StutterPulse 5.1 per Windows x64.

L'app distribuita e' desktop. Helper ETW, overlay e backend shader vengono inclusi
solo se gia' compilati nei percorsi nativi previsti; PresentMon resta gestito
da packaging/build_windows.ps1 con verifica hash e licenza MIT.
"""

from pathlib import Path

ROOT = Path(SPECPATH)

datas = []
for source, destination in (
    (ROOT / "ui", "ui"),
    (ROOT / "PARTS_MANIFEST.json", "."),
    (ROOT / "READ_ME_FIRST.txt", "."),
    (ROOT / "CHANGELOG_V51.txt", "."),
    (ROOT / "THIRD_PARTY_NOTICES.txt", "."),
    (ROOT / "docs" / "V51_INSTALL.md", "docs"),
    (ROOT / "tools" / "PUT_PRESENTMON_HERE.txt", "tools"),
    (ROOT / "packaging" / "PRESENTMON_MIT_NOTICE.txt", "tools"),
):
    if source.exists():
        datas.append((str(source), destination))

binaries = []
native_search_roots = (
    ROOT / "build" / "native" / "Release",
    ROOT / "native" / "build" / "Release",
    ROOT / "native" / "build",
    ROOT / "packaging" / "bin",
)
for executable_name in (
    "StutterPulseNativeHelper.exe",
    "StutterPulseOverlay.exe",
    "StutterPulseShaderHelper.exe",
):
    for search_root in native_search_roots:
        candidate = search_root / executable_name
        if candidate.is_file():
            binaries.append((str(candidate), "."))
            break

a = Analysis(
    [str(ROOT / "desktop_app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["psutil"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest"],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="StutterPulse",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "ui" / "stutterpulse.ico"),
    version=str(ROOT / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="StutterPulse",
)
