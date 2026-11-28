<#
Convert runs to MCAP, push them into the netbots-viz sandbox, run captures there, pull the images back.

  viz/run.ps1 -Runs loss/loss=0.8/seed1 -Capture "loss_loss_0.8_seed1 --at 5 30"
  viz/run.ps1 -Runs loss/loss=0.8/seed1 -Capture serve     # browse it live at http://localhost:8080

-Runs are paths under results/. Each becomes <name>.mcap (name: '/' and '=' replaced by '_') with the
experiment's ideal-network reference run drawn as ghosts. Each -Capture string is one capture.py command line.
Outputs land in -Out (default results/_viz).
#>
param([string[]]$Runs = @(), [string[]]$Capture = @(), [string]$Out = "results/_viz")
$ErrorActionPreference = "Stop"
$Name = "netbots-viz"
$Repo = Split-Path $PSScriptRoot
$Stage = Join-Path ([IO.Path]::GetTempPath()) "netbots-viz-stage"
if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
New-Item -ItemType Directory -Force "$Stage/in", "$Stage/data" | Out-Null

Copy-Item "$PSScriptRoot/layout.json", "$PSScriptRoot/serve.py", "$PSScriptRoot/capture.py", "$PSScriptRoot/sandbox_run.sh" "$Stage/in"
foreach ($r in $Runs) {
    $dir = Join-Path "$Repo/results" $r
    $n = (Get-Content "$dir/config.json" | ConvertFrom-Json).n
    $ref = Join-Path (Split-Path (Split-Path $dir)) "_reference_n$n"
    $refArg = if (Test-Path $ref) { @("--ref", $ref) } else { @() }
    python "$Repo/analysis/to_mcap.py" $dir @refArg -o "$Stage/data/$($r -replace '[/=]', '_').mcap"
    if ($LASTEXITCODE) { throw "to_mcap failed for $r" }
}

if (-not ((wsl -l -q) -replace "`0", "" | Where-Object { $_ -eq $Name })) { throw "no $Name distro: run viz/sandbox.ps1 first" }
wsl -d $Name -u root -- sh -c "rm -rf /work/in /work/data && mkdir -p /work"
tar.exe -cf - -C $Stage in data | wsl -d $Name -u root -- tar -xf - -C /work
if ($LASTEXITCODE) { throw "copy into $Name failed" }
wsl -d $Name -u root -- sh -c "sed -i 's/\r$//' /work/in/*.sh /work/in/*.py"
wsl -d $Name -u root --exec bash /work/in/sandbox_run.sh @Capture   # --exec: no shell, so each -Capture string stays one argument
$rc = $LASTEXITCODE

New-Item -ItemType Directory -Force $Out | Out-Null
wsl -d $Name -u root -- tar -cf - -C /work/out . | tar.exe -xf - -C $Out
Remove-Item -Recurse -Force $Stage
if ($rc) { throw "capture failed (exit $rc); partial outputs in $Out" }
Get-ChildItem $Out -File | Select-Object Name, Length
