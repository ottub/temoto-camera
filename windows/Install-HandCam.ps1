param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\HandCam'),
    [switch]$NoShortcut,
    [switch]$NoLaunch
)
$ErrorActionPreference = 'Stop'
$sourceDir = Join-Path $PSScriptRoot 'HandCam'
if (-not (Test-Path -LiteralPath (Join-Path $sourceDir 'HandCam.exe'))) {
    throw 'HandCam.exe was not found. Extract the entire distribution ZIP first.'
}
$resolvedInstall = [IO.Path]::GetFullPath($InstallDir)
$targetExe = Join-Path $resolvedInstall 'HandCam.exe'
if (Get-Process -Name HandCam -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $targetExe }) {
    throw 'Close the installed HandCam application before updating it, then run this installer again.'
}
$marker = Join-Path $resolvedInstall 'handcam-install.json'
if ((Test-Path -LiteralPath $resolvedInstall) -and
    (Get-ChildItem -LiteralPath $resolvedInstall -Force | Select-Object -First 1) -and
    -not (Test-Path -LiteralPath $marker)) {
    throw 'Destination is not an existing HandCam installation. Choose an empty directory.'
}
New-Item -ItemType Directory -Force -Path $resolvedInstall | Out-Null
Copy-Item -Path (Join-Path $sourceDir '*') -Destination $resolvedInstall -Recurse -Force
@{app='HandCam';version='0.2.0';directory=$resolvedInstall} | ConvertTo-Json |
    Set-Content -LiteralPath $marker -Encoding UTF8
if (-not $NoShortcut) {
    $shortcutDir = [Environment]::GetFolderPath('Programs')
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut((Join-Path $shortcutDir 'HandCam.lnk'))
    $shortcut.TargetPath = Join-Path $resolvedInstall 'HandCam.exe'
    $shortcut.WorkingDirectory = $resolvedInstall
    $shortcut.Description = 'HandCam iPhone camera receiver'
    $shortcut.Save()
}
Write-Output "HandCam installed: $resolvedInstall"
if (-not $NoLaunch) {
    Start-Process -FilePath (Join-Path $resolvedInstall 'HandCam.exe') -WindowStyle Hidden
}
