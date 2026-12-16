# Requires a configured test profile with migrations already applied.
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\common.ps1"
if ($env:NEXUS_PROFILE -notmatch '^(identity-check|pg-check-[a-z0-9]+)$') { throw 'Use an isolated identity test profile.' }
Test-PortFree $env:NEXUS_API_PORT
Test-PortFree $env:NEXUS_UI_PORT
$interpreter = (& $python -c "import sys; print(sys._base_executable)").Trim()
$env:PYTHONPATH = (Join-Path $root '.venv\Lib\site-packages')
try {
    Start-Tracked api $interpreter "-m uvicorn backend.api:app --host 127.0.0.1 --port $env:NEXUS_API_PORT" $root
    Start-Tracked ui (Get-Command node.exe).Source "node_modules/vite/bin/vite.js --port $env:NEXUS_UI_PORT" (Join-Path $root 'frontend')
    Wait-Url "http://127.0.0.1:$env:NEXUS_API_PORT/health/live"
    Wait-Url "http://127.0.0.1:$env:NEXUS_UI_PORT/"
    Invoke-Checked node.exe @('frontend/tests/identity.mjs')
} finally {
    Stop-Tracked ui
    Stop-Tracked api
}
