param([switch]$Online)
$ErrorActionPreference = 'Stop'
$env:NEXUS_PROFILE = 'research-check-' + ([guid]::NewGuid().ToString('N').Substring(0,12))
$env:NEXUS_TEST_REPLAY = '1'
$env:NEXUS_RESEARCH_INTEGRATION = '1'
. "$PSScriptRoot\common.ps1"
$log = Join-Path $root "docs\evidence\$env:NEXUS_PROFILE.txt"
try {
    Invoke-Checked (Join-Path $root 'setup.bat') @()
    Invoke-Checked (Join-Path $root 'start.bat') @()
    Invoke-Checked $python @('-m','pytest','-q','-s','tests/test_research.py') | Tee-Object -FilePath $log
    Invoke-Checked node.exe @('frontend/tests/research.mjs') | Tee-Object -FilePath $log -Append
    if ($Online) {
        Invoke-Checked $python @('-m','backend.online_smoke','--online','--output',"docs/evidence/$env:NEXUS_PROFILE-weather.json")
    }
    'PASS Phase 3 research and run activity' | Tee-Object -FilePath $log -Append
} finally {
    if (Test-Path $env:NEXUS_ENV_FILE) { Invoke-Checked (Join-Path $root 'stop.bat') @() }
}
