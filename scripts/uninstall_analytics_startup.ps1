$ErrorActionPreference = 'Stop'
$taskName = 'BusinessDigitalTwin-Analytics'
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Output "Removed scheduled task $taskName. The running dashboard is unchanged."
} else {
    Write-Output "Scheduled task $taskName is not installed."
}
