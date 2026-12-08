param(
    [ValidateSet('run','init','check','summary','benchmark')][string]$Command = 'run',
    [switch]$Once,
    [string]$Until
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
Get-Content (Join-Path $PSScriptRoot '.env') | ForEach-Object {
    if ($_ -match '^([^#=]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2], 'Process')
    }
}
# V4 always uses a dedicated database. Never migrate the original twin database.
Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
$env:PGDATABASE = 'twin'
$env:PATH = 'C:\Program Files\PostgreSQL\18\bin;' + $env:PATH
$env:PYTHONPATH = Join-Path $PSScriptRoot 'src'
if ($Command -eq 'run' -and -not $Once -and -not $Until) {
    & (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') (Join-Path $PSScriptRoot 'scripts\run_current_v4.py')
    exit $LASTEXITCODE
}
$arguments = @('-m','twin',$Command,'--config',(Join-Path $PSScriptRoot 'config.v4.json'))
if ($Until) { $arguments += @('--until',$Until) }
elseif ($Command -eq 'run' -and -not $Once) { $arguments += '--continuous' }
& (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') @arguments
exit $LASTEXITCODE
