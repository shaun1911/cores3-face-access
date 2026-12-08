# Build (if needed) and launch the admin tool from the ONE correct output folder.
#
#   .\run.ps1            build + start
#   .\run.ps1 -NoBuild   just start
#
# Why this exists: the solution builds x64, so the exe lands in bin\x64\Release\net48.
# Launching bin\Release\net48 by hand silently runs a stale binary (it happened).
param([switch]$NoBuild)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Join-Path $here 'FaceAccessTool\bin\x64\Release\net48\FaceAccessTool.exe'
$dotnet = 'F:\M5Stack\tools\dotnet-sdk\dotnet.exe'
if (-not (Test-Path $dotnet)) { $dotnet = 'dotnet' }

Get-Process FaceAccessTool -ErrorAction SilentlyContinue | Stop-Process -Force

if (-not $NoBuild) {
    Push-Location $here
    try {
        & $dotnet build 'FaceAccessTool.sln' -c Release | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'build failed' }
    } finally {
        Pop-Location
    }
}

if (-not (Test-Path $exe)) { throw "not built: $exe" }
$exeTime = (Get-Item $exe).LastWriteTime
$srcTime = (Get-Item (Join-Path $here 'FaceAccessTool\MainForm.cs')).LastWriteTime
if ($exeTime -lt $srcTime) {
    Write-Warning "exe ($exeTime) is older than MainForm.cs ($srcTime) - run without -NoBuild"
}
Write-Host "launching $exe"
Start-Process -FilePath $exe
Write-Host "log: $(Join-Path (Split-Path $exe) 'admin.log')"
