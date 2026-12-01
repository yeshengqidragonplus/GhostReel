# Type-checks the TypeScript of bindings/cocos/project with the engine's own TypeScript compiler.
#   powershell -File bindings/cocos/scripts/check_types.ps1
# Worth running before every build: the editor's build only transpiles the scripts, so a type error (a wrong engine
# API name, for instance) would show up only when the game runs. Errors inside the engine's own declaration files
# are skipped (--skipLibCheck); only lines about assets/ are shown. The project must have been opened or built once
# (temp/tsconfig.cocos.json is written by the editor).
param([string]$Project = "", [string]$Engine = "C:\ProgramData\cocos\editors\Creator\3.8.8\resources\resources\3d\engine", [string]$Node = "node")
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Project) { $Project = Join-Path (Split-Path -Parent $here) "project" }
$Project = (Resolve-Path $Project).Path
if (-not (Test-Path (Join-Path $Project "temp\tsconfig.cocos.json"))) { "missing temp\tsconfig.cocos.json: run run_cocos_build.ps1 once"; exit 1 }
Push-Location $Project
try {
    $out = & $Node (Join-Path $Engine "node_modules\typescript\bin\tsc") --noEmit --skipLibCheck -p tsconfig.json 2>&1 | ForEach-Object { "$_" }
} finally { Pop-Location }
$mine = @($out | Where-Object { $_ -match "^assets[/\\]" })
if ($mine.Count -gt 0) { $mine; "type check: $($mine.Count) error(s)"; exit 1 }
"type check: no errors in assets/"
exit 0
