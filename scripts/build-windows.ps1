[CmdletBinding()]
param(
    [string]$Python = '',
    [string]$BuildDir = '',
    [switch]$EngineOnly
)
$ErrorActionPreference = 'Stop'
$projectDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (!$BuildDir) { $BuildDir = Join-Path $projectDir '.build' }
$null = New-Item -ItemType Directory -Force $BuildDir
$BuildDir = (Resolve-Path $BuildDir).Path
function Invoke-Checked([scriptblock]$Action) {
    & $Action
    if ($LASTEXITCODE -ne 0) { throw "Build command failed ($LASTEXITCODE): $Action" }
}
if (!$Python) {
    $Python = Join-Path $BuildDir 'venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $Python)) {
        Invoke-Checked { py -3.11 -m venv (Join-Path $BuildDir 'venv') }
    }
    Invoke-Checked { & $Python -m pip install --disable-pip-version-check -r (Join-Path $projectDir 'engine\requirements.txt') 'pyinstaller==6.22.3' }
}
$Python = (Resolve-Path $Python).Path
Push-Location $projectDir
try {
    Invoke-Checked { & $Python -m PyInstaller --noconfirm --workpath (Join-Path $BuildDir 'freeze') --distpath (Join-Path $BuildDir 'frozen') 'scripts\engine.spec' }
    $staged = Join-Path $BuildDir 'frozen\engine'
    $runtime = Join-Path $projectDir 'runtime'
    $null = New-Item -ItemType Directory -Force $runtime
    Get-ChildItem -LiteralPath $staged -Force | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $runtime -Recurse -Force
    }
    if (!$EngineOnly) {
        Invoke-Checked { npm.cmd ci --no-audit --no-fund }
        Invoke-Checked { npm.cmd run check }
        Invoke-Checked { npm.cmd test }
        Invoke-Checked { npm.cmd run tauri -- build --bundles nsis }
    }
} finally { Pop-Location }
