param([switch]$Release)
$ErrorActionPreference='Stop'
$tag=[guid]::NewGuid().ToString('N').Substring(0,12)
$source="ops-check-$tag"
$destination="restore-check-$tag"
$env:NEXUS_PROFILE=$source
$env:NEXUS_TEST_REPLAY='1'
. "$PSScriptRoot\common.ps1"
$log=Join-Path $root "docs\evidence\$source.txt"
$state=Join-Path $stateDir 'test-account.json'
$archive=Join-Path $stateDir 'backups\acceptance'
try {
    Invoke-Checked (Join-Path $root 'setup.bat') @()
    Invoke-Checked (Join-Path $root 'start.bat') @()
    Stop-Tracked 'worker'
    Invoke-Checked $python @('-m','tests.operations_gate','interrupt',$state) | Tee-Object -FilePath $log
    Invoke-Checked (Join-Path $root 'start.bat') @()
    Invoke-Checked $python @('-m','tests.operations_gate','seed',$state) | Tee-Object -FilePath $log -Append
    Invoke-Checked (Join-Path $root 'stop.bat') @()
    & "$PSScriptRoot\backup.ps1" -ProfileName $source -BackupName acceptance
    Invoke-Checked (Join-Path $root 'start.bat') @()
    Invoke-Checked $python @('-m','tests.operations_gate','delete',$state) | Tee-Object -FilePath $log -Append
    Invoke-Checked (Join-Path $root 'stop.bat') @()
    & "$PSScriptRoot\restore.ps1" -SourceProfile $source -BackupPath $archive -DestinationProfile $destination
    $env:NEXUS_PROFILE=$destination
    . "$PSScriptRoot\common.ps1"
    Invoke-Checked (Join-Path $root 'start.bat') @()
    Invoke-Checked $python @('-m','tests.operations_gate','verify',$state) | Tee-Object -FilePath $log -Append
    $env:NEXUS_OPERATIONS_INTEGRATION='1'
    $suites=@('operations','identity')
    $target='tests/test_operations.py'
    if ($Release) {
        $env:NEXUS_IDENTITY_INTEGRATION='1'
        $env:NEXUS_DOCUMENT_INTEGRATION='1'
        $env:NEXUS_RESEARCH_INTEGRATION='1'
        $suites+=@('document-answer','research','memory')
        $target='tests'
    }
    foreach ($suite in $suites) {
        Invoke-Checked node.exe @("frontend/tests/$suite.mjs") | Tee-Object -FilePath $log -Append
    }
    Invoke-Checked $python @('-m','pytest','-q',$target) | Tee-Object -FilePath $log -Append
    if ($Release) { 'PASS Phase 6 Windows regression suite' | Tee-Object -FilePath $log -Append }
    'PASS Phase 5 workspace, interrupted ingestion and restore' | Tee-Object -FilePath $log -Append
} finally {
    . "$PSScriptRoot\common.ps1"
    if (Test-Path $env:NEXUS_ENV_FILE) { Invoke-Checked (Join-Path $root 'stop.bat') @() }
    if (Test-Path -LiteralPath $state) { Remove-Item -LiteralPath $state }
}
