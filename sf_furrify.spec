# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for the Starfield furrifier exe, released on GitHub.
#
# Usage (from the FSFTools folder):
#     pyinstaller sf_furrify.spec --noconfirm --clean
#
# Output, zipped whole as dist/sf_furrify-v<version>.zip:
#     dist/sf_furrify/sf_furrify.exe   the command line furrifier (console)
#     dist/sf_furrify/_internal/       Python, fsftools, PyNifly's pyn and NiflyDLL.dll, esplib
#     dist/sf_furrify/texconv.exe      Microsoft's DirectXTex texconv, for the FaceGen bake
#     dist/sf_furrify/docs/            the scheme and race TOML guides
#     dist/sf_furrify/RELEASE_NOTES.md
#
# The scheme and race TOMLs aren't here: the FSF mod ships them in Data\FSFTools\furrify, where
# the furrifier looks for them. builtin.toml (classification rules) is inside the package.
#
# NiflyDLL is the Release build. Build it first (MSBuild NiflyDLL.sln, Configuration=Release):
# the Debug build needs Visual Studio's debug runtime, which players don't have.
#
# When frozen, fsftools.deps skips its PyNifly search (pyn is bundled) and fsftools.texconv
# looks beside the exe first. pyn.niflydll loads NiflyDLL.dll from _internal, unless
# PYNIFLY_DEV_ROOT is set, which only a PyNifly developer's machine has.

import os
import re as _re
import shutil
import zipfile
from pathlib import Path

ROOT = Path(SPECPATH)
PYNIFLY_ROOT = r'C:\Modding\PyNifly\io_scene_nifly'
NIFLY_DLL = r'C:\Modding\PyNifly\NiflyDLL\x64\Release\NiflyDLL.dll'
TEXCONV = r'C:\Modding\Tools\[Xmh] Tools\Utils\texconv.exe'
DOCS = ['Scheme.md', 'Race_TOML.md', 'Designing_NPCs.md', 'Crowd_Race_Instructions.md']

_m = _re.search(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]",
                (ROOT / 'fsftools' / '__init__.py').read_text(encoding='utf-8'), _re.M)
if not _m:
    raise SystemExit('could not read __version__ from fsftools/__init__.py')
VERSION = _m.group(1)
print(f'SF furrifier v{VERSION}')

a = Analysis(
    ['sf_furrify.py'],
    pathex=[str(ROOT), PYNIFLY_ROOT],
    binaries=[(NIFLY_DLL, '.')],
    datas=[(str(ROOT / 'fsftools' / 'builtin.toml'), 'fsftools')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Blender's API, if anything asks for it, isn't there: pyn never needs it.
    excludes=['bpy', 'mathutils', 'tkinter', 'matplotlib', 'PySide6', 'PyQt5', 'PyQt6'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='sf_furrify',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='sf_furrify',
)

# --- Loose files beside the exe, then the zip -----------------------------

dist = Path(DISTPATH) / coll.name
shutil.copyfile(TEXCONV, dist / 'texconv.exe')
(dist / 'docs').mkdir(exist_ok=True)
for name in DOCS:
    shutil.copyfile(ROOT / 'docs' / name, dist / 'docs' / name)
shutil.copyfile(ROOT / 'RELEASE_NOTES.md', dist / 'RELEASE_NOTES.md')

zip_path = Path(DISTPATH) / f'sf_furrify-v{VERSION}.zip'
with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in sorted(dist.rglob('*')):
        if f.is_file():
            z.write(f, Path('sf_furrify') / f.relative_to(dist))
print(f'Wrote {zip_path} ({zip_path.stat().st_size / 2**20:.1f} MB)')
