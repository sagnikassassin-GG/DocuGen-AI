function Protect-PrivatePath([string]$path, [switch]$Directory) {
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $rights = if ($Directory) { '(OI)(CI)F' } else { 'F' }
    & icacls.exe $path /inheritance:r /grant:r ("*{0}:{1}" -f $sid,$rights) ("*S-1-5-18:$rights") ("*S-1-5-32-544:$rights") | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Unable to restrict access to $path. Use an NTFS location owned by your Windows account." }
}
