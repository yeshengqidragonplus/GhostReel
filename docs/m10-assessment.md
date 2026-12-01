# M10 评估:扩展平台

状态:**定稿**(2026-12-01,用户选了"到此为止")。M10 在设计文档里是"iOS / macOS / Cocos Web / WebGL(按需),每个平台单独评估"。
这份文档只做评估:**没有写任何平台的代码,没有下载任何东西**。你的决定见最后一节。

## 一句话

- **iOS、macOS:** 三个引擎的官方文档都要求在 **Mac + Xcode** 上构建,这台电脑做不了、也验证不了。要做就得有一台 Mac(iOS 真机还要一个 Apple 开发者账号)。
- **Web(浏览器):** 做得了,而且是这台电脑上唯一能做并验证的新平台。关键是把**我们自己的核心编成 WebAssembly**(和原生同一份 libvpx + libwebm,解码结果应与原生逐字节一致),三个引擎里只有 **Cocos Web** 的路是官方文档讲清楚的、不用另装引擎模块。需要先下载 Emscripten(下载前我会先报文件名、来源、大小)。
- **不推荐:** 用浏览器自带的视频解码(`<video>` / WebCodecs)当主路径:解码器和结果不由我们控制,透明通道的支持我没核实到,Safari 的支持也不完整。

## 这台电脑现在有什么(我查过的)

| 东西 | 状态 |
|---|---|
| Mac / Xcode | **没有**(`xcodebuild` 不存在) |
| Emscripten(`emcc`) | **没装**。Docker 没有;WSL 里有一个 Ubuntu 24.04(停着,没用过) |
| 浏览器 | Chrome 158、Edge,M6 的测试已经能用它们跑页面 |
| Unity 的平台模块 | 2022.3.62f2 和 6000.3.2f1 有 `iOSSupport`、`AndroidPlayer`、`windowsstandalonesupport`;**没有 WebGL、没有 macOS 的模块**(装的话要在 Unity Hub 里下载,通常是 GB 级) |
| Godot | 官方 4.7.2 编辑器;**没有任何导出模板**(Web 的、iOS 的都没有) |
| Cocos Creator 3.8.8 | 自带 Web 构建(`web-mobile` / `web-desktop`),我没试过;引擎自带一套 Emscripten 做的 wasm 模块(Spine、Box2D) |
| 磁盘 | E: 剩约 61 GB,D: 20 GB,C: 19 GB |

## 各平台

### iOS

- **要求:**Unity 的 iOS 构建先生成 Xcode 工程,再用 Xcode 出包,Xcode 只有 macOS 才有;Godot 4 导出 iOS 要在装了 Xcode 的 macOS 上;Cocos 3.8 发布 iOS 至少要一台 Mac 和一个 Apple 开发者账号。(官方文档,见文末。)
- **要做的事(估计):**用 Apple 的工具链交叉编译 libvpx 和核心(arm64,静态库);Unity 包加 iOS 静态库和 `__Internal` 的调用方式;Godot 要给 GDExtension 换成 iOS 能用的打包(静态 / xcframework,我没核对 godot-cpp 的 iOS 细节);Cocos 的原生插件加 iOS 的 CMake 配置。四件事各自要在 Mac 上跑通,再把现有的测试(`test_*.py`)搬到 Mac 上跑。
- **这里能不能做:不能。**写出来的构建脚本在这台电脑上没法运行,也就没法验证;我不想提交没验证过的构建代码。
- **价值:**如果游戏要上 iOS,这是**最重要**的缺口(Android 已经做完)。是不是真要上,取决于你。

### macOS

- 同样要 Mac + Xcode。用途只有两个:(a)团队有人在 Mac 上用 Unity / Godot / Cocos 编辑器;(b)出 macOS 的独立版。设计文档把它和 iOS 放在一起,"(后期)macOS、iOS"。
- 做法和 iOS 差不多(`.dylib` / `.bundle`,arm64 + x86_64)。**这里不能做、不能验证。**价值比 iOS 低,除非你们有 Mac 上的编辑器用户。

### Web:先把核心编成 WebAssembly(三个 Web 目标共用的前提)

