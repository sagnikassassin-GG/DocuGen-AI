# Exercise the real HTTP stack independently of the Compose gate.
$ErrorActionPreference = 'Stop'
$env:NEXUS_PROFILE = 'host-check'
. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\private-path.ps1"
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
Protect-PrivatePath $stateDir -Directory
Invoke-Checked $python @('scripts/configure.py')
Test-PortFree $env:NEXUS_API_PORT
Test-PortFree $env:NEXUS_UI_PORT
$interpreter = (& $python -c "import sys; print(sys._base_executable)").Trim()
$env:PYTHONPATH = Join-Path $root '.venv\Lib\site-packages'
try {
    Start-Tracked 'api' $interpreter "-m uvicorn backend.api:app --host 127.0.0.1 --port $env:NEXUS_API_PORT" $root
    Start-Tracked 'ui' (Get-Command node.exe).Source "node_modules/vite/bin/vite.js --port $env:NEXUS_UI_PORT" (Join-Path $root 'frontend')
    Wait-Url "http://127.0.0.1:$env:NEXUS_API_PORT/health/live"
    Wait-Url "http://127.0.0.1:$env:NEXUS_UI_PORT/"
    Invoke-Checked node.exe @('frontend/tests/overview.mjs')
} finally {
    Stop-Tracked 'ui'
    Stop-Tracked 'api'
}
Test-PortFree $env:NEXUS_API_PORT
Test-PortFree $env:NEXUS_UI_PORT
