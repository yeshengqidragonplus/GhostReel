# Cocos Creator 绑定

AlphaClip 的 Cocos Creator 3.8 绑定:一个原生插件(把核心的 C 接口交给脚本)加一个 TypeScript 组件 `AlphaClipPlayer`,
在**原生平台**(Windows、Android)上播放带透明的 VP9 / WebM。编辑器里的预览和 Web 构建跑在浏览器里,没有原生核心,
组件会报"这里没有原生核心"(Web 是设计文档里的 M10)。设计决定、测试方法和踩过的坑见 [docs/m9-notes.md](../../docs/m9-notes.md)。

```
bindings/cocos/
  project/                         Cocos Creator 3.8.8 工程(示例 + 测试),绑定本身就放在它里面:
    assets/alphaclip/              ← 脚本侧:拷进你的工程的 assets/
      AlphaClipPlayer.ts             组件:打开、时钟、播放 / 暂停 / seek / 循环
      AlphaClipTexture.ts            平面贴图、一到两遍绘制、输出(预乘 RGBA 的 RenderTexture)
      AlphaClipNative.ts             原生对象 alphaclipNative 的类型和说明
      shaders/                       资源包 alphaclip-shaders:两个生成的 effect + 手写的 alphaclip-sprite.effect
    native/plugins/alphaclip/      ← 原生侧:拷进你的工程的 native/plugins/
      cc_plugin.json、src/alphaclip_cocos.cpp(JSB 胶水)、各平台的 *-config.cmake
      include/、*.dll / *.lib / *.so   构建产物,由 scripts/sync_native.sh 拷进来(git 忽略)
    assets/app/                    示例和测试:Boot.ts(场景里唯一的组件)、Demo.ts、TestRunner.ts、TestBehaviour.ts、Stage.ts
    assets/resources/clips/        示例用的两个片子(samples/m4、m7 的拷贝)
    assets/scenes/main.scene       由 scripts/make_scene.py 生成的空场景(只有一个挂 Boot 的节点)
  scripts/                         sync_native.sh、run_cocos_build.ps1、build_windows.ps1、build_android.ps1、
                                   check_types.ps1、make_scene.py、build-*.json(构建配置)
```

两个着色器(`alphaclip-yuv-to-rgba.effect`、`alphaclip-edge.effect`)是 `shaders/generate.py cocos` 从 `shaders/*.frag.glsl`
**生成**的;因为编辑器要把它们当资源导入(带 `.meta`),生成物提交在仓库里,`core/tests/test_cocos.py` 的 A 部分检查它们和生成脚本现在的输出一致。
不要手改,改主源后重新生成:

```bash
python -I shaders/generate.py cocos --out-dir bindings/cocos/project/assets/alphaclip/shaders
```

## 在自己的工程里用

1. 把 `project/assets/alphaclip/` 拷到你的工程的 `assets/` 下,把 `project/native/plugins/alphaclip/` 拷到 `native/plugins/` 下
   (先运行 `sync_native.sh`,让里面有核心库和头文件)。
2. 节点上加 `AlphaClipPlayer`;把 `.webm` 拖到 `Clip`、同名的 `.acmeta.json` 拖到 `Meta`(没有 sidecar 就空着);
   把显示它的 `Sprite` 拖到 `Target Sprite`。或者用代码:

```ts
const player = node.addComponent(AlphaClipPlayer);
player.targetSprite = sprite;
if (await player.open(clipAsset, metaAsset)) { player.play(); }   // 也可以传文件路径 / 字节 和 sidecar 文本
```

3. 构建原生平台。画面在 `player.texture` 里:一张画面尺寸的 `RenderTexture`,内容是**预乘 RGBA**。
   `Target Sprite` 会被自动设好(画面作 SpriteFrame,材质用 `alphaclip-sprite.effect`:混合 One / OneMinusSrcAlpha);
   自己画这张贴图时必须用预乘混合,否则软边有暗边。

事件(发在组件所在节点上):`alphaclip-ready`、`alphaclip-finished`、`alphaclip-error`(带错误文本)。错误日志以 `AlphaClip: ` 开头。

## 构建和运行(本机)

```bash
sh bindings/cocos/scripts/sync_native.sh                 # 核心库、导入库、头文件 → 原生插件(先构建核心:core/scripts/build_core_*.sh)
```

```powershell
powershell -File bindings/cocos/scripts/check_types.ps1                          # TypeScript 类型检查(编辑器构建只转译,不检查类型)
powershell -File bindings/cocos/scripts/run_cocos_build.ps1 -Platform windows    # 编辑器:导入资源、编译脚本和 effect、生成 VS 工程
powershell -File bindings/cocos/scripts/build_windows.ps1                        # MSVC → build\windows\proj\Debug\alphaclip-cocos.exe
powershell -File bindings/cocos/scripts/run_cocos_build.ps1 -Platform windows -Variant vulkan   # Vulkan 后端的同一个游戏
powershell -File bindings/cocos/scripts/build_windows.ps1 -Variant vulkan
powershell -File bindings/cocos/scripts/run_cocos_build.ps1 -Platform android    # 生成 Gradle 工程
powershell -File bindings/cocos/scripts/build_android.ps1 -Offline               # → alphaclip-cocos-debug.apk(不加 -Offline 可能下载依赖:先问)
```

直接运行 `alphaclip-cocos.exe` 就是示例场景;`--alphaclip-shot <文件.rgba>` 让它把画面写成文件后退出。

## 测试

```bash
python -I core/tests/test_cocos.py --cli build/core-win64/bin/alphaclip.exe --workdir <dir>      # 只有 A(生成脚本),不需要游戏
python -I core/tests/test_cocos.py --cli build/core-win64/bin/alphaclip.exe --workdir <dir> \
    --game bindings/cocos/project/build/windows/proj/Debug/alphaclip-cocos.exe --unity-gamma build/m7-unity/dump-gamma
```

在手机上跑同一套(Android 的 Debug APK;手机要解锁,测试会等;只写应用自己的目录,跑完删掉任务文件,`--uninstall` 卸载应用):

```bash
python -I core/tests/test_cocos.py --cli build/core-win64/bin/alphaclip.exe --workdir <dir> --device <adb 序列号> \
    --apk bindings/cocos/project/build/android/proj/build/alphaclip-cocos/outputs/apk/debug/alphaclip-cocos-debug.apk --uninstall --unity-gamma build/m7-unity/dump-gamma
python -I core/tests/test_cocos.py ... --game <exe 或 --device ...> --memory-cycles 3000 --memory-isolate --only M    # 进程内存:反复创建销毁,加两组对照
```

B(画面)、C(对 Unity)、D(行为)会启动游戏,开一个窗口。结果和没覆盖到的范围见 [docs/m9-conclusion.md](../../docs/m9-conclusion.md)。