- **做法:**用 Emscripten 把 libvpx + libwebm + 我们的核心编成 `.wasm`。libvpx 官方没有 Emscripten 目标,社区做法是 `emconfigure configure --target=generic-gnu`(纯 C,没有 SIMD),我们的 Windows 构建本来就是纯 C,已经和 ffmpeg 逐字节一致,所以结果应该一致(**还没试**)。
- **解码线程:**浏览器里的线程要 `SharedArrayBuffer`,而它要网页带跨源隔离的响应头,很多发布环境做不到。所以 Web 版应该**不用解码线程**,用核心已有的同步接口 `ac_decode_next`(无线程、无时钟),由绑定自己按时间取帧。核心不用改。
- **速度(估计,没测):**核心的 Windows 纯 C、单线程、640×360 实测过:彩色约 1.0 ms/帧,加 alpha 约 1.6 ms/帧(`docs/m0-conclusion.md`)。WASM 一般比原生慢一些,我估计 640×360 在几 ms/帧的量级,30 fps 够用,但**这是估计**,低端手机的浏览器上更慢。
- **需要下载:**Emscripten(`emsdk`:`git clone` + 它再下载 LLVM、binaryen 等)。**具体大小我现在不知道**,真要做时我会先查清文件名和大小再问你。Cocos 官方建议用 emsdk 3.1.41(他们说最新的 4.0.10 有兼容问题),我们自己的模块不一定要同一版,但和引擎的 wasm 同页面运行时要留意。
- **附带好处:**同一个 `.wasm` 还能让 M6 的预览页**脱离 exe 单独运行**(M6 当时选了本地服务而不是 WebAssembly,理由是不下载)。

### Web:Cocos Web(推荐的第一个 Web 目标)

- **事实:**Cocos 的原生插件机制(`cc_plugin.json`)的平台列表是 windows、android、google-play、mac、ios,**没有 web**,所以 Web 不能用我们现在的原生插件。但 Cocos 3.8 官方文档有一整套"自定义加载 wasm"(`wasm-asm-load`)和"用 Emscripten 编 wasm"(`wasm-asm-create`)的说明。
- **做法:**我们的脚本侧(`AlphaClipPlayer.ts`、`AlphaClipTexture.ts`、三个 effect)本来就是 TypeScript,Web 上也能跑;只要让 `alphaclipNative`(`AlphaClipNative.ts` 里定义的那张函数表)在 Web 上由 WASM 模块来实现,其余不用动。
- **要注意:**Cocos 官方说它**目前不支持在 iOS 原生平台上加载 wasm**(Web 上的 iOS Safari 是另一回事,没核对);这不影响我们(iOS 原生走原生插件,不走 wasm)。
- **这里能验证:**Cocos 的 `web-mobile` 构建不用另装东西,Chrome / Edge 能跑。**价值:**取决于你们有没有 Cocos 的 Web 发布(H5、小游戏)。

### Web:Unity WebGL

- Unity 官方文档:WebGL 的原生插件可以是 C/C++ 源码,或用 Emscripten 预编译成 `.a`,而且**必须用和 Unity 自带的同一版 Emscripten**;还要在 Unity 里装 WebGL 模块(这里没有,GB 级下载)。
- **工作量大、要两次下载(Unity 的模块 + Emscripten 的特定版本),我不推荐做**,除非你们明确要发 Unity 的 WebGL。

### Web:Godot Web

- Godot 官方的 Web 导出模板**不带 GDExtension**,要自己用 `dlink_enabled=yes` 编导出模板(要 Emscripten,还要编 Godot 引擎本身);论坛和 issue 里能看到 4.3 / 4.4 + 新版 Emscripten 的失败报告。这里也没有任何导出模板。
- **风险最高、工作量最大,我不推荐做。**

### 浏览器自带的解码(`<video>` / WebCodecs)

- **不作为主路径:**解码用哪个解码器、有没有硬解、结果是否与原生一致,都不由我们控制,违背设计的目标 4("软解为主,行为可预测")。
- **透明通道:**WebM 的 `native_alpha` 把 alpha 放在 `BlockAdditional` 里。W3C 的一个 issue 里提到 `VideoDecoder` 没有解 alpha 的办法(那是较早的规范草稿,我没核对现行规范);要自己解封装、把两路码流分别交给两个 `VideoDecoder` 再合并,**我没有找到有人这样做成功的证据**。
- **浏览器覆盖:**WebCodecs 在 Safari 16.4 – 18.x 是部分支持(只有视频),Safari 26.4 才进入"所有主流浏览器都支持"(Baseline);Firefox 桌面 130 起。VP9 在各浏览器的 `VideoDecoder` 上的行为我没找到可靠来源,要在运行时用 `isConfigSupported()` 确认。
- 想快速摸底可以在 Chrome 上做一个小实验(不下载),但我不建议把它当产品路线。

