# Builds dist\CatalogIntel\CatalogIntel.exe. Needs: pip install -e ".[build]"
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
& "$root\.venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed `
    --name CatalogIntel `
    --distpath "$root\dist" --workpath "$root\build" --specpath "$root\build" `
    "$root\packaging\launcher.py"
if ($LASTEXITCODE -ne 0) { throw "The build failed." }
