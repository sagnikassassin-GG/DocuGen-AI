. "$PSScriptRoot\common.ps1"
foreach ($name in 'ui','api','worker') { Stop-Tracked $name }
if (Test-Path $env:NEXUS_ENV_FILE) {
    Require-Docker
    Invoke-Compose @('stop')
}
Write-Host 'DocuGen AI stopped. Project volumes and private files retained.'
