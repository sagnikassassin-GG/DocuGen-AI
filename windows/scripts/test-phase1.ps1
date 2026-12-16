$ErrorActionPreference = 'Stop'
$env:NEXUS_PROFILE = 'identity-check'
. "$PSScriptRoot\common.ps1"
& "$PSScriptRoot\identity-stores.ps1"
try {
    & "$PSScriptRoot\dependencies.ps1"
    Invoke-Checked $python @('-m','backend.bootstrap')
    $env:NEXUS_IDENTITY_INTEGRATION = '1'
    & $python -m pytest -q tests/test_foundation.py tests/test_identity.py | Tee-Object (Join-Path $root 'docs\evidence\phase1-compose.txt')
    if ($LASTEXITCODE) { throw 'Phase 1 integration tests failed.' }
    & "$PSScriptRoot\test-identity-browser.ps1"
    Write-Host 'PASS Phase 1 identity and isolation'
} finally {
    & "$PSScriptRoot\identity-stores.ps1" -Stop
}
