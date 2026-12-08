param(
    [ValidateSet('auto', 'localhostrun', 'cloudflare', 'serveo')]
    [string]$Provider = 'auto'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

$env:RETAIL_ALLOW_TUNNEL_SAME_ORIGIN = '1'
$healthOk = $false
try {
    $null = Invoke-RestMethod 'http://127.0.0.1:8765/api/health' -TimeoutSec 2
    $healthOk = $true
} catch {}

if (-not $healthOk) {
    Write-Host 'Starting Retail Observatory server (with Ollama + tunnel same-origin enabled) ...'
    Start-Process -FilePath (Join-Path $root '.venv\Scripts\python.exe') `
        -ArgumentList (Join-Path $root 'scripts\start_analytics.py') `
        -WorkingDirectory $root -WindowStyle Minimized
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        try {
            $null = Invoke-RestMethod 'http://127.0.0.1:8765/api/health' -TimeoutSec 2
            $healthOk = $true
            break
        } catch {}
    }
    if (-not $healthOk) { throw 'Local analytics server did not become ready on http://127.0.0.1:8765.' }
}

$sshExe = (Get-Command ssh -ErrorAction SilentlyContinue).Source
$cfExe = Join-Path $root '.venv\Scripts\cloudflared.exe'

function Start-LocalhostRun {
    if (-not $sshExe) { throw 'Windows OpenSSH (ssh.exe) not found.' }
    Write-Host ''
    Write-Host '=========================================================================='
    Write-Host '  PUBLIC FULL-STACK TUNNEL (localhost.run) -> http://127.0.0.1:8765       '
    Write-Host '  Copy the https://*.lhr.life link printed below to share live!           '
    Write-Host '  Press Ctrl+C to stop sharing immediately.                               '
    Write-Host '=========================================================================='
    Write-Host ''
    & $sshExe -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30 -R 80:127.0.0.1:8765 nokey@localhost.run
}

function Start-Serveo {
    if (-not $sshExe) { throw 'Windows OpenSSH (ssh.exe) not found.' }
    Write-Host ''
    Write-Host '=========================================================================='
    Write-Host '  PUBLIC FULL-STACK TUNNEL (serveo.net) -> http://127.0.0.1:8765          '
    Write-Host '  Copy the https://*.serveo.net link printed below to share live!         '
    Write-Host '  Press Ctrl+C to stop sharing immediately.                               '
    Write-Host '=========================================================================='
    Write-Host ''
    & $sshExe -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30 -R 80:127.0.0.1:8765 serveo.net
}

function Start-Cloudflare {
    if (-not (Test-Path -LiteralPath $cfExe)) {
        Write-Host 'Downloading official cloudflared binary into .venv\Scripts\cloudflared.exe ...'
        Invoke-WebRequest -Uri 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile $cfExe
    }
    Write-Host ''
    Write-Host '=========================================================================='
    Write-Host '  TRYING CLOUDFLARE QUICK TUNNEL -> http://127.0.0.1:8765 (FULL STACK)    '
    Write-Host '  Copy the https://*.trycloudflare.com link printed below to share live!  '
    Write-Host '  Press Ctrl+C to stop sharing immediately.                               '
    Write-Host '=========================================================================='
    Write-Host ''
    & $cfExe tunnel --url http://127.0.0.1:8765 --protocol http2 --no-autoupdate
}

if ($Provider -eq 'localhostrun') {
    Start-LocalhostRun
    exit $LASTEXITCODE
}
if ($Provider -eq 'serveo') {
    Start-Serveo
    exit $LASTEXITCODE
}
if ($Provider -eq 'cloudflare') {
    Start-Cloudflare
    exit $LASTEXITCODE
}

# Auto mode: try Cloudflare first; if Cloudflare hits 429 rate-limit, fall back automatically to localhost.run (SSH, zero-429)!
$ErrorActionPreference = 'Continue'
$startedAt = Get-Date
if (Test-Path -LiteralPath $cfExe) {
    Start-Cloudflare
    $elapsed = ((Get-Date) - $startedAt).TotalSeconds
    if ($LASTEXITCODE -eq 0 -or $elapsed -gt 20) { exit $LASTEXITCODE }
    Write-Host ''
    Write-Host '[Notice] Cloudflare Quick Tunnel bi gioi han 429 tren IP mang nay -> Tu dong chuyen sang localhost.run (HTTPS mien phi, khong 429)...' -ForegroundColor Yellow
}
Start-LocalhostRun
exit $LASTEXITCODE
