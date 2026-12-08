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

$mysql = Join-Path $bin 'mysql.exe'
# mysql.exe always writes an ssl warning to stderr; run it through Start-Process so
# PowerShell's NativeCommandError handling does not turn that into a terminating error.
$out = Join-Path $env:TEMP 'dbcheck.out'
$err = Join-Path $env:TEMP 'dbcheck.err'
$p = Start-Process -FilePath $mysql -NoNewWindow -Wait -PassThru `
    -ArgumentList @('--no-defaults', '-h', '127.0.0.1', '-P', "$port", '-u', 'root', 'afs2',
                    '-e', 'SELECT COUNT(*) AS staff FROM t_staff;') `
    -RedirectStandardOutput $out -RedirectStandardError $err
Get-Content $out -ErrorAction SilentlyContinue
if ($p.ExitCode -ne 0) {
    Write-Warning "cannot query afs2 (exit $($p.ExitCode)); see $err"
} else {
    Write-Host "database afs2 is reachable on port $port"
}
