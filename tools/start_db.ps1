# Start the portable MariaDB used by the admin tool (idempotent).
#
#   .\tools\start_db.ps1
#
# The admin tool retries the database every 20 s, so running this while it is
# already open is enough - no restart needed.
$ErrorActionPreference = 'Stop'

$base = 'F:\M5Stack\tools\mariadb'
$bin = Join-Path $base 'mariadb-11.4.14-winx64\bin'
$ini = Join-Path $base 'data\my.ini'
$port = 3307

if (Get-Process mysqld -ErrorAction SilentlyContinue) {
    Write-Host "mysqld already running"
} else {
    if (-not (Test-Path (Join-Path $bin 'mysqld.exe'))) { throw "mysqld not found: $bin" }
    if (-not (Test-Path $ini)) { throw "my.ini not found: $ini" }
    Start-Process -FilePath (Join-Path $bin 'mysqld.exe') `
        -ArgumentList "--defaults-file=$ini", "--port=$port", "--console" `
        -RedirectStandardOutput (Join-Path $env:TEMP 'mysqld.out') `
        -RedirectStandardError (Join-Path $env:TEMP 'mysqld.err') `
        -WindowStyle Hidden
    Start-Sleep -Seconds 6
}

$mysqladmin = Join-Path $bin 'mysqladmin.exe'
# No SQL text here on purpose: Start-Process does not quote arguments containing
# spaces, so keep every token single-word. mysqladmin also prints an ssl warning
# on stderr, hence the redirect.
$out = Join-Path $env:TEMP 'dbcheck.out'
$err = Join-Path $env:TEMP 'dbcheck.err'
$p = Start-Process -FilePath $mysqladmin -NoNewWindow -Wait -PassThru `
    -ArgumentList @('--no-defaults', '-h', '127.0.0.1', '-P', "$port", '-u', 'root', 'ping') `
    -RedirectStandardOutput $out -RedirectStandardError $err
Get-Content $out -ErrorAction SilentlyContinue
if ($p.ExitCode -ne 0) {
    Write-Warning "database not reachable on port $port (exit $($p.ExitCode)); see $err"
} else {
    Write-Host "database is reachable on port $port (afs2)"
}
