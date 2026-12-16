. "$PSScriptRoot\common.ps1"
$uv = Join-Path $root '.tools\uv-package\bin\uv.exe'
if (!(Test-Path $uv)) {
    Invoke-Checked python.exe @('-m','pip','install','--disable-pip-version-check','--target',(Join-Path $root '.tools\uv-package'),'uv==0.9.18')
}
Invoke-Checked $uv @('sync','--locked')
Invoke-Checked npm.cmd @('ci','--prefix','frontend','--no-audit','--no-fund')
Invoke-Checked npm.cmd @('run','--prefix','frontend','build')
