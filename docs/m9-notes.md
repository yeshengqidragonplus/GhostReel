# M9 笔记

M9:Cocos Creator 3.x 绑定(原生扩展 + TypeScript 组件)和着色器生成脚本的 Cocos 后端。结论见 [m9-conclusion.md](m9-conclusion.md)。
改 `bindings/cocos/`、`shaders/generate.py` 的 Cocos 部分,或者改两个着色器主源之前,先读这一篇。

核心库(`core/`)在 M9 **没有改动**:ABI、`ac_info`、共享库都和 M7 一样,版本号仍是 `0.1.0-m7`。Cocos 用的就是 Unity 包里那两个二进制(`alphaclip.dll`、`libalphaclip.so`)。

## 代码布局(M9 新增和改动)

```
bindings/cocos/
  README.md
  project/                              Cocos Creator 3.8.8 工程(示例 + 测试);绑定本身放在它里面(和 Godot 的 addons 一样)
    assets/alphaclip/                   脚本侧:AlphaClipPlayer.ts、AlphaClipTexture.ts、AlphaClipNative.ts
    assets/alphaclip/shaders/           资源包 alphaclip-shaders:alphaclip-yuv-to-rgba.effect、alphaclip-edge.effect(生成的,提交在库里)、
                                        alphaclip-sprite.effect(手写)
    native/plugins/alphaclip/           原生插件:cc_plugin.json、src/alphaclip_cocos.cpp、android/arm64-v8a 和 windows/x86_64 的 *-config.cmake、alphaclip.def
    assets/app/                         Boot.ts、Demo.ts、TestRunner.ts、TestBehaviour.ts、Stage.ts
    assets/scenes/main.scene            make_scene.py 生成
  scripts/                              sync_native.sh、run_cocos_build.ps1、build_windows.ps1、build_android.ps1、check_types.ps1、make_scene.py、build-*.json
shaders/generate.py                     新增 Cocos 后端(`cocos --out-dir`)
core/tests/test_cocos.py                A 生成脚本、B 画面、C 对 Unity、D 行为
```

## 本机的构建条件(M9 才装的和才发现的)

| 东西 | 状态 |
|---|---|
| Cocos Creator 3.8.8 命令行 | `CocosCreator.exe --project <工程> --build "configPath=<json>"`:不开窗口、**不需要登录**;原生平台只做到"生成工程",编译要自己跑(cmake / gradle)。从脚本里拿不到它的退出码(`Start-Process` 看到的是空),以日志里的 `build Task (...) Finished` 为准 |
| Windows 原生:MSVC | Cocos 的 Windows 模板只认 Visual Studio 生成器,引擎的预编译库(v8 等)是 MSVC 的,llvm-mingw 用不了。2026-11-25 经用户同意装了 **Visual Studio 2022 Build Tools**(`vs_BuildTools.exe` 17.14.37906.3,4,474,072 字节,微软签名有效;只加 `Microsoft.VisualStudio.Workload.VCTools` + `Microsoft.VisualStudio.Component.VC.Tools.x86.x64`,装在 `E:\Tools\VSBuildTools2022`,2.83 GB,MSVC 14.44.35207;C 盘少了 0.32 GB)。沿用本机已有的 Windows SDK 10.0.19041。只装 Build Tools(没有 IDE)够用,CMake 的 "Visual Studio 17 2022" 生成器认它。**许可:**下载免费,但使用要有有效的 Visual Studio 许可(Community 对公司有规模限制),是否符合由公司判断(已告知用户) |
| Android:Gradle | 引擎模板用 Gradle 8.11.1 + AGP 8.10.1、JDK 17。用户的 `~/.gradle` 里只有 AGP 本体,缺 `lint-gradle 31.10.1` 及依赖;经同意下载到 `E:\Tools\gradle-home`(**103.0 MB、24 个文件**;Gradle 发行包和已有的 AGP 是从 `~/.gradle` 拷过去的,没有重复下载)。之后 `--offline` 能完整构建 |
| Android:NDK | **引擎的 C++ 用 NDK r30(clang 21)编不过**(`external/sources/json/document.h:319`,rapidjson 给 const 成员赋值,新 clang 当成错误)。改用 Unity 自带的 **NDK r23b**,通过联接 `E:\Tools\ndk-r23b-unity`(路径不带空格;只读使用,没有改动 Unity 的文件)。编辑器的构建配置里给 `ndkPath`,它只把版本号写进 `gradle.properties`;AGP 要靠 `local.properties` 里的 `ndk.dir` 才找得到 SDK 目录之外的 NDK,`build_android.ps1` 每次补上。我们自己的 `libalphaclip.so` 仍是 r30 编的(只有 C 接口,自带静态 libc++),和引擎用哪个 NDK 无关 |
| Android:SDK 36 | 引擎模板要 compileSdk 36 / build-tools 36.0.0,本机最高 35。`build_android.ps1` 用 `-PPROP_COMPILE_SDK_VERSION=35 -PPROP_BUILD_TOOLS_VERSION=35.0.0` 覆盖,不下载 SDK |

