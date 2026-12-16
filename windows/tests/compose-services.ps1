# Exercise the recovery scripts' service query without needing a Docker daemon.
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\..\scripts\common.ps1"

function Invoke-Compose([string[]]$arguments) {
    if (($arguments -join ' ') -ne 'ps --status running --services') {
        throw "Unexpected Compose command: $arguments"
    }
    if ($script:queryFailed) { throw 'Simulated Docker connection error' }
    $script:outputLines
}

function Check-Services([string[]]$lines, [string[]]$expected) {
    $script:outputLines = $lines
    $actual = @(Get-RunningComposeServices)
    if ($actual.Count -ne $expected.Count -or ($actual -join ',') -ne ($expected -join ',')) {
        throw "Expected [$expected] but received [$actual]."
    }
}

$script:queryFailed = $false
Check-Services @() @()
Check-Services @('') @()
Check-Services @(' ', "`t", '') @()
Check-Services @('', ' postgres ', '') @('postgres')
Check-Services @('qdrant') @('qdrant')
Check-Services @('postgres', '', 'qdrant') @('postgres', 'qdrant')
$script:queryFailed = $true
try {
    Get-RunningComposeServices
    throw 'A failed query must not be treated as a stopped profile.'
} catch {
    if ($_.Exception.Message -ne 'Simulated Docker connection error') { throw }
}
Write-Host 'PASS Compose service detection for empty output, blank lines, running stores and query failure.'
