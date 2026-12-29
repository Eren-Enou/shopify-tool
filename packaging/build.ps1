# Builds the portable Windows release in dist\. Needs: uv sync --extra dev --extra build --locked
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
& "$root\.venv\Scripts\python.exe" "$PSScriptRoot\release.py" @args
if ($LASTEXITCODE -ne 0) { throw "The build failed." }
