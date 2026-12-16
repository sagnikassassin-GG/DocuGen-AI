param([switch]$Stop)
$env:NEXUS_PROFILE = 'identity-check'
. "$PSScriptRoot\common.ps1"
Require-Docker
if ($Stop) { Invoke-Compose @('stop'); return }
. "$PSScriptRoot\private-path.ps1"
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
Protect-PrivatePath $stateDir -Directory
Invoke-Checked $python @('scripts/configure.py')
Protect-PrivatePath $env:NEXUS_ENV_FILE
Invoke-Compose @('up','-d','--wait','--wait-timeout','150')
Write-Host 'Identity test stores ready.'