## 决定

### 1. 原生插件用引擎的"原生插件"机制,核心用带 C 接口的共享库

引擎(3.6 起)在工程的 `native/` 和 `extensions/` 下找 `cc_plugin.json`,对每个模块 `find_package(<target>)`,并生成调用 `cc_load_plugin_<target>()` 的代码。
我们的插件:`alphaclip_cocos-config.cmake` 声明一个 `IMPORTED SHARED` 的核心库,再把胶水 `src/alphaclip_cocos.cpp` 编成静态库 `alphaclip_cocos`。

- **胶水由游戏工程自己的编译器编**(Windows 是 MSVC,Android 是引擎用的 NDK),**核心是预编译的共享库**(clang / llvm-mingw、NDK r30),两边之间只有 C 接口。
  所以不用拿 MSVC 去编 libvpx(它没有 CMake 构建),也不受引擎 NDK 版本的限制;Cocos 和 Unity 用的是同一个二进制。
- Windows 上 MSVC 链接 DLL 要导入库:`sync_native.sh` 用 llvm-mingw 的 `llvm-dlltool` 从 `alphaclip.def` 生成 `alphaclip.lib`,并核对 `.def` 和 DLL 实际导出的 15 个函数一致(核心加了导出函数要同步改 `.def`)。DLL 靠引擎模板的 `WINDOWS_DLLS` 列表拷到 exe 旁边。
- Android 上 AGP 会把 CMake 里 `IMPORTED` 的 `.so` 自动打进 APK(没有额外配置)。

### 2. 脚本接口:一个全局对象 `alphaclipNative`,用整数句柄,不用带析构的 JS 对象

`alphaclipNative.open(...)` 返回句柄,`close(handle)` 关闭;脚本引擎关闭(重启游戏、退出)时胶水把还开着的全部关掉。没有依赖 GC 的析构回调,
所以"关没关"是确定的,`liveCount()` 可以直接用来查泄漏。函数表见 `AlphaClipNative.ts`。

- `open` 的来源可以是**路径**(用引擎的 `FileUtils::getDataFromFile` 读,APK 里的资源也读得到;字节由胶水持有到 `close`)或**字节**(拷贝一份)。
- `acquire(handle, clockUs, y, u, v, a)` 把到期的帧**按紧密行拷进脚本给的 `Uint8Array`**(每个平面每帧一次 memcpy),脚本再 `Texture2D.uploadData`。没有走"原生侧直接上传贴图"。
- `decodeNext` 是同步解码(不起线程),`showFrameAt(秒)` 用它:测试取"第 N 帧"、以及只显示一帧封面时不占线程。

### 3. 和 Unity、Godot 一样分两步:先画成一张预乘 RGBA 的 RenderTexture(偏离设计 §9.3 的字面)

