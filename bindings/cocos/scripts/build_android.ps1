# Builds the Android APK of bindings/cocos/project with Gradle, after run_cocos_build.ps1 -Platform android wrote the
# Gradle project into build\android\proj.
#   powershell -File bindings/cocos/scripts/build_android.ps1            # may download missing Gradle dependencies: ASK first
#   powershell -File bindings/cocos/scripts/build_android.ps1 -Offline   # nothing can be downloaded (dead proxy + --offline)
# What this machine needs, and why the script sets it (see docs/m9-notes.md):
#   * GRADLE_USER_HOME = E:\Tools\gradle-home: Gradle 8.11.1, AGP 8.10.1 and their dependencies are cached there.
#   * JDK 17 (AGP 8 needs it).
#   * NDK r23b (Unity's bundled one, through the junction E:\Tools\ndk-r23b-unity): the engine's C++ does not compile
#     with NDK r30 (clang 21). Our own libalphaclip.so is prebuilt with r30 and only linked here.
#   * compileSdk / build-tools 35: the engine's template asks for 36, which is not installed (it would be a download).
# Result: build\android\proj\build\alphaclip-cocos\outputs\apk\debug\alphaclip-cocos-debug.apk
param(
    [string]$Project = "",
    [string]$Task = "assembleDebug",
    [string]$GradleHome = "E:\Tools\gradle-home",
    [string]$JavaHome = "C:\Program Files\Java\jdk-17",
    [string]$Ndk = "E:/Tools/ndk-r23b-unity",
    [switch]$Offline
)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Project) { $Project = Join-Path (Split-Path -Parent $here) "project" }
$Project = (Resolve-Path $Project).Path
$proj = Join-Path $Project "build\android\proj"
if (-not (Test-Path (Join-Path $proj "gradlew.bat"))) { "missing $proj\gradlew.bat: run run_cocos_build.ps1 -Platform android first"; exit 1 }
# The editor writes local.properties with the SDK only; AGP finds an NDK outside the SDK folder through ndk.dir.
$sdk = (Get-Content (Join-Path $proj "local.properties") | Where-Object { $_ -match "^sdk\.dir=" } | Select-Object -First 1)
[IO.File]::WriteAllText((Join-Path $proj "local.properties"), "$sdk`nndk.dir=$($Ndk.Replace(':', '\:'))`n")
$env:JAVA_HOME = $JavaHome
$env:GRADLE_USER_HOME = $GradleHome
$gradleArgs = @($Task, "--console=plain", "-PPROP_COMPILE_SDK_VERSION=35", "-PPROP_BUILD_TOOLS_VERSION=35.0.0")
if ($Offline) {
    $env:JAVA_TOOL_OPTIONS = "-Dhttp.proxyHost=127.0.0.1 -Dhttp.proxyPort=9 -Dhttps.proxyHost=127.0.0.1 -Dhttps.proxyPort=9"
    $gradleArgs += "--offline"
}
$logDir = Join-Path $Project "temp\alphaclip-build"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir "gradle.log"; $err = Join-Path $logDir "gradle.err.log"
$files = Join-Path $GradleHome "caches\modules-2\files-2.1"
function Measure-Dir($d) { $m = Get-ChildItem $d -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum; return @($m.Sum, $m.Count) }
$b = Measure-Dir $files
$sw = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath (Join-Path $proj "gradlew.bat") -WorkingDirectory $proj -NoNewWindow -PassThru -Wait `
    -ArgumentList $gradleArgs -RedirectStandardOutput $log -RedirectStandardError $err
$a = Measure-Dir $files
"gradle ${Task}: exit code $($p.ExitCode) after $([int]$sw.Elapsed.TotalSeconds) s; downloaded {0:N1} MB in {1} files" -f (($a[0] - $b[0]) / 1MB), ($a[1] - $b[1])
if ($p.ExitCode -ne 0) {
    "--- errors:"
    Get-Content $err | Select-String -Pattern "error:|What went wrong|FAILED|ninja: build stopped|No cached version" | Select-Object -First 25 |
        ForEach-Object { $_.Line.Trim().Substring(0, [Math]::Min(320, $_.Line.Trim().Length)) }
}
Get-ChildItem (Join-Path $proj "build") -Recurse -Filter *.apk -ErrorAction SilentlyContinue | ForEach-Object { "apk: {0} ({1:N1} MB)" -f $_.FullName, ($_.Length / 1MB) }
"logs: $log"
exit $p.ExitCode
