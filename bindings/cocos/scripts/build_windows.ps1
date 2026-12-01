# Builds the Windows game of bindings/cocos/project with MSVC (Visual Studio 2022 Build Tools), after
# run_cocos_build.ps1 -Platform windows wrote the Visual Studio solution into build\windows\proj.
#   powershell -File bindings/cocos/scripts/build_windows.ps1            # Debug
#   powershell -File bindings/cocos/scripts/build_windows.ps1 -Config Release
# The first build compiles the whole engine (several minutes); later ones only what changed.
# Result: build\windows\proj\<Config>\alphaclip-cocos.exe with alphaclip.dll and the game's data next to it.
param(
    [string]$Config = "Debug",
    [string]$Variant = "",   # e.g. vulkan: builds build\windows-vulkan (run_cocos_build.ps1 -Platform windows -Variant vulkan)
    [string]$Project = "",
    [string]$CMake = "C:\ProgramData\cocos\editors\Creator\3.8.8\resources\tools\cmake\bin\cmake.exe"
)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Project) { $Project = Join-Path (Split-Path -Parent $here) "project" }
$Project = (Resolve-Path $Project).Path
$folder = if ($Variant) { "windows-$Variant" } else { "windows" }
$build = Join-Path $Project "build\$folder\proj"
if (-not (Test-Path (Join-Path $build "CMakeCache.txt"))) { "missing $build\CMakeCache.txt: run run_cocos_build.ps1 -Platform windows first"; exit 1 }
$logDir = Join-Path $Project "temp\alphaclip-build"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir "msbuild-$folder-$Config.log"
$sw = [Diagnostics.Stopwatch]::StartNew()
# (as quoted strings: PowerShell would split -verbosity:minimal into two arguments)
& $CMake --build $build --config $Config -- "-verbosity:minimal" "-maxcpucount" "-nologo" *> $log
$code = $LASTEXITCODE
"cmake --build ($Config): exit code $code after $([int]$sw.Elapsed.TotalSeconds) s"
$errors = Select-String -Path $log -Pattern ": (fatal )?error |LINK : |error MSB" | Select-Object -First 30
if ($errors) { "--- errors:"; $errors | ForEach-Object { $_.Line.Trim().Substring(0, [Math]::Min(320, $_.Line.Trim().Length)) } }
$exe = Join-Path $build "$Config\alphaclip-cocos.exe"
if (Test-Path $exe) { "exe: $exe ({0:N1} MB)" -f ((Get-Item $exe).Length / 1MB); "alphaclip.dll next to it: $(Test-Path (Join-Path $build "$Config\alphaclip.dll"))" }
"log: $log"
exit $code
