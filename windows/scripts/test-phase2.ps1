$ErrorActionPreference = 'Stop'
$env:NEXUS_PROFILE = 'doc-check-' + ([guid]::NewGuid().ToString('N').Substring(0,12))
. "$PSScriptRoot\common.ps1"
$log = Join-Path $root "docs\evidence\$env:NEXUS_PROFILE.txt"
try {
    Invoke-Checked (Join-Path $root 'setup.bat') @()
    Invoke-Checked (Join-Path $root 'start.bat') @()
    $env:NEXUS_DOCUMENT_INTEGRATION = '1'
    Invoke-Checked $python @('-m','pytest','-q','-s','tests/test_document_answers.py') | Tee-Object -FilePath $log
    Invoke-Checked node.exe @('frontend/tests/document-answer.mjs') | Tee-Object -FilePath $log -Append
    'PASS Phase 2 document answers' | Tee-Object -FilePath $log -Append
} finally {
    if (Test-Path $env:NEXUS_ENV_FILE) { Invoke-Checked (Join-Path $root 'stop.bat') @() }
}
