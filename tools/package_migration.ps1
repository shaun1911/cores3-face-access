# 打包迁移包（新电脑继续开发用）
#
#   .\tools\package_migration.ps1                 # 代码 + 模型（不含数据库）
#   .\tools\package_migration.ps1 -IncludeData    # 再加数据库转储（含员工信息，禁止上传！）
#   .\tools\package_migration.ps1 -IncludeMesSdk  # 再加 MES SDK（专有，禁止分发）
#
param(
    [string]$OutDir = 'F:\M5Stack\face-access\dist',
    [switch]$IncludeData,
    [switch]$IncludeMesSdk,
    [switch]$IncludeMariaDb
)

$ErrorActionPreference = 'Stop'
$root = 'F:\M5Stack\face-access'
$stamp = Get-Date -Format 'yyyyMMdd-HHmm'
$stage = Join-Path $OutDir "stage-$stamp"

Write-Host "== staging: $stage"
New-Item -ItemType Directory -Force -Path $stage | Out-Null

# 1) 源码：优先用 git 归档（自动遵守 .gitignore，排除数据库/模型/SDK）
Push-Location $root
if (Test-Path '.git') {
    git archive --format=zip -o (Join-Path $OutDir "source-$stamp.zip") HEAD
    Write-Host "   source zip: source-$stamp.zip"
}
Pop-Location

# 2) 本机资产（GitHub 上没有的部分）
$modelsStage = Join-Path $stage 'models'
New-Item -ItemType Directory -Force -Path $modelsStage | Out-Null
Copy-Item (Join-Path $root 'models\*.onnx') $modelsStage -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path $root 'models\README.md') $modelsStage -Force -ErrorAction SilentlyContinue

if ($IncludeData) {
    New-Item -ItemType Directory -Force -Path (Join-Path $stage 'data') | Out-Null
    Copy-Item (Join-Path $root 'data\afs_dump2.sql') (Join-Path $stage 'data\') -ErrorAction SilentlyContinue
    Copy-Item (Join-Path $root 'data\afs.db') (Join-Path $stage 'data\') -ErrorAction SilentlyContinue
    Write-Host '   + database dump (含员工信息，禁止上传)'
}

if ($IncludeMesSdk) {
    $mes = 'F:\M5Stack\MES_HAI_5.0.4.104\net462'
    if (Test-Path $mes) {
        New-Item -ItemType Directory -Force -Path (Join-Path $stage 'mes-sdk\net462') | Out-Null
        Copy-Item "$mes\*.dll","$mes\*.xml","$mes\*.config" (Join-Path $stage 'mes-sdk\net462') -ErrorAction SilentlyContinue
        Write-Host '   + MES SDK (专有，禁止分发)'
    }
}

if ($IncludeMariaDb) {
    $maria = 'F:\M5Stack\tools\mariadb'
    if (Test-Path $maria) {
        Copy-Item $maria (Join-Path $stage 'mariadb') -Recurse -Force -ErrorAction SilentlyContinue
        Write-Host '   + portable MariaDB (~929 MB)'
    }
}

# 3) 环境快照：新机器照着装
$envReport = Join-Path $stage 'environment.txt'
@(
    "generated : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')",
    "dotnet    : $(try { & 'F:\M5Stack\tools\dotnet-sdk\dotnet.exe' --version } catch { 'n/a' })",
    "python    : $(try { (python --version 2>&1) } catch { 'n/a' })",
    "esp-idf   : F:\M5Stack\tools\esp-idf-6.1.1 (6.1.1)",
    "mariadb   : F:\M5Stack\tools\mariadb  port 3307  user root  db afs/afs2",
    "mes sdk   : F:\M5Stack\MES_HAI_5.0.4.104\net462",
    "board     : M5Stack CoreS3  MAC 7c:4f:ad:af:ae:8c  COM5  16MB flash / 8MB PSRAM(QUAD)",
    "",
    "python deps: pip install numpy opencv-python pymysql pyserial pillow"
) | Set-Content $envReport -Encoding UTF8

# 4) 文档
Copy-Item (Join-Path $root 'docs\MIGRATION.md') $stage -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path $root 'docs\INTEGRATION.md') $stage -Force -ErrorAction SilentlyContinue

# 5) 打成 zip
$zip = Join-Path $OutDir "face-access-assets-$stamp.zip"
Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip -CompressionLevel Optimal -Force
Remove-Item $stage -Recurse -Force

$srcZip = Join-Path $OutDir "source-$stamp.zip"
Write-Host ''
Write-Host '== done'
Get-ChildItem $OutDir -Filter "*$stamp*" | ForEach-Object {
    Write-Host ("   {0}  {1:N1} MB" -f $_.Name, ($_.Length / 1MB))
}
