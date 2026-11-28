# Render every docs/diagrams/*.puml to PNG with a pinned PlantUML jar (needs Java; Smetana layout, no Graphviz).
$ErrorActionPreference = "Stop"
$Version = "1.2026.10"
$Jar = Join-Path $env:LOCALAPPDATA "plantuml/plantuml-$Version.jar"
if (-not (Test-Path $Jar)) {
    New-Item -ItemType Directory -Force (Split-Path $Jar) | Out-Null
    curl.exe -fsSL -o $Jar "https://github.com/plantuml/plantuml/releases/download/v$Version/plantuml-$Version.jar"
}
java -jar $Jar -tpng -o $PSScriptRoot (Join-Path $PSScriptRoot "*.puml")
if ($LASTEXITCODE) { throw "plantuml failed" }
Get-ChildItem $PSScriptRoot -Filter *.png | Select-Object Name, Length
