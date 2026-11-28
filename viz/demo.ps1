# Regenerate the README media in docs/media from committed results (needs viz/sandbox.ps1 once).
#   replay_baseline.png   baseline run at t=30 s
#   replay_delay400.png   the same moment with 400 ms network delay
#   demo.gif              80 % packet loss, t=18..33 s at 2x, ghosts = same run on an ideal network
$ErrorActionPreference = "Stop"
$Repo = Split-Path $PSScriptRoot
$Raw = Join-Path ([IO.Path]::GetTempPath()) "netbots-viz-demo"
$Media = "$Repo/docs/media"
if (Test-Path $Raw) { Remove-Item -Recurse -Force $Raw }

& "$PSScriptRoot/run.ps1" -Out $Raw `
    -Runs "baseline/base/seed1", "latency/delayMs=400/seed1", "loss/loss=0.8/seed1" `
    -Capture "baseline_base_seed1 --at 30", "latency_delayMs_400_seed1 --at 30", "loss_loss_0.8_seed1 --gif 18:33 --speed 2"

New-Item -ItemType Directory -Force $Media | Out-Null
Copy-Item "$Raw/baseline_base_seed1_t30.png" "$Media/replay_baseline.png"
Copy-Item "$Raw/latency_delayMs_400_seed1_t30.png" "$Media/replay_delay400.png"
Copy-Item "$Raw/loss_loss_0.8_seed1.gif" "$Media/demo.gif"
$gif = (Get-Item "$Media/demo.gif").Length / 1MB
if ($gif -gt 5) { throw ("demo.gif is {0:N1} MB (budget 5 MB): lower --fps or shorten --gif" -f $gif) }
Get-ChildItem $Media | Select-Object Name, @{ n = "KB"; e = { [int]($_.Length / 1KB) } }