## 我的建议

1. **iOS / macOS:先不做,除非你有 Mac。**没有 Mac 就没法验证。如果游戏要上 iOS,这是最该补的平台,到时候需要一台 Mac(最好我能在上面直接跑,而不是在这里写了发过去)。
2. **Web:只做"WASM 核心 + Cocos Web"**,而且**只在你们真的有 Cocos Web 发布时**才做。它是三个 Web 目标里最便宜、唯一不用另装引擎模块的,而且 WASM 核心还会让预览页能脱离 exe。需要先下载 Emscripten。
3. **Unity WebGL、Godot Web、浏览器自带解码:不做**,理由见上。
4. **都不做也可以:**设计里这一项本来就是"按需",到这里 M10 就算评估完。

**我当时需要你回答的:**(a)游戏要不要上 iOS?有没有 Mac 可以用?(b)Cocos / Unity / Godot 有没有 Web 发布?(c)要不要为 Web 下载 Emscripten?你的选择见"你的决定"。

## 你的决定(2026-12-01)

我问你"M10 怎么做",给了三个选项(到此为止 / 做 WASM 核心 + Cocos Web / 有 Mac 先做 iOS),你选了**"到此为止"**:

- **评估就是 M10 的完成标准**(设计文档:"每个平台单独评估")。M10 到此定稿。
- **不做** iOS、macOS(没有 Mac)、任何 Web 目标(Cocos Web、Unity WebGL、Godot Web、浏览器自带解码)。
- 上面"没核对的"和各平台的"要做的事"只留在这里,**没有做,也不要当作做过**;以后要做,等你说,而且 Web 要下载 Emscripten、iOS / macOS 要有 Mac,到时候我先问。

## 没核对的(请别当事实)

- Emscripten 的下载大小;libvpx 用 `generic-gnu` 编成 wasm 后的实际体积、速度、是否与原生逐字节一致。
- Godot iOS 上 GDExtension 的具体打包方式;Cocos 3.8 在 Windows 上"完全不能出 iOS"这一句我是从旧版文档推出来的。
- 浏览器上 VP9 alpha 的任何行为;WebCodecs 现行规范里有没有解 alpha 的办法。
- WASM 版的速度(只有上面那个从纯 C 数字推的估计)。

## 来源

- [Unity:iOS 的构建要求](https://docs.unity3d.com/Manual/how-unity-builds-ios-applications.html)、[iOS 原生插件](https://docs.unity.com/en-us/engine/current/manual/platform-specific/iphone/ios-developing/plugins-for-ios/ios-native-plugin-automated-integration)
- [Godot:Exporting for iOS](https://docs.godotengine.org/en/stable/tutorials/export/exporting_for_ios.html)
- [Cocos Creator 3.8:搭建原生开发环境(Xcode)](https://docs.cocos.com/creator/3.8/manual/en/editor/publish/setup-native-development.html)、[原生插件](https://docs.cocos.com/creator/manual/en/advanced-topics/native-plugins/brief.html)
- [Cocos Creator 3.8:用 Emscripten 编 wasm](https://docs.cocos.com/creator/3.8/manual/en/advanced-topics/wasm-asm-create.html)、[自定义加载 wasm](https://docs.cocos.com/creator/3.8/manual/en/advanced-topics/wasm-asm-load.html)
- [Unity:WebGL 里用 Emscripten 的原生插件](https://docs.unity.com/en-us/engine/6000.3/manual/platform-specific/webgl/develop/native-plugins-with-emscripten)
- [Godot:导出 Web / GDExtension 的论坛讨论](https://forum.godotengine.org/t/gdextension-not-loading-in-web-export/81867)、[Godot 编译 Web](https://docs.godotengine.org/en/4.3/contributing/development/compiling/compiling_for_web.html)
- [WebCodecs 的浏览器支持(caniuse)](https://caniuse.com/webcodecs)、[WebCodecs 的 issue:解码没有 alpha](https://github.com/w3c/webcodecs/issues/200)、[VP9 WebCodecs 注册表](https://www.w3.org/TR/webcodecs-vp9-codec-registration/)
- [Emscripten:下载与安装](https://emscripten.org/docs/getting_started/downloads)、[libvpx 的 README(generic-gnu 目标)](https://chromium.googlesource.com/webm/libvpx/+/main/README)