设计 §9.3 只写了"材质用自定义 .effect"。做出来的是 M2 / M8 的同一个结构:平面 →(`alphaclip-yuv-to-rgba`)→ 输出;sidecar 要求边缘处理时中间多一遍(`alphaclip-edge`)。
理由和 M8 相同:边缘处理必须单独一遍;直通色素材先转预乘再缩放才不渗色;三端画面可以逐像素对齐。`AlphaClipPlayer.texture` 就是输出,
`Target Sprite` 会被设成"画面作 SpriteFrame + `alphaclip-sprite.effect` 的材质"(混合 One / OneMinusSrcAlpha;精灵的颜色按预乘的方式乘进去,透明度和染色都不出亮边)。

**每一遍怎么画:**一个自己的 `RenderScene`(`director.root.createScene`)里放一个四边形模型和一个正交相机(`renderer.scene.Camera`,目标是这一遍的 RenderTexture 的窗口),
交给引擎的管线去画。这样不占用使用者场景里的层、相机和节点(用组件相机的话,默认相机会看到我们的四边形)。相机只在"上传了新帧"之后的那一帧启用。
四边形的子网格用 `gfx` 缓冲直接建(不依赖 3D 模块的 `utils.createMesh`)。

Cocos 的 2D 直接在编码值上工作(相当于 Unity 的 Gamma 工程、Godot 的 2D),所以 `uLinearOutput` 恒为 0。

### 4. effect 放进一个资源包,按名字加载

组件用到的三个 effect 没有被任何场景引用,构建时不会被带上。所以 `assets/alphaclip/shaders` 这个文件夹标成资源包 `alphaclip-shaders`(`.meta` 里的 `isBundle`),
`AlphaClipPlayer` 第一次 `open` 时 `assetManager.loadBundle` 再取出来。因此 `open` 是异步的。拷到别的工程时这个文件夹的 `.meta` 要一起拷。

### 5. 着色器生成脚本的 Cocos 后端

`python -I shaders/generate.py cocos --out-dir <dir>`。片元程序仍是主源的文本,只有 effect 编译器强制的几处不同(都不改变算术):

- 非采样器的 uniform 必须放进 **uniform 块**,而且 std140 布局里不许有隐含的填充:按 vec4、vec2、float 的顺序排,末尾用 `acPadN` 补齐到 16 字节的倍数。
- 块里**不许有 vec3**(EFX2204):vec3 的 uniform `x` 变成 `vec4 xV4`,入口函数开头 `vec3 x = xV4.xyz;`,effect 的属性 `x` 用 `target: xV4.xyz` 指过去,所以主体和绑定仍用主源的名字。辅助函数里用到 vec3 uniform 会被生成脚本拒绝。
- 入口是 `vec4 frag ()`:主源 `main()` 的函数体原样跟在 `vec2 vUv = v_uv; vec4 oColor;` 后面,最后 `return oColor;`。`main()` 里有提前 `return` 会被拒绝。
- **`textureLod` 写成 `fragTextureLod`**(引擎的 chunk `common/texture/texture-lod`)。原因见下面"踩过的坑":编辑器导入 effect 时用 GLSL ES 1.00 做校验,片元着色器里没有 `textureLod`。在 GLES3 和 Vulkan 上这个包装就是 `textureLod`。这是唯一一处"语句和主源不同"的地方,只差这个名字。
- 读 RenderTexture 的那一遍(edge)在取样前调用引擎的 `CC_HANDLE_RT_SAMPLE_FLIP`:有的后端里渲染目标是底行在前。腐蚀的 13 个取样点上下对称,翻转不改变结果。
- **过滤方式不在着色器里**:Cocos 里它属于贴图。主源的 `// filter:` 标注在生成物里留作注释,绑定在 `AlphaClipTexture.ts` 的 `ALPHACLIP_SAMPLER_FILTERS` 里按同一张表设置,测试 A 核对两者一致。

**生成物提交在仓库里**(和 Godot 不同:那边是构建时生成、编进库里):编辑器要把 effect 当资源导入,`.meta` 里的 uuid 要稳定。测试 A 检查"提交的文件 == 生成脚本现在的输出"。

