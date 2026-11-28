# Create the throwaway WSL distro `netbots-viz` (re-runnable). It cannot see C:\ or start Windows programs;
# files go in and out only as tar streams over stdin/stdout. Reset: wsl --unregister netbots-viz
$ErrorActionPreference = "Stop"
$Name = "netbots-viz"
$Dir = Join-Path $env:LOCALAPPDATA $Name
$Rootfs = Join-Path $Dir "ubuntu-base-24.04.5-base-amd64.tar.gz"
New-Item -ItemType Directory -Force $Dir | Out-Null

if (-not ((wsl -l -q) -replace "`0", "" | Where-Object { $_ -eq $Name })) {
    if (-not (Test-Path $Rootfs)) {
        curl.exe -fL -o $Rootfs "https://cdimage.ubuntu.com/ubuntu-base/releases/24.04/release/ubuntu-base-24.04.5-base-amd64.tar.gz"
    }
    wsl --import $Name (Join-Path $Dir "disk") $Rootfs --version 2
    if ($LASTEXITCODE) { throw "wsl --import failed" }
    # Isolation first: lock the distro down before anything else runs inside it.
    wsl -d $Name -u root -- sh -c "printf '[automount]\nenabled=false\nmountFsTab=false\n[interop]\nenabled=false\nappendWindowsPath=false\n' > /etc/wsl.conf"
    wsl --terminate $Name
}

if ((wsl -d $Name -u root -- sh -c "ls /mnt/c 2>/dev/null | wc -l") -ne "0") { throw "$Name can see C:\ - isolation broken" }
tar.exe -cf - -C $PSScriptRoot provision.sh | wsl -d $Name -u root -- tar -xf - -C /root
wsl -d $Name -u root -- sh -c "sed -i 's/\r$//' /root/provision.sh && bash /root/provision.sh"
if ($LASTEXITCODE) { throw "provision failed" }
