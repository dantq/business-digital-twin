$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

$cf = Join-Path $root '.venv\Scripts\cloudflared.exe'
if (-not (Test-Path -LiteralPath $cf)) {
    Write-Host 'Downloading official cloudflared binary into .venv\Scripts\cloudflared.exe ...'
    Invoke-WebRequest -Uri 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile $cf
}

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

Write-Host ''
Write-Host '=========================================================================='
Write-Host '  STARTING CLOUDFLARE QUICK TUNNEL -> http://127.0.0.1:8765 (FULL STACK)  '
Write-Host '  Copy the https://*.trycloudflare.com link printed below to share live!  '
Write-Host '  Press Ctrl+C to stop sharing immediately.                               '
Write-Host '=========================================================================='
Write-Host ''
& $cf tunnel --url http://127.0.0.1:8765 --no-autoupdate