### 6. 场景文件是脚本生成的

没有操作过编辑器界面。`main.scene` 由 `scripts/make_scene.py` 从编辑器自带模板的场景派生(保留全局设置,去掉节点和对资源的引用),只加一个挂 `Boot` 的节点
(组件的 `__type__` 是脚本 uuid 的 23 位压缩形式)。其余节点(Canvas、相机、精灵、播放器)都在代码里建。

## 行为(都有测试)

| | |
|---|---|
| 打开 | `open(source, meta)` 异步(第一次要加载 effect 的资源包),之后同步打开:整个文件进内存。再次 `open` 先关掉旧的 |
| sidecar | `meta` 可以是 `JsonAsset`、文本或对象;不给就是自动模式 |
| 解码线程 | 第一次 `play()` 才 `start`。只打开、或者只 `showFrameAt` 的播放器不占线程 |
| 时钟 | `update(dt)` 里累加 `dt × speed`;`director.pause()` 会停住它 |
| 片尾 | 最后一帧显示满它自己的时长,然后停止,发 `alphaclip-finished`,位置回到 0,画面留在最后一帧 |
| `stop()` | 不再播放,位置回 0,画面保留;下次 `play()` 从头开始 |
| 循环 | `loop`:核心里无缝循环,位置在一遍之内;关掉后在下一个片尾结束 |
| 暂停 | `pause()` / `play()`;**暂停时 seek 会刷新画面**(Godot 绑定做不到) |
| 销毁 | 组件 `onDestroy` ⇒ `close()` ⇒ `ac_close`;`AlphaClipPlayer.liveCounts` 给出播放器、核心片子、贴图对象三个计数 |
| 日志 | 错误以 `AlphaClip: ` 开头,带核心的文本;同时发 `alphaclip-error` |

没有做的(设计 §9.4):全局实例上限和降级为静态首帧;"应用切后台"没有单独处理(切后台时引擎不再调用 `update`,时钟自然停,解码线程在队列满时自己停;没有在设备上验证);音频。

## 测试方法(`core/tests/test_cocos.py`)

- **A** 生成脚本:Cocos 文本逐条语句等于主源(允许上面列的差别);uniform 块没有隐含填充;提交的 effect 是最新的;过滤表和主源一致;4 种该拒绝的主源;命令行。不需要游戏。
- **B** 画面:复用 `test_preview.py` 的作业表(Gamma 那一半,82 张)。游戏里的 `TestRunner.ts` 对每个作业开一个 `AlphaClipPlayer`,`showFrameAt` 取到那一帧,
  把输出、第一遍(有边缘处理时)、以及"一个精灵叠在纯色背景上"的合成读回来写成原始 RGBA。判定和预览页、Godot 的 B 部分相同。
- **C** 和 Unity 的 Gamma 导出逐像素比。
- **D** 行为(`TestBehaviour.ts`):上表各项、5 种坏输入 + 截断的片子 + 空播放器、300 次创建销毁、循环浸泡。

游戏怎么知道要跑测试:命令行 `--alphaclip-jobs <jobs.json>`(桌面),或者 `<可写目录>/alphaclip-test/jobs.json` 存在(设备)。否则跑示例。

**在手机上跑(`test_cocos.py --device <序列号> [--apk <apk>] [--uninstall]`,2026-12-01 起):**APK 是 Debug 构建(`application-debuggable`),所以可以用 `adb shell run-as com.alphaclip.m9test ...`
进到应用自己的目录,只在那里读写:

1. 任务文件和片子打成 tar,经 `adb exec-in run-as <包名> tar xf - -C files` 写进应用的 `files/alphaclip-test/`(`jobs.json` 里的片子路径改成手机上的 `/data/user/0/<包名>/files/alphaclip-test/clips/...`,`out` 指到 `.../out`)。
   **`exec-in` 在 tar 还没写完时就返回了**(所以写完要轮询每个文件的大小);`adb shell` 传二进制流会弄坏它(`tar: EOF: Illegal seek`)。
