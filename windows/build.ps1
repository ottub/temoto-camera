$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
Push-Location $repo
try {
    & '.\.venv\Scripts\python.exe' -m PyInstaller --noconfirm --windowed --onedir --name HandCam --collect-all av --collect-all zeroconf windows/app.py
    if ($LASTEXITCODE -ne 0) { throw 'Application build failed' }
    & '.\.venv\Scripts\python.exe' windows/package.py
    if ($LASTEXITCODE -ne 0) { throw 'Packaging failed' }
} finally { Pop-Location }
