$ErrorActionPreference = 'Stop'
$env:NEXUS_PROFILE = 'memory-check-' + ([guid]::NewGuid().ToString('N').Substring(0,12))
. "$PSScriptRoot\common.ps1"
$log = Join-Path $root "docs\evidence\$env:NEXUS_PROFILE.txt"
try {
    Invoke-Checked (Join-Path $root 'setup.bat') @()
    Invoke-Checked (Join-Path $root 'start.bat') @()
    Invoke-Checked $python @('-m','pytest','-q','tests/test_providers.py') | Tee-Object -FilePath $log
    Invoke-Checked $python @('-m','tests.memory_gate','prepare') | Tee-Object -FilePath $log -Append
    Stop-Tracked 'worker'
    Invoke-Checked $python @('-m','tests.memory_gate','interrupt') | Tee-Object -FilePath $log -Append
    Invoke-Checked (Join-Path $root 'stop.bat') @()
    Invoke-Checked (Join-Path $root 'start.bat') @()
    Invoke-Checked $python @('-m','tests.memory_gate','verify') | Tee-Object -FilePath $log -Append
    Invoke-Checked node.exe @('frontend/tests/memory.mjs') | Tee-Object -FilePath $log -Append
    'PASS Phase 4 memory and recovery' | Tee-Object -FilePath $log -Append
} finally {
    if (Test-Path $env:NEXUS_ENV_FILE) { Invoke-Checked (Join-Path $root 'stop.bat') @() }
}
