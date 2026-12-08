# Create a private GitHub repo and push, using the cached credential.
# The token is never written to the console or to disk by this script.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$repoName = 'cores3-face-access'
$repoDesc = 'M5Stack CoreS3 face access + station skill verification (WinForms admin + ESP-IDF firmware)'

# 1) fetch the cached credential without echoing it
$cred = "protocol=https`nhost=github.com`n`n" | git credential fill 2>$null
$username = ($cred | Select-String '^username=').ToString() -replace '^username=', ''
$token = ($cred | Select-String '^password=').ToString() -replace '^password=', ''
if (-not $token) { throw 'no cached github credential' }
Write-Output "cached account: $username (token length $($token.Length))"

$headers = @{ Authorization = "token $token"; Accept = 'application/vnd.github+json'; 'User-Agent' = 'face-access' }

# 2) who am I (confirms the token works)
try {
    $me = Invoke-RestMethod -Uri 'https://api.github.com/user' -Headers $headers -TimeoutSec 30
    Write-Output "authenticated as: $($me.login)"
} catch {
    throw "GitHub API rejected the cached credential: $($_.Exception.Message)"
}

# 3) create the repo if it does not exist (private by default)
$repoUrl = "https://api.github.com/repos/$($me.login)/$repoName"
$exists = $false
try { Invoke-RestMethod -Uri $repoUrl -Headers $headers -TimeoutSec 30 | Out-Null; $exists = $true } catch { $exists = $false }

if (-not $exists) {
    $body = @{ name = $repoName; description = $repoDesc; private = $true; has_issues = $true; has_wiki = $false } | ConvertTo-Json
    $created = Invoke-RestMethod -Uri 'https://api.github.com/user/repos' -Method Post -Headers $headers -Body $body -ContentType 'application/json' -TimeoutSec 60
    Write-Output "created: $($created.html_url) (private=$($created.private))"
} else {
    Write-Output "repo already exists: https://github.com/$($me.login)/$repoName"
}

# 4) wire the remote and push
$remoteUrl = "https://github.com/$($me.login)/$repoName.git"
Set-Location 'F:\M5Stack\face-access'
git remote remove origin 2>$null
git remote add origin $remoteUrl
Write-Output "remote: $remoteUrl"

$push = git push -u origin main 2>&1
$push | Select-Object -Last 6 | ForEach-Object { Write-Output $_ }
if ($LASTEXITCODE -ne 0) { throw "git push failed ($LASTEXITCODE)" }
Write-Output "PUSH OK -> https://github.com/$($me.login)/$repoName"
