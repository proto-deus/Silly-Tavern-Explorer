#Requires -Version 5.1
<#
.SYNOPSIS
    Build the ST Explorer application with Nuitka (Windows).
.DESCRIPTION
    Cleans previous artifacts, installs runtime + build dependencies,
    generates the app icon if missing, locates the offline data files to
    bundle (tiktoken BPE cache, symspellpy dictionary), then runs Nuitka
    in standalone mode.

    -Mode onefile: one self-contained exe (payload is zstd-compressed and
    unpacked to a temp dir at every launch).
    -Mode onedir:  a dist folder (zipped for release); instant startup, no
    extraction step.

    Nuitka compiles Python to C, so the first build is slow (10-30+ min): it
    downloads a MinGW64 gcc if no MSVC is present, then compiles everything.
    Later builds reuse the ccache under %LOCALAPPDATA%\Nuitka\Nuitka\Cache.
.NOTES
    Run from the repository root:  powershell -File scripts/build_nuitka.ps1
    Optional release version:      powershell -File scripts/build_nuitka.ps1 -Version 1.04
    Portable folder + zip:         powershell -File scripts/build_nuitka.ps1 -Mode onedir -Version 1.04
#>
param(
    # Release version stamped into the exe's file properties. Defaults to the
    # version in pyproject.toml.
    [string]$Version = '',

    # 'onefile' produces a single self-contained exe; 'onedir' a dist folder
    # (also zipped for release).
    [ValidateSet('onefile', 'onedir')]
    [string]$Mode = 'onedir'
)
$ErrorActionPreference = 'Stop'

Write-Host "=== ST Explorer Build (Nuitka, $Mode) ===" -ForegroundColor Cyan

# Clean previous build artifacts.
Write-Host 'Cleaning previous build artifacts...'
Remove-Item -Recurse -Force dist-nuitka -ErrorAction SilentlyContinue

# Ensure dependencies are installed. zstandard is required by Nuitka's
# onefile mode (it compresses the payload with zstd).
Write-Host 'Installing runtime + build dependencies...'
pip install -r requirements.txt
pip install 'nuitka>=2.0' 'zstandard'

# Generate the app icon if it is missing.
if (-not (Test-Path 'src\resources\icons\app.ico')) {
    Write-Host 'Generating app icon...'
    python scripts\make_icon.py
}

# Resolve the version for the exe's file properties (four dotted parts).
if (-not $Version) {
    $match = Select-String -Path pyproject.toml -Pattern '^version = "(.+)"' | Select-Object -First 1
    if ($match) { $Version = $match.Matches[0].Groups[1].Value }
}
$verParts = @((($Version -replace '[^0-9.]', '') -split '\.') | Where-Object { $_ }) + @('0', '0', '0', '0')
$fileVersion = ($verParts | Select-Object -First 4) -join '.'

$nuitkaArgs = @(
    '--standalone',
    '--enable-plugin=pyqt6',
    '--assume-yes-for-downloads',      # auto-fetch MinGW64 gcc when MSVC is absent
    '--include-package=src',           # src has many lazy imports; include every submodule
    '--include-package=tiktoken_ext',  # tiktoken discovers encodings via entry points
    '--include-distribution-metadata=tiktoken',  # entry points need the dist-info
    '--windows-console-mode=disable',  # GUI app; set to 'attach' when debugging startup
    '--windows-icon-from-ico=src\resources\icons\app.ico',
    '--company-name=ST Explorer',
    '--product-name=ST Explorer',
    '--file-description=ST Explorer',
    "--file-version=$fileVersion",
    "--product-version=$fileVersion",
    '--output-filename=STExplorer.exe',
    '--output-dir=dist-nuitka',
    '--remove-output'
)
if ($Mode -eq 'onefile') {
    $nuitkaArgs += '--onefile'
}

# Bundled resources:
#  - the icons directory (app icon + stylesheet arrow images);
#  - the tiktoken BPE cache so token counting works offline;
#  - the symspellpy frequency dictionary so spell checking works offline.
Write-Host 'Locating bundled data files...'
$nuitkaArgs += '--include-data-dir=src\resources\icons=src\resources\icons'

$tiktokenCache = $env:TIKTOKEN_CACHE_DIR
if (-not $tiktokenCache) { $tiktokenCache = Join-Path $env:TEMP 'data-gym-cache' }
if ((Test-Path $tiktokenCache) -and (Get-ChildItem $tiktokenCache -File)) {
    $nuitkaArgs += "--include-data-dir=$tiktokenCache=tiktoken_cache"
} else {
    Write-Host 'WARNING: no tiktoken cache found - the frozen build will need network access for token counting (run the app once online first, then rebuild).' -ForegroundColor Yellow
}

$spellDict = python -c "import pathlib, symspellpy; print(pathlib.Path(symspellpy.__file__).resolve().parent / 'frequency_dictionary_en_82_765.txt')"
if ($LASTEXITCODE -eq 0 -and (Test-Path $spellDict)) {
    $nuitkaArgs += "--include-data-file=$spellDict=spellcheck_data/frequency_dictionary_en_82_765.txt"
} else {
    Write-Host 'WARNING: symspellpy frequency dictionary not found - spell checking will be disabled in the frozen build.' -ForegroundColor Yellow
}

# Run Nuitka.
Write-Host 'Running Nuitka (compiles to C; first build can take a long time)...'
Write-Host "Version: $fileVersion"
python -m nuitka main.py @nuitkaArgs
if ($LASTEXITCODE -ne 0) {
    Write-Host "Nuitka build failed (exit code $LASTEXITCODE) - not packaging a possibly-broken result." -ForegroundColor Yellow
    exit $LASTEXITCODE
}

# Report the output location. In onedir mode Nuitka leaves 'main.dist'; give
# it the release folder name and zip it for distribution.
$exe = 'dist-nuitka\STExplorer.exe'
if ($Mode -eq 'onedir') {
    $dist = 'dist-nuitka\main.dist'
    $folder = 'dist-nuitka\STExplorer'
    if (Test-Path $dist) {
        # robocopy merges into the target folder and retries files that are
        # briefly locked (e.g. antivirus scanning a freshly written DLL) -
        # Move-Item aborts partway on the first lock and leaves a split dist.
        robocopy $dist $folder /E /MOVE /NFL /NDL /NJH /R:5 /W:2 | Out-Null
        if ($LASTEXITCODE -ge 8) {
            Write-Host "Move failed (robocopy exit code $LASTEXITCODE) - check the output above." -ForegroundColor Yellow
            exit 1
        }
        Remove-Item -Recurse -Force $dist -ErrorAction SilentlyContinue
        $zip = "dist-nuitka\STExplorer-win64-v$Version.zip"
        Write-Host "Creating release zip..."
        Compress-Archive -Path "$folder\*" -DestinationPath $zip -Force
        $size = [math]::Round(((Get-ChildItem $folder -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB, 1)
        Write-Host "Build successful: $folder ($size MB)" -ForegroundColor Green
        $zipSize = [math]::Round((Get-Item $zip).Length / 1MB, 1)
        Write-Host "Release zip: $zip ($zipSize MB)"
        exit 0
    }
    Write-Host 'Build may have failed - main.dist folder not found.' -ForegroundColor Yellow
    exit 1
}

if (Test-Path $exe) {
    $size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host "Build successful: $exe ($size MB)" -ForegroundColor Green
} else {
    Write-Host 'Build may have failed - check the output above.' -ForegroundColor Yellow
    exit 1
}
