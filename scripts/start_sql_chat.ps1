$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
function Test-Endpoint([string]$url) {
    try { $null = Invoke-RestMethod $url -TimeoutSec 3; return $true }
    catch { return $false }
}
if (-not (Test-Endpoint 'http://127.0.0.1:11434/api/tags')) {
    $ollama = Join-Path $env:LOCALAPPDATA 'Programs/Ollama/ollama.exe'
    if (-not (Test-Path -LiteralPath $ollama)) { throw 'Ollama executable not found. Install Ollama first.' }
    Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $root '.venv/ollama-chat.out.log') `
        -RedirectStandardError (Join-Path $root '.venv/ollama-chat.err.log')
    for ($attempt=0; $attempt -lt 15; $attempt++) {
        if (Test-Endpoint 'http://127.0.0.1:11434/api/tags') { break }
        Start-Sleep -Seconds 1
    }
    if (-not (Test-Endpoint 'http://127.0.0.1:11434/api/tags')) { throw 'Ollama failed to start; inspect .venv/ollama-chat.err.log' }
}
$installedModels = @()
try {
    $installedModels = (Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3).models |
        ForEach-Object { $_.name }
} catch {
    $installedModels = @()
}
if ($installedModels.Count -gt 0 -and (
    [string]::IsNullOrWhiteSpace($env:RETAIL_AI_MODEL) -or
    ($installedModels -notcontains $env:RETAIL_AI_MODEL)
)) {
    if ($installedModels -contains 'qwen2.5-coder:7b') {
        $env:RETAIL_AI_MODEL = 'qwen2.5-coder:7b'
    } elseif ($installedModels -contains 'qwen2.5:1.5b') {
        $env:RETAIL_AI_MODEL = 'qwen2.5:1.5b'
    } elseif ($installedModels -contains 'eos-copilot:latest') {
        $env:RETAIL_AI_MODEL = 'eos-copilot:latest'
    } else {
        $env:RETAIL_AI_MODEL = [string]$installedModels[0]
    }
}
if (-not (Test-Endpoint 'http://127.0.0.1:8765/api/status')) {
    $pyExe = $null
    $candidates = @(
        'C:\Users\ADMIN\AppData\Local\Python\pythoncore-3.14-64\python.exe',
        (Join-Path $root '.venv/Scripts/python.exe')
    )
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try {
            $py314Path = (& py -3.14 -c "import sys, lightgbm, psycopg; print(sys.executable)" 2>$null | Select-Object -First 1).Trim()
            if ($py314Path -and (Test-Path -LiteralPath $py314Path)) {
                $candidates = @($py314Path) + $candidates
            }
        } catch {}
    }
    foreach ($cand in $candidates) {
        if ($cand -and (Test-Path -LiteralPath $cand)) {
            try {
                & $cand -c "import lightgbm, psycopg, sqlglot" 2>$null | Out-Null
                if ($LASTEXITCODE -eq 0) {
                    $pyw = Join-Path (Split-Path $cand -Parent) 'pythonw.exe'
                    $pyExe = if (Test-Path -LiteralPath $pyw) { $pyw } else { $cand }
                    break
                }
            } catch {}
        }
    }
    if (-not $pyExe) { $pyExe = Join-Path $root '.venv/Scripts/pythonw.exe' }
    Start-Process -FilePath $pyExe `
        -ArgumentList ('"'+(Join-Path $root 'scripts/start_analytics.py')+'"') `
        -WorkingDirectory $root -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $root '.venv/analytics-chat.out.log') `
        -RedirectStandardError (Join-Path $root '.venv/analytics-chat.err.log')
    for ($attempt=0; $attempt -lt 30; $attempt++) {
        if (Test-Endpoint 'http://127.0.0.1:8765/api/status') { break }
        Start-Sleep -Seconds 1
    }
    if (-not (Test-Endpoint 'http://127.0.0.1:8765/api/status')) { throw 'Dashboard failed to start; inspect .venv/analytics-chat.err.log' }
}
Write-Output 'Unified Web ready: http://127.0.0.1:8765/'
