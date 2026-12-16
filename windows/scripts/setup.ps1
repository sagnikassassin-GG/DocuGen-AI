. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\private-path.ps1"
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
Protect-PrivatePath $stateDir -Directory
& "$PSScriptRoot\dependencies.ps1"
# Create the secret file with its final ACL before writing any credentials.
if (!(Test-Path $env:NEXUS_ENV_FILE)) {
    $env:NEXUS_CONFIG_STAGE = Join-Path $stateDir ([guid]::NewGuid().ToString('N') + '.tmp')
}
try {
    Invoke-Checked $python @('scripts/configure.py')
} finally {
    Remove-Item Env:NEXUS_CONFIG_STAGE -ErrorAction SilentlyContinue
}
Protect-PrivatePath $env:NEXUS_ENV_FILE
Invoke-Checked $python @('-m','backend.models_cache')
Require-Docker
Invoke-Compose @('up','-d','--wait','--wait-timeout','150')
Invoke-Checked $python @('-m','backend.bootstrap')
Write-Host 'Setup complete. Run .\start.bat.'
