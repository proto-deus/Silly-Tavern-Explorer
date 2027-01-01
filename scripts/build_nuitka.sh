#!/usr/bin/env bash
#
# Nuitka build for ST Explorer (Linux, run inside Dockerfile.nuitka).
#
# Mirrors scripts/build_nuitka.ps1: locates the offline data files to
# bundle (tiktoken BPE cache, symspellpy frequency dictionary), then runs
# Nuitka in standalone mode.
#
# NUITKA_BUILD_MODE selects the packaging:
#   onefile  - single self-contained ELF binary (dist-linux-nuitka/STExplorer)
#   appimage - standalone dist folder wrapped into a double-clickable AppImage
#              (dist-linux-nuitka/STExplorer-linux-v<VERSION>-x86_64.AppImage)

set -euo pipefail

cd /work

MODE="${NUITKA_BUILD_MODE:-onefile}"

VERSION=$(grep -m1 '^version = ' pyproject.toml | sed 's/version = "\(.*\)"/\1/' | tr -d '\r')
FILE_VERSION=$(echo "$VERSION" | tr -cd '0-9.' | awk -F. '{printf "%d.%d.%d.%d", $1, $2, $3, $4}')

# Pre-cached in the image (TIKTOKEN_CACHE_DIR); warn if missing.
if [ -d "${TIKTOKEN_CACHE_DIR:-}" ] && [ -n "$(ls -A "$TIKTOKEN_CACHE_DIR" 2>/dev/null)" ]; then
    echo "Using tiktoken cache: $TIKTOKEN_CACHE_DIR"
else
    echo "WARNING: no tiktoken cache found - the frozen build will need network access for token counting." >&2
    unset TIKTOKEN_CACHE_DIR
fi

SPELL_DICT=$(python -c "import pathlib, symspellpy; print(pathlib.Path(symspellpy.__file__).resolve().parent / 'frequency_dictionary_en_82_765.txt')")
if [ ! -f "$SPELL_DICT" ]; then
    echo "WARNING: symspellpy frequency dictionary not found - spell checking will be disabled." >&2
    SPELL_DICT=""
fi

DATA_ARGS=(--include-data-dir=src/resources/icons=src/resources/icons)
if [ -n "${TIKTOKEN_CACHE_DIR:-}" ]; then
    DATA_ARGS+=(--include-data-dir="$TIKTOKEN_CACHE_DIR=tiktoken_cache")
fi
if [ -n "$SPELL_DICT" ]; then
    DATA_ARGS+=(--include-data-file="$SPELL_DICT=spellcheck_data/frequency_dictionary_en_82_765.txt")
fi

mkdir -p dist-linux-nuitka

NUITKA_ARGS=(
    main.py
    --standalone
    --enable-plugin=pyqt6
    --assume-yes-for-downloads
    --include-package=src
    --include-package=tiktoken_ext
    --include-distribution-metadata=tiktoken
    --company-name="ST Explorer"
    --product-name="ST Explorer"
    --file-description="ST Explorer"
    --file-version="$FILE_VERSION"
    --product-version="$FILE_VERSION"
    --output-filename=STExplorer
    --output-dir=dist-linux-nuitka
    --remove-output
    "${DATA_ARGS[@]}"
)

if [ "$MODE" = "onefile" ]; then
    NUITKA_ARGS+=(--onefile)
fi

python -m nuitka "${NUITKA_ARGS[@]}"

if [ "$MODE" != "appimage" ]; then
    echo "Build successful: dist-linux-nuitka/STExplorer"
    ls -lh dist-linux-nuitka/STExplorer
    exit 0
fi

# --- Package the standalone dist folder as an AppImage ----------------------
# The dist folder keeps its internal relative layout when copied whole into
# usr/bin/, so the binary finds its bundled libraries and data files.
DIST=dist-linux-nuitka/main.dist
APPDIR=dist-linux-nuitka/STExplorer.AppDir
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin"
cp -a "$DIST/." "$APPDIR/usr/bin/"
chmod +x "$APPDIR/usr/bin/STExplorer"

cat > "$APPDIR/STExplorer.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ST Explorer
Comment=Browse, edit and manage SillyTavern character cards
Exec=STExplorer
Icon=STExplorer
Categories=Utility;
Terminal=false
StartupNotify=true
X-AppImage-Version=${VERSION}
EOF

cp src/resources/icons/app.png "$APPDIR/STExplorer.png"
cp "$APPDIR/STExplorer.png" "$APPDIR/.DirIcon"

# AppRun is the AppImage's entry point: without it the bootstrap mounts the
# image and then fails with 'execv error: No such file or directory'. It
# resolves the mount point from its own location and execs the binary.
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/STExplorer" "$@"
EOF
chmod +x "$APPDIR/AppRun"

/opt/appimagetool-x86_64.AppImage --appimage-extract-and-run "$APPDIR" \
    "dist-linux-nuitka/STExplorer-linux-v${VERSION}-x86_64.AppImage"

echo "Build successful: dist-linux-nuitka/STExplorer-linux-v${VERSION}-x86_64.AppImage"
ls -lh dist-linux-nuitka/*.AppImage