2. 等手机**解锁**(屏幕锁着时应用起不来画面;脚本只等、不会去解锁,最长 15 分钟),然后 `am start -W -n com.alphaclip.m9test/com.cocos.game.AppActivity`。
   应用默认不保持屏幕常亮,手机的息屏超时是 30 秒,所以脚本每 10 秒发一个没有应用会理会的按键事件(`KEYCODE_SHIFT_LEFT`)当作"用户活动"。
3. 轮询 `files/alphaclip-test/out/report.json` 是否出现(`Boot.ts` 最后写它),应用中途消失就当崩溃;结束后取回 `logcat --pid` 的日志。
4. 用 `adb exec-out run-as <包名> tar cf - -C files alphaclip-test/out` 取回结果,然后判定和桌面上完全一样(B / C / D 的代码没有分支)。
5. 不管成败都 `am force-stop`、删掉 `files/alphaclip-test`;`--uninstall` 再卸载应用。手机上别处没有写过东西。

没有用 `/data/local/tmp`:`run-as` 的应用身份写不进去,而且不需要。读 `adb devices` 之外的任何设备操作都只针对 `com.alphaclip.m9test`。

读回的行序:`RenderTexture.readPixels` 在帧缓冲原点在下的后端(GLES)先给底行,`report.json` 里的 `rows_bottom_first` 说明,Python 侧翻回来。

## 踩过的坑

- **effect 编译器只用 GLSL ES 1.00 的变体做校验**,并且先删掉没被调用的函数、再把 `textureLod` 改名成 `texture2DLod`。所以:片元程序里直接写 `textureLod` 会报
  "no matching overloaded function";自己补一个叫 `texture2DLod` 的函数没用(改名之前它"没被调用",被删了);用 `#define textureLod(tex, uv, lod) ...` 也不行(编译器把宏参数 `tex` 当成采样器名,EFX2300)。
  引擎自己的 effect 一律走 `fragTextureLod`。`#if __VERSION__ < 300` 这类条件本身是正常求值的。
- uniform 块里不许有 vec3(EFX2204),不许有隐含填充。
- **编辑器的构建只转译 TypeScript,不做类型检查**:引擎 API 名字写错要到运行时才报。`scripts/check_types.ps1` 用引擎自带的 `tsc` 检查(`--skipLibCheck`,引擎自己的声明文件在 strict 下有上百个错误)。
  这次靠它在第一次运行前抓到 3 处(`deviceManager` 在 `gfx` 命名空间里、`Texture2D.PixelFormat` 只是类型、`createScene` 要 `name`)。
- **原生构建里销毁顺序是真的**:节点的 `destroy()` 到帧末才生效;如果在那之前销毁了某个相机的 RenderTexture,帧末相机销毁时会去访问已释放的窗口(访问冲突,0xC0000005)。
  Web 上这只是没人注意的悬空引用。先销毁节点,等一帧,再销毁贴图。绑定自己的顺序是"相机先脱离窗口,再销毁贴图"。
- `RenderingSubMesh.destroy()` 会销毁交给它的顶点缓冲和索引缓冲,不要自己再销毁一次。
- 引擎给"显示 RenderTexture 的精灵"用的内置材质(`rt-...`)只登记在一张表里、没有持有引用:最后一个用它的精灵销毁后资源系统会把它销毁,下一个精灵拿到的是死材质
  (`Cannot read properties of undefined (reading 'blendState')`)。只影响测试里的对照(把画面当普通贴图画);`TestRunner.ts` 里手动加了一个引用。我们自己的材质不走这条路。
