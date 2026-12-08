param(
    [ValidateSet('run','init','check','summary','benchmark')][string]$Command = 'run',
    [switch]$Once,
    [string]$Until
)
# The current retail model is V4. Legacy launchers remain available explicitly.
& (Join-Path $PSScriptRoot 'start-v4.ps1') @PSBoundParameters
exit $LASTEXITCODE
