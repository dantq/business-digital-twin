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
if ([string]::IsNullOrWhiteSpace($env:RETAIL_AI_MODEL)) {
    $installedModels = (Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3).models |
        ForEach-Object { $_.name }
    if ($installedModels -contains 'qwen2.5:1.5b') {
        $env:RETAIL_AI_MODEL = 'qwen2.5:1.5b'
    } elseif ($installedModels -contains 'eos-copilot:latest') {
        $env:RETAIL_AI_MODEL = 'eos-copilot:latest'
    }
}
if (-not (Test-Endpoint 'http://127.0.0.1:8765/api/status')) {
    Start-Process -FilePath (Join-Path $root '.venv/Scripts/pythonw.exe') `
        -ArgumentList ('"'+(Join-Path $root 'scripts/start_analytics.py')+'"') `
        -WorkingDirectory $root -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $root '.venv/analytics-chat.out.log') `
        -RedirectStandardError (Join-Path $root '.venv/analytics-chat.err.log')
    for ($attempt=0; $attempt -lt 15; $attempt++) {
        if (Test-Endpoint 'http://127.0.0.1:8765/api/status') { break }
        Start-Sleep -Seconds 1
    }
    if (-not (Test-Endpoint 'http://127.0.0.1:8765/api/status')) { throw 'Dashboard failed to start; inspect .venv/analytics-chat.err.log' }
}
Write-Output 'Chatbot ready: http://127.0.0.1:8765/chat'
