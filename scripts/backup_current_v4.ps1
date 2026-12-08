param(
    [switch] $SkipRestoreCheck
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$database = 'twin'
$pgBin = 'C:\Program Files\PostgreSQL\18\bin'
$pgDump = Join-Path $pgBin 'pg_dump.exe'
$pgRestore = Join-Path $pgBin 'pg_restore.exe'
$psql = Join-Path $pgBin 'psql.exe'
$createdb = Join-Path $pgBin 'createdb.exe'
$dropdb = Join-Path $pgBin 'dropdb.exe'

foreach ($tool in @($pgDump, $pgRestore, $psql, $createdb, $dropdb)) {
    if (-not (Test-Path -LiteralPath $tool)) { throw "PostgreSQL tool not found: $tool" }
}

# Load local credentials into this process only; never print them or place them
# on a command line. The .env file is ignored by git.
foreach ($line in Get-Content -LiteralPath (Join-Path $root '.env')) {
    if ($line -match '^\s*([^#=]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), 'Process')
    }
}
if (-not $env:PGUSER -or -not $env:PGPASSWORD) { throw 'PGUSER/PGPASSWORD are required in the local .env file.' }

$stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')
$backupDir = Join-Path $root 'artifacts\backups'
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
$backup = Join-Path $backupDir "$database-$stamp.dump"
$restoreDb = "twin_restore_$stamp"
$restoreCreated = $false

$sizeSql = "SELECT pg_database_size('$database')"
$sizeText = & $psql --host $env:PGHOST --port $env:PGPORT --username $env:PGUSER --dbname postgres --no-password --quiet --tuples-only --no-align --command $sizeSql
if ($LASTEXITCODE -ne 0) { throw 'Could not read source database size.' }
$sourceBytes = [int64]($sizeText | Select-Object -Last 1).Trim()
$drive = Get-PSDrive -Name ([IO.Path]::GetPathRoot($backup).TrimEnd('\').Substring(0,1))
$minimumFree = [int64]($sourceBytes * 1.3 + 5GB)
if ($drive.Free -lt $minimumFree) {
    throw "Insufficient free space for a dump and isolated restore check. Need at least $([math]::Round($minimumFree/1GB,1)) GB free."
}

$fingerprintSql = @"
SELECT processed_until::text || '|' ||
       (SELECT count(*) FROM sales.orders) || '|' ||
       (SELECT count(*) FROM sales.invoices) || '|' ||
       (SELECT count(*) FROM inventory.balances) || '|' ||
       (SELECT count(*) FROM accounting.journal_entries) || '|' ||
       (SELECT count(*) FROM finance.receipts)
FROM simulation.dataset;
"@
$sourceFingerprint = (& $psql --host $env:PGHOST --port $env:PGPORT --username $env:PGUSER --dbname $database --no-password --quiet --tuples-only --no-align --command $fingerprintSql | Select-Object -Last 1).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Could not fingerprint the source database.' }

Write-Output "Creating custom-format backup of $database ($([math]::Round($sourceBytes/1GB,1)) GB source)."
& $pgDump --host $env:PGHOST --port $env:PGPORT --username $env:PGUSER --no-password --format custom --compress 6 --no-owner --no-privileges --file $backup $database
if ($LASTEXITCODE -ne 0) { throw 'pg_dump failed; no successful backup is recorded.' }
$backupHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $backup).Hash.ToLowerInvariant()
$backupBytes = (Get-Item -LiteralPath $backup).Length
$restoreVerified = $false
$restoredFingerprint = $null

try {
    if (-not $SkipRestoreCheck) {
        $createArgs = @('--host', $env:PGHOST, '--port', $env:PGPORT, '--username', $env:PGUSER, '--no-password', '--owner', $env:PGUSER, '--template', 'template0', $restoreDb)
        & $createdb @createArgs
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the isolated restore-check database.' }
        $restoreCreated = $true

        & $pgRestore --host $env:PGHOST --port $env:PGPORT --username $env:PGUSER --no-password --exit-on-error --no-owner --no-privileges --dbname $restoreDb $backup
        if ($LASTEXITCODE -ne 0) { throw 'pg_restore failed on the isolated database.' }

        $restoredFingerprint = (& $psql --host $env:PGHOST --port $env:PGPORT --username $env:PGUSER --dbname $restoreDb --no-password --quiet --tuples-only --no-align --command $fingerprintSql | Select-Object -Last 1).Trim()
        if ($LASTEXITCODE -ne 0) { throw 'Could not fingerprint the restored database.' }
        if ($sourceFingerprint -ne $restoredFingerprint) { throw 'Restored checkpoint/table counts do not match the source.' }
        $restoreVerified = $true
    }
}
finally {
    if ($restoreCreated) {
        & $dropdb --host $env:PGHOST --port $env:PGPORT --username $env:PGUSER --no-password --if-exists $restoreDb
        if ($LASTEXITCODE -ne 0) { throw "Could not clean up the temporary database $restoreDb." }
    }
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

$manifest = [ordered]@{
    created_at_utc = [DateTime]::UtcNow.ToString('o')
    source_database = $database
    source_database_bytes = $sourceBytes
    backup_file = [IO.Path]::GetFileName($backup)
    backup_bytes = $backupBytes
    sha256 = $backupHash
    restore_check_performed = -not $SkipRestoreCheck
    restore_check_passed = $restoreVerified
    source_fingerprint = $sourceFingerprint
    restored_fingerprint = $restoredFingerprint
    temporary_restore_database_removed = $restoreCreated
}
$manifestPath = [IO.Path]::ChangeExtension($backup, '.json')
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $manifestPath -Encoding utf8
Write-Output "Backup: $backup"
Write-Output "SHA-256: $backupHash"
Write-Output "Restore verification: $restoreVerified"
Write-Output "Manifest: $manifestPath"
