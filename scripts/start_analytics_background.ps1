$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$entry = Join-Path $root 'scripts\start_analytics.py'
$statusUri = 'http://127.0.0.1:8765/api/status'
$pidFile = Join-Path $root '.venv\analytics.pid'
$stdout = Join-Path $root '.venv\analytics-stdout.log'
$stderr = Join-Path $root '.venv\analytics-stderr.log'

if (-not (Test-Path -LiteralPath $python)) { throw 'Project Python environment is missing.' }
try {
    $existing = Invoke-RestMethod -Uri $statusUri -TimeoutSec 2
    Write-Output "Dashboard already responds at http://127.0.0.1:8765 (as_of=$($existing.as_of))."
    exit 0
} catch { }

$listener = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
if ($listener) { throw 'Port 8765 is occupied by a service that did not answer the dashboard health check.' }

$process = Start-Process -FilePath $python -ArgumentList @($entry) -WorkingDirectory $root `
    -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
$process.Id | Set-Content -LiteralPath $pidFile -Encoding ascii

for ($attempt = 0; $attempt -lt 60; $attempt++) {
    Start-Sleep -Seconds 1
    try {
        $status = Invoke-RestMethod -Uri $statusUri -TimeoutSec 2
        Write-Output "Dashboard ready at http://127.0.0.1:8765 (pid=$($process.Id), as_of=$($status.as_of), refreshing=$($status.refreshing))."
        exit 0
    } catch { }
    if ($process.HasExited) {
        $details = if (Test-Path -LiteralPath $stderr) { Get-Content -LiteralPath $stderr -Tail 30 | Out-String } else { '' }
        throw "Dashboard process exited with code $($process.ExitCode). $details"
    }
}

Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $pidFile -ErrorAction SilentlyContinue
$details = if (Test-Path -LiteralPath $stderr) { Get-Content -LiteralPath $stderr -Tail 30 | Out-String } else { '' }
throw "Dashboard did not open the health endpoint within 60 seconds. $details"
