param([ValidatePattern('^[a-z][a-z0-9-]{0,39}$')][string]$SourceProfile='local',
    [Parameter(Mandatory)][string]$BackupPath,
    [Parameter(Mandatory)][ValidatePattern('^[a-z][a-z0-9-]{0,39}$')][string]$DestinationProfile,
    [string]$LedgerPath)
$ErrorActionPreference='Stop'
$archive=(Resolve-Path -LiteralPath $BackupPath).Path
$env:NEXUS_PROFILE=$SourceProfile
. "$PSScriptRoot\common.ps1"
if ($DestinationProfile -eq $SourceProfile -or $DestinationProfile -eq 'local' -or (Test-Path (Join-Path $root ".profiles\$DestinationProfile"))) {
    throw 'Choose a new, unused destination profile name.'
}
Require-Docker
if (!$LedgerPath) {
    if (!(Test-Path $env:NEXUS_ENV_FILE)) { throw 'Supply a current exported deletion ledger when the source is unavailable.' }
    foreach ($name in 'api','worker','ui') { if (Get-TrackedProcess $name) { throw 'Stop the source profile before exporting its deletion ledger.' } }
    $running=@(Get-RunningComposeServices)
    if ($running.Count -gt 0) {
        throw "Docker still reports $($running -join ', ') running for '$SourceProfile'. Stop that profile before restoring."
    }
    $LedgerPath=Join-Path $stateDir ('ledger-'+[guid]::NewGuid().ToString('N')+'.json')
    try {
        Invoke-Compose @('up','-d','--wait','postgres')
        Invoke-Checked $python @('-m','backend.recovery','ledger',$LedgerPath)
    } finally { Invoke-Compose @('stop','postgres') }
}
$ledger=(Resolve-Path -LiteralPath $LedgerPath).Path
$env:NEXUS_PROFILE=$DestinationProfile
. "$PSScriptRoot\common.ps1"
try {
    Invoke-Checked (Join-Path $root 'setup.bat') @()
    Invoke-Checked $python @('-m','backend.recovery','restore',$archive,'--ledger',$ledger)
} finally {
    if (Test-Path $env:NEXUS_ENV_FILE) { Invoke-Compose @('stop') }
}
Write-Host "Restored $DestinationProfile. Set NEXUS_PROFILE to this name and run start.bat to rebuild its indexes."