- `UIRenderer.srcBlendFactor` 是引擎内部接口(不在声明文件里),所以预乘混合用自己的 effect,不去改精灵的混合因子。
- **带调试器跑不崩、不带必崩**的问题,用 `cdb -hd`(关掉调试堆)并把输出重定向到文件才复现出来(`C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe`,本机已有;Debug 构建有符号)。
- Windows 上 GLES3 后端用的是 PowerVR 的 GLES 模拟库(PVRVFrame),它跑在**集成显卡**上;要用独立显卡就用 Vulkan 后端(`-Variant vulkan`)。
- `director.root.device.memoryStatus.textureSize` 在"往新建的 RenderTexture 里画过再销毁"之后不回到原值,**不用 AlphaClip 也一样**,不能拿来判泄漏。
- **手机(2026-12-01):**`dumpsys window | grep isKeyguardShowing` 判断锁屏;锁屏下应用起不来画面,而屏幕锁着时能做的只有等主人解锁。`adb exec-in` 的坑见上面"在手机上跑"。
  `adb install` / `uninstall` / `run-as` 都不需要解锁。Pixel 6a 的 `getWritablePath()` 是 `/data/user/0/<包名>/files/`(引擎的 Java 助手用的是 `getFilesDir()`,不是缓存目录)。
- 手机上 `build_android.ps1` 可能在 Gradle 已经 `BUILD SUCCESSFUL` 之后还不返回(`Start-Process -Wait` 在等 Gradle 的后台守护进程),APK 其实已经生成;这时停掉脚本、不要去杀 java 进程(用户的东西也是 java)。
- PowerShell 里 `-verbosity:minimal` 会被拆成两个参数(要加引号);`"$Task: ..."` 里的冒号要写成 `${Task}:`;工作目录在多次调用之间是保留的,脚本里用绝对路径。
- `local.properties` 末尾没有换行,直接追加一行会接在 `sdk.dir` 那一行后面。

## 关于"每打开一个片子,进程内存涨一点"

结论和建议在 [m9-conclusion.md](m9-conclusion.md) 的"内存问题:数据和建议"。这里记方法和数据。

**方法:**测试里的 `cycles` 循环(`TestBehaviour.ts`)做"创建、打开、画一帧、销毁",`test_cocos.py` 从外面采样进程私有内存:Windows 每 0.5 秒读一次进程的私有字节;手机约每 1.5 秒读一次应用自己的
`/proc/<pid>/smaps_rollup` 的 `Private_Clean + Private_Dirty`。比较采样序列的第二个和最后一个四分之一段的均值,再除以大约一半的循环数。每个数只跑了一次,当量级看。
`--memory-cycles N`(只量:加 `--only M`)、`--memory-isolate`(多量两组对照)、`--device <序列号>`(在手机上量)。

`cycle_control` 的几种对照(`TestBehaviour.ts`):`true` = 新相机 + 新 RenderTexture;`'rt_only'` = 只新建、销毁 RenderTexture;`'shared_rt'` = 每次新相机,但始终用同一张 RenderTexture。

**数据**(Debug 构建、320×180 的片子):

| 每次循环做的事 | Windows GLES3(6000 次) | **Windows Vulkan**(3000 次) | **Pixel 6a GLES3**(3000 次) |
|---|---|---|---|
| AlphaClipPlayer(打开、播放、一帧、销毁) | 约 17 KB | **约 439 KB** | 约 5.4 KB(37 个样本) |
| 新相机 + 新 RenderTexture(没有 AlphaClip) | 约 13.5 KB | **约 399 KB** | 约 8.0 KB |
| 只新建、销毁 RenderTexture | — | 约 26 KB | 约 8.4 KB |
| 新相机,**同一张** RenderTexture | — | **约 −1 KB** | 约 8.1 KB |

(Windows GLES3 和 Vulkan 6000 次的早先数:Vulkan 的 AlphaClipPlayer 约 423 KB、对照约 381 KB,进程从 1530 MB 涨到 2770 MB。)

**读法:**Vulkan 上增长要同时有"新建的 RenderTexture"和"相机往里画",复用 RenderTexture 就没有;手机上四种做法没有区别。
先前的推断("引擎的自定义管线按渲染窗口的 id 给每个被相机画过的窗口登记资源,没有删除的接口")和这些数据一致,但**仍然只是读源码的推断,没有证实**
(没有在引擎里加过计数、没有在 Release 构建、更大的分辨率上量过)。
