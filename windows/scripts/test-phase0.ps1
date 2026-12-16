$ErrorActionPreference = 'Stop'
$env:NEXUS_PROFILE = 'gate-' + ([guid]::NewGuid().ToString('N').Substring(0,12))
. "$PSScriptRoot\common.ps1"
$stages = [ordered]@{}
$operations = @('Fresh setup','PostgreSQL marker','Repeat setup','Configuration and marker preserved','Start','UI and readiness','Stop','Restart','Data after restart')
foreach ($step in $operations) { $stages[$step] = 'not run' }
$started = $false
$startTime = [DateTime]::UtcNow
$failure = $null
function Read-Marker {
    $value = (Invoke-Compose @('exec','-T','postgres','psql','-v','ON_ERROR_STOP=1','-U','nexus_admin','-d','nexus','-Atc','SELECT id FROM installation')).Trim()
    [guid]::Parse($value) | Out-Null
    return $value
}
try {
    foreach ($step in $operations) {
        switch ($step) {
            'Fresh setup' { Invoke-Checked (Join-Path $root 'setup.bat') @(); $started = $true }
            'PostgreSQL marker' { $marker = Read-Marker; $hash = (Get-FileHash $env:NEXUS_ENV_FILE).Hash }
            'Repeat setup' { Invoke-Checked (Join-Path $root 'setup.bat') @() }
            'Configuration and marker preserved' {
                if ($hash -ne (Get-FileHash $env:NEXUS_ENV_FILE).Hash -or (Read-Marker) -ne $marker) { throw 'Setup replaced the marker or configuration.' }
            }
            'Start' { Invoke-Checked (Join-Path $root 'start.bat') @() }
            'UI and readiness' {
                Wait-Url "http://127.0.0.1:$env:NEXUS_UI_PORT/"
                $health = Invoke-RestMethod "http://127.0.0.1:$env:NEXUS_API_PORT/health/ready"
                if ($health.status -ne 'ready' -or $health.providers.OpenAI -ne 'missing_key' -or $health.providers.Tavily -ne 'missing_key') { throw 'Unexpected readiness or provider state.' }
            }
            'Stop' { Invoke-Checked (Join-Path $root 'stop.bat') @(); Test-PortFree $env:NEXUS_API_PORT; Test-PortFree $env:NEXUS_UI_PORT }
            'Restart' { Invoke-Checked (Join-Path $root 'start.bat') @() }
            'Data after restart' { if ((Read-Marker) -ne $marker) { throw 'Persistence marker changed.' } }
        }
        $stages[$step] = 'passed'
        Write-Host "PASS $step"
    }
} catch {
    $stages[$step] = 'failed'
    $failure = $_.Exception.Message
    Write-Host "FAIL $step - $failure"
} finally {
    if ($started) {
        try { Invoke-Checked (Join-Path $root 'stop.bat') @() }
        catch { $failure = "Cleanup failed. $($_.Exception.Message)" }
    }
    $out = Join-Path $root 'docs\evidence'
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    $record = [ordered]@{profile=$env:NEXUS_PROFILE; started_utc=$startTime.ToString('o'); finished_utc=[datetime]::UtcNow.ToString('o'); steps=$stages; error=$failure}
    $record | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 (Join-Path $out "$env:NEXUS_PROFILE.json")
}
if ($failure) { exit 1 }
