# Godot 绑定

AlphaClip 的 Godot 4 绑定:一个 GDExtension(godot-cpp),让引擎自带的 `VideoStreamPlayer` 播放带透明的 VP9 / WebM。
怎么在 Godot 工程里用,见 [project/addons/alphaclip/README.md](project/addons/alphaclip/README.md);设计决定和踩过的坑见 [docs/m8-notes.md](../../docs/m8-notes.md)。

```
bindings/godot/
  CMakeLists.txt            扩展库:绑定 + 核心(静态,libvpx 和 libwebm 在里面)
  build_profile.json        godot-cpp 只生成用到的那十几个引擎类
  src/                      alphaclip_{stream,playback,texture}.*、register_types.cpp
  scripts/                  build_godot_win64.sh、build_godot_android_arm64.sh
  third_party/godot-cpp     git 子模块,10.0.0-stable(按 Godot 4.7 的接口生成)
  project/                  Godot 工程:addons/alphaclip(插件本体)、demo(示例场景)、tests(测试脚本)
```

两个着色器(YUV → 预乘 RGBA、边缘处理)**不在这里**:它们在构建时由 `shaders/generate.py` 从 `shaders/*.frag.glsl` 生成,
以文本形式编进扩展库。`project/addons/alphaclip/shaders/alphaclip_spatial.gdshader`(3D 里用画面的着色器)是手写的。

## 构建

```bash
sh bindings/godot/scripts/build_godot_win64.sh                     # template_debug:编辑器和调试版导出加载的那份
sh bindings/godot/scripts/build_godot_win64.sh template_release    # 发布版导出用(编译过,没有加载过)
sh bindings/godot/scripts/build_godot_android_arm64.sh             # Android arm64:只编译,没有在设备上加载过
```

产物拷到 `project/addons/alphaclip/bin/`(git 忽略)。Godot 编辑器开着这个工程时库被锁住,先关掉。
新克隆的仓库要先 `git submodule update --init`(godot-cpp 约 1 MB,libvpx、libwebm 约 27 MB,下载前先问)。

## 运行示例

```bash
"E:/Tools/Godot_v4.7.2-stable_win64/Godot_v4.7.2-stable_win64.exe" --path bindings/godot/project          # 示例场景
"E:/Tools/Godot_v4.7.2-stable_win64/Godot_v4.7.2-stable_win64.exe" --path bindings/godot/project --editor # 在编辑器里打开
```

## 测试

```bash
python -I core/tests/test_godot.py --cli build/core-win64/bin/alphaclip.exe --workdir <dir> \
  --godot "E:/Tools/Godot_v4.7.2-stable_win64/Godot_v4.7.2-stable_win64.exe" --unity-gamma build/m7-unity/dump-gamma
# 129 项。换渲染器:--godot-arg=--rendering-method --godot-arg=mobile(或 gl_compatibility),
#                  --godot-arg=--rendering-driver --godot-arg=d3d12(或 opengl3),--godot-arg=--gpu-index --godot-arg=1
# 不给 --godot 只跑 A 部分(生成脚本,16 项)。--soak-seconds 120 把循环播放那一段拉长。
```

B–E 部分需要真的渲染,所以会弹出一个 320×180 的小窗口(Godot 的 `--headless` 什么都不画);窗口设了"不抢焦点"。
