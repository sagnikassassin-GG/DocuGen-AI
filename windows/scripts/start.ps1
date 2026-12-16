. "$PSScriptRoot\common.ps1"
if (!(Test-Path $env:NEXUS_ENV_FILE) -or !(Test-Path $python)) { throw 'Run setup.bat first.' }
Require-Docker
if (!(Get-TrackedProcess 'api')) { Test-PortFree $env:NEXUS_API_PORT }
if (!(Get-TrackedProcess 'ui')) { Test-PortFree $env:NEXUS_UI_PORT }
Invoke-Compose @('up','-d','--wait','--wait-timeout','150')
# Run the underlying interpreter directly so the tracked PID owns the listener on Windows.
$interpreter = (& $python -c "import sys; print(sys._base_executable)").Trim()
$env:PYTHONPATH = (Join-Path $root '.venv\Lib\site-packages')
$started = @()
try {
    foreach ($name in 'api','worker','ui') {
        if (Get-TrackedProcess $name) { continue }
        switch ($name) {
            'api' { Start-Tracked $name $interpreter "-m uvicorn backend.api:app --host 127.0.0.1 --port $env:NEXUS_API_PORT" $root }
            'worker' { Start-Tracked $name $interpreter '-m backend.worker' $root }
            'ui' { Start-Tracked $name (Get-Command node.exe).Source "node_modules/vite/bin/vite.js --port $env:NEXUS_UI_PORT" (Join-Path $root 'frontend') }
        }
        $started += $name
    }
    Wait-Url "http://127.0.0.1:$env:NEXUS_API_PORT/health/ready"
    Wait-Url "http://127.0.0.1:$env:NEXUS_UI_PORT/"
} catch {
    foreach ($name in $started) { Stop-Tracked $name }
    throw
}
Write-Host "DocuGen AI is ready at http://localhost:$env:NEXUS_UI_PORT"
