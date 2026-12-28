#Requires -Version 5.1
<#
.SYNOPSIS
    Build the ST Explorer application with PyInstaller.
.DESCRIPTION
    Cleans previous build artifacts, installs runtime + build dependencies,
    generates the app icon if missing, runs PyInstaller, and reports the
    resulting executable location and size.
.NOTES
    Run from the repository root:  powershell -File scripts/build.ps1
#>
$ErrorActionPreference = 'Stop'

Write-Host '=== ST Explorer Build ===' -ForegroundColor Cyan

# Clean previous build artifacts.
Write-Host 'Cleaning previous build artifacts...'
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue

# Ensure dependencies are installed.
Write-Host 'Installing runtime + build dependencies...'
pip install -r requirements.txt
pip install -r requirements-dev.txt

# Generate the app icon if it is missing.
if (-not (Test-Path 'src\resources\icons\app.ico')) {
    Write-Host 'Generating app icon...'
    python scripts\make_icon.py
}

# Run PyInstaller.
Write-Host 'Running PyInstaller...'
pyinstaller build.spec --noconfirm

# Report the output location.
$exe = 'dist\STExplorer.exe'
if (Test-Path $exe) {
    $size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host "Build successful: $exe ($size MB)" -ForegroundColor Green
} else {
    Write-Host 'Build may have failed - check the output above.' -ForegroundColor Yellow
    exit 1
}
