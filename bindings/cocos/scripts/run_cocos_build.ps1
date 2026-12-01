# Runs Cocos Creator 3.8.8 from the command line on bindings/cocos/project: imports the assets, compiles the scripts
# and the effects and writes the native project for one platform (build/<platform> inside the project).
#   powershell -File bindings/cocos/scripts/run_cocos_build.ps1 -Platform windows
#   powershell -File bindings/cocos/scripts/run_cocos_build.ps1 -Platform android
#   powershell -File bindings/cocos/scripts/run_cocos_build.ps1 -Platform windows -Variant vulkan   # the Vulkan backend
# The editor starts without a window for this and needs no login. Its own exit code is not reliable from a script
# (Start-Process sees an empty one), so the result is read from the log: the line "build Task (...) Finished".
# Then build the native side with build_windows.ps1 / build_android.ps1.
param(
    [Parameter(Mandatory = $true)][ValidateSet("windows", "android")][string]$Platform,
    [string]$Variant = "",   # e.g. vulkan: uses build-windows-vulkan.json and writes build\windows-vulkan
    [string]$Project = "",
    [string]$Cocos = "C:\ProgramData\cocos\editors\Creator\3.8.8\CocosCreator.exe",
    [int]$TimeoutSec = 1200
)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Project) { $Project = Join-Path (Split-Path -Parent $here) "project" }
$Project = (Resolve-Path $Project).Path
$name = if ($Variant) { "$Platform-$Variant" } else { $Platform }
$config = Join-Path $here "build-$name.json"
$logDir = Join-Path $Project "temp\alphaclip-build"
New-Item -ItemType Directory -Force $logDir | Out-Null
$out = Join-Path $logDir "cocos-$name.stdout.log"
$err = Join-Path $logDir "cocos-$name.stderr.log"
$sw = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath $Cocos -ArgumentList @("--project", "`"$Project`"", "--build", "`"configPath=$config`"") -PassThru `
    -RedirectStandardOutput $out -RedirectStandardError $err
if (-not $p.WaitForExit($TimeoutSec * 1000)) {
    "TIMEOUT after $TimeoutSec s: stopping the editor process this script started"
    & taskkill /PID $p.Id /T /F | Out-Null
    exit 124
}
$text = Get-Content $out -Raw -Encoding UTF8
$finished = $text -match "build Task \($([regex]::Escape($name))\) Finished"
# What matters to us in the editor's output: script and effect compile errors, and the build's own errors.
$problems = Select-String -Path $out, $err -Encoding UTF8 -Pattern "error TS\d+|\[Assets\].*(error|Error)|Effect.*(error|Error)|EFX\d+|- error:|Build Failed|build failed|Error:" |
    # Two lines every build of this editor prints, also for an untouched template project (seen in M9): its
    # polyfill step complains about a webpack option, and the script / engine build workers are ended with SIGTERM.
    Where-Object { $_.Line -notmatch "sentry|ERR_INTERNET|ERR_NAME_NOT|net::|buildPolyfillsCommand|SIGTERM in task build-(script|engine)" }
"cocos build ($name): {0} after {1} s" -f ($(if ($finished) { "finished" } else { "DID NOT FINISH" })), [int]$sw.Elapsed.TotalSeconds
if ($problems) {
    "--- problems reported by the editor ($($problems.Count)):"
    $problems | Select-Object -First 40 | ForEach-Object { $_.Line.Trim().Substring(0, [Math]::Min(300, $_.Line.Trim().Length)) }
}
"logs: $out"
if (-not $finished) { exit 1 }
if ($problems) { exit 2 }
exit 0
