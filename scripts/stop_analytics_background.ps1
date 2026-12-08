$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$pidFile = Join-Path $root '.venv\analytics.pid'
if (-not (Test-Path -LiteralPath $pidFile)) {
    Write-Output 'No dashboard background PID file exists.'
    exit 0
}
$servicePid = 0
if (-not [int]::TryParse((Get-Content -LiteralPath $pidFile -Raw).Trim(), [ref]$servicePid)) {
    throw 'Dashboard PID file is invalid; inspect it before stopping any process.'
}
$process = Get-Process -Id $servicePid -ErrorAction SilentlyContinue
if ($process) {
    $expected = [IO.Path]::GetFullPath((Join-Path $root '.venv\Scripts\python.exe'))
    $actual = [IO.Path]::GetFullPath($process.Path)
    if (-not [string]::Equals($actual, $expected, [StringComparison]::OrdinalIgnoreCase)) {
        throw "PID $servicePid is not the project's Python executable; refusing to stop it."
    }
    Stop-Process -Id $servicePid
    Write-Output "Stopped dashboard process $servicePid."
} else {
    Write-Output 'Dashboard process was already stopped.'
}
Remove-Item -LiteralPath $pidFile
