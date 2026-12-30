# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for ST Explorer.
#
# Build with:  pyinstaller build.spec --noconfirm
#   (or: powershell -File scripts/build.ps1)
#
# Produces a single-file GUI executable: dist/STExplorer.exe
#
# The spec bundles:
#   - every src.* submodule (many are imported lazily inside functions, so
#     static analysis alone would miss them — collect_submodules is safe);
#   - the tiktoken BPE loader so token counting works in frozen mode;
#   - any cached tiktoken BPE vocab files (hash-named, in the data-gym
#     cache) so counting works offline;
#   - the symspellpy frequency dictionary so spell checking works offline;
#   - the application icon.

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

APP_NAME = 'STExplorer'
ICON_PATH = Path('src') / 'resources' / 'icons' / 'app.ico'

# --- Data files ------------------------------------------------------------
datas = []

# Application icon (kept as a runtime resource in addition to the EXE icon).
if ICON_PATH.exists():
    datas.append((str(ICON_PATH), str(ICON_PATH.parent.as_posix())))

# Arrow images referenced by the stylesheet (src/ui/styles.py resolves their
# absolute path at runtime, also inside the frozen build): spin-box up/down
# arrows and the combo-box dropdown arrow.
for _arrow_name in ('spin_arrow_up.png', 'spin_arrow_down.png', 'combo_arrow_down.png'):
    _arrow_file = ICON_PATH.parent / _arrow_name
    if _arrow_file.exists():
        datas.append((str(_arrow_file), str(ICON_PATH.parent.as_posix())))
    else:
        print(f'WARNING: missing {_arrow_file} — arrows will not render')

# tiktoken caches BPE vocab files in $TIKTOKEN_CACHE_DIR (default:
# <tempdir>/data-gym-cache) on first use.  Bundling them lets token
# counting work offline in the frozen build; main.py points
# TIKTOKEN_CACHE_DIR at the bundled copy when frozen.
import os
import tempfile

_tiktoken_files: list[Path] = []
_cache_dir = os.environ.get('TIKTOKEN_CACHE_DIR')
_candidates = (
    [Path(_cache_dir)] if _cache_dir
    else [Path(tempfile.gettempdir()) / 'data-gym-cache']
)
for _cache in _candidates:
    if _cache.is_dir():
        # tiktoken names cache files by the SHA-1 hash of their download URL
        # (no file extension), so glob everything rather than '*.tiktoken'.
        _tiktoken_files = sorted(f for f in _cache.iterdir() if f.is_file())
        break

if _tiktoken_files:
    for f in _tiktoken_files:
        datas.append((str(f), 'tiktoken_cache'))
else:
    print(
        'WARNING: no .tiktoken cache files found — the frozen build will '
        'need network access for token counting (run the app once online '
        'first, then rebuild).'
    )

# SymSpell frequency dictionary used by src/spellcheck.py. The frozen build
# resolves it from spellcheck_data/ (see _dictionary_path in src/spellcheck.py);
# an unpacked/dev run reads the copy inside the installed symspellpy package.
try:
    import symspellpy as _symspellpy_pkg

    _spell_dict = (
        Path(_symspellpy_pkg.__file__).resolve().parent
        / 'frequency_dictionary_en_82_765.txt'
    )
except ImportError:
    _spell_dict = None

if _spell_dict is not None and _spell_dict.exists():
    datas.append((str(_spell_dict), 'spellcheck_data'))
else:
    print(
        'WARNING: symspellpy frequency dictionary not found — spell checking '
        'will be disabled in the frozen build (pip install symspellpy, rebuild).'
    )

# --- Hidden imports --------------------------------------------------------
# src has many runtime imports inside functions (dialog modules loaded only
# when a menu item fires); collect every submodule so none are missed.
hiddenimports = collect_submodules('src')
hiddenimports += [
    'PyQt6.sip',
    'tiktoken_ext',
    'tiktoken_ext.openai_public',
    'markdown',
    'symspellpy',
    'editdistpy',
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# Single-file (onefile) GUI executable.  console=False suppresses the console
# window on Windows; set to True when debugging startup failures.
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
)
