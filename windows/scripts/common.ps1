$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
if (!$env:NEXUS_PROFILE) { $env:NEXUS_PROFILE = 'local' }
if ($env:NEXUS_PROFILE -notmatch '^[a-z][a-z0-9-]{0,39}$') { throw 'Invalid profile name.' }
$offset = if ($env:NEXUS_PROFILE -eq 'local') { 0 } elseif ($env:NEXUS_PROFILE -eq 'host-check') { 11000 } else { 10000 }
$env:NEXUS_API_PORT = [string](8000 + $offset)
$env:NEXUS_UI_PORT = [string](5173 + $offset)
$env:PG_PORT = [string](5432 + $offset)
$env:QDRANT_PORT = [string](6333 + $offset)
$stateDir = Join-Path $root ".profiles\$env:NEXUS_PROFILE"
$env:NEXUS_ENV_FILE = if ($env:NEXUS_PROFILE -eq 'local') { Join-Path $root '.env' } else { Join-Path $stateDir '.env' }
$sha = [Security.Cryptography.SHA256]::Create()
$prefix = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($root.ToLowerInvariant()))) -replace '-','').Substring(0,10).ToLowerInvariant()
$project = "nexus-$prefix-$env:NEXUS_PROFILE"
$python = Join-Path $root '.venv\Scripts\python.exe'
$env:UV_CACHE_DIR = Join-Path $root '.tools\uv-cache'
$env:UV_LINK_MODE = 'copy'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $root '.tools\python'
$env:UV_PYTHON_BIN_DIR = Join-Path $root '.tools\bin'
$env:npm_config_cache = Join-Path $root '.tools\npm-cache'
$env:HF_HOME = Join-Path $root '.tools\hf'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$localNode = Join-Path $root '.tools\node-runtime\node_modules\node-win-x64\bin'
if (Test-Path (Join-Path $localNode 'node.exe')) { $env:PATH = "$localNode;$env:PATH" }
$dockerBin = Join-Path ([IO.Path]::GetPathRoot($root)) 'NexusDockerDesktop\resources\bin'
if (Test-Path $dockerBin) { $env:PATH = "$dockerBin;$env:PATH" }

function Invoke-Checked($exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$([IO.Path]::GetFileName($exe)) failed with exit code $LASTEXITCODE." }
}
function Require-Docker {
    if (!(Get-Command docker.exe -ErrorAction SilentlyContinue)) {
        throw 'Docker CLI missing. Complete scripts\prepare-docker.ps1 and start Docker Desktop in Linux-container mode.'
    }
    Invoke-Checked docker.exe @('compose','version')
    $engine = & docker.exe info --format '{{.OSType}}'
    if ($LASTEXITCODE -ne 0 -or $engine -ne 'linux') { throw 'Start the Docker Desktop Linux engine and retry.' }
}
function Invoke-Compose([string[]]$arguments) {
    Invoke-Checked docker.exe (@('compose','--project-name',$project,'--env-file',$env:NEXUS_ENV_FILE,'-f',(Join-Path $root 'compose.yaml')) + $arguments)
}
function Get-RunningComposeServices {
    # Compose 5.8.1 prints a newline for an empty service list. PowerShell 5.1
    # returns that as one empty string, which must not count as a service.
    foreach ($line in (Invoke-Compose @('ps','--status','running','--services'))) {
        if (-not [string]::IsNullOrWhiteSpace($line)) { $line.Trim() }
    }
}
function Wait-Url([string]$url) {
    for ($i = 0; $i -lt 40; $i++) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 -Uri $url -ErrorAction Stop
            if ($response.StatusCode -eq 200) { return }
        } catch {}
        Start-Sleep -Milliseconds 750
    }
    throw "Timed out waiting for $url. Inspect logs in $stateDir."
}
function Get-TrackedProcess([string]$name) {
    $record = Join-Path $stateDir "$name.json"
    if (!(Test-Path $record)) { return }
    $saved = Get-Content -Raw $record | ConvertFrom-Json
    $process = Get-Process -Id $saved.id -ErrorAction SilentlyContinue
    if ($process -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $saved.ticks -and $process.Path -eq $saved.path) { return $process }
}
function Start-Tracked([string]$name, [string]$exe, [string]$arguments, [string]$directory) {
    if (Get-TrackedProcess $name) { return }
    $process = Start-Process -FilePath $exe -ArgumentList $arguments -WorkingDirectory $directory -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $stateDir "$name.log") -RedirectStandardError (Join-Path $stateDir "$name.err.log")
    $process.Refresh()
    if ($process.HasExited) { throw "$name exited during startup. Inspect $stateDir." }
    @{id=$process.Id; ticks=$process.StartTime.ToUniversalTime().Ticks.ToString(); path=(Get-Item -LiteralPath $exe).FullName} | ConvertTo-Json | Set-Content (Join-Path $stateDir "$name.json")
}
function Stop-Tracked([string]$name) {
    $process = Get-TrackedProcess $name
    if ($process) { $process.Kill(); $process.WaitForExit(5000) | Out-Null }
    $record = Join-Path $stateDir "$name.json"
    if (Test-Path $record) { Remove-Item -LiteralPath $record }
}
function Test-PortFree([int]$port) {
    $socket = New-Object Net.Sockets.TcpClient
    try {
        $socket.Connect([Net.IPAddress]::Loopback,$port)
        throw "Loopback port $port is occupied. Close the conflicting listener, then retry."
    } catch [Net.Sockets.SocketException] {
        if ($_.Exception.SocketErrorCode -ne [Net.Sockets.SocketError]::ConnectionRefused) { throw }
    } finally { $socket.Dispose() }
}
