param(
    [ValidateSet('dev','holdout','all')][string]$Split='all',
    [ValidateSet('replay')][string]$ProfileName='replay',
    [ValidateSet('V1','V2','V3','V4','V5','V6','all')][string]$Configuration='all',
    [string]$Output
)
$ErrorActionPreference='Stop'
$env:NEXUS_PROFILE='bench-'+[guid]::NewGuid().ToString('N').Substring(0,16)
$env:NEXUS_TEST_REPLAY='1'
$env:OFFLINE_MODE='true'
. "$PSScriptRoot\common.ps1"
if (!$Output) { $Output=Join-Path $root "docs\evidence\$env:NEXUS_PROFILE" }
if (Test-Path -LiteralPath $Output) { throw 'Choose a new output directory to preserve existing results.' }
if (Test-Path -LiteralPath $stateDir) { throw 'Evaluation requires a new profile.' }
if ($Configuration -eq 'V1' -and !$env:OLLAMA_MODEL) { throw 'Set OLLAMA_MODEL to an installed local model for V1.' }
Require-Docker
Test-PortFree $env:PG_PORT
Test-PortFree $env:QDRANT_PORT
try {
    Invoke-Checked (Join-Path $root 'setup.bat') @()
    Invoke-Checked $python @('-u','-m','evaluation.run','--split',$Split,'--profile',$ProfileName,'--configuration',$Configuration,'--output',$Output)
    Write-Host "Evaluation output saved to $Output"
} finally {
    if (Test-Path -LiteralPath $env:NEXUS_ENV_FILE) {
        # Only the newly generated benchmark project's synthetic stores are disposable.
        Invoke-Compose @('down','--volumes')
    }
}
