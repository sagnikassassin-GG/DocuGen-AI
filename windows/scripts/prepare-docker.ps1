# Run interactively from an Administrator PowerShell on the Nexus PC.
$ErrorActionPreference = 'Stop'
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Open PowerShell as administrator, then run this script again.'
}
$project = Split-Path -Parent $PSScriptRoot
$disk = [IO.Path]::GetPathRoot($project)
$dockerDisk = Join-Path $disk 'NexusDockerData'
$dockerApp = Join-Path $disk 'NexusDockerDesktop'
$installed = Get-Command docker.exe -ErrorAction SilentlyContinue
if ($installed -or (Test-Path (Join-Path $dockerApp 'Docker Desktop.exe'))) {
    Write-Host "Docker is already installed. In Docker Desktop Settings > Resources > Advanced, check Disk image location and select $dockerDisk."
    return
}
# Windows PowerShell 5.1 can turn redirected native stderr into a terminating error.
# Keep the diagnostic redirection in cmd and branch on the WSL process exit code.
cmd.exe /d /c 'wsl.exe --version >nul 2>&1'
if ($LASTEXITCODE -ne 0) {
    wsl.exe --install --no-distribution
    if ($LASTEXITCODE -notin @(0,3010)) { throw 'WSL installation failed. Review the Windows message above.' }
    Write-Host 'Finish any restart requested by Windows, then run this script again to install Docker Desktop.'
    return
}
$cache = Join-Path $project '.tools\downloads'
New-Item -Force -ItemType Directory -Path $cache | Out-Null
$installer = Join-Path $cache 'Docker Desktop Installer.exe'
if (!(Test-Path $installer)) {
    $part = "$installer.partial"
    curl.exe --fail --location --retry 2 --output $part 'https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe'
    if ($LASTEXITCODE) { throw 'Docker Desktop download failed. Run the script again.' }
    Move-Item -LiteralPath $part -Destination $installer
}
$signature = Get-AuthenticodeSignature -FilePath $installer
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'CN="?Docker Inc\.?[" ,]') {
    throw 'The downloaded installer did not pass the Docker publisher signature check.'
}
$arguments = 'install --backend=wsl-2 --installation-dir="{0}" --wsl-default-data-root="{1}"' -f $dockerApp,$dockerDisk
$process = Start-Process -FilePath $installer -ArgumentList $arguments -PassThru -Wait
if ($process.ExitCode -notin @(0,3010)) { throw "Docker installer exited $($process.ExitCode)." }
Write-Host "Start Docker Desktop from $dockerApp, review its terms, and wait for the Linux engine. Its new data disk is configured for $dockerDisk."
