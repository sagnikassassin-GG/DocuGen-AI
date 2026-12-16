param([ValidatePattern('^[a-z][a-z0-9-]{0,39}$')][string]$ProfileName='local',
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,79}$')][string]$BackupName=('backup-'+[guid]::NewGuid().ToString('N')))
$env:NEXUS_PROFILE=$ProfileName
. "$PSScriptRoot\common.ps1"
if (!(Test-Path $env:NEXUS_ENV_FILE)) { throw 'Source profile is missing.' }
Require-Docker
foreach ($service in 'api','worker','ui') { if (Get-TrackedProcess $service) { throw 'Stop the source profile before making a backup.' } }
$running=@(Get-RunningComposeServices)
$folder=Join-Path $stateDir "backups\$BackupName"
try {
    Invoke-Compose @('up','-d','--wait','postgres')
    Invoke-Checked $python @('-m','backend.recovery','backup',$folder)
} finally {
    if ($running -notcontains 'postgres') { Invoke-Compose @('stop','postgres') }
}
