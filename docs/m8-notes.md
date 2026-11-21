# M8 笔记

M8:Godot 4 绑定(GDExtension,`VideoStreamPlayer` 可用)和着色器生成脚本的 Godot 后端。结论见 [m8-conclusion.md](m8-conclusion.md)。
改 `bindings/godot/`、`shaders/generate.py`,或者改两个着色器主源里生成脚本要读的部分之前,先读这一篇。

核心库(`core/`)在 M8 **没有改动**:ABI、`ac_info`、共享库都和 M7 一样,版本号仍是 `0.1.0-m7`。

## 代码布局(M8 新增和改动)

```
bindings/godot/
  CMakeLists.txt                 扩展库 = 绑定 + 核心(静态);着色器文本在构建时生成
  build_profile.json             godot-cpp 只生成 12 个引擎类(加上它们的父类)
  src/alphaclip_stream.*         AlphaClipStream(VideoStream)、AlphaClipStreamLoader(.webm 的加载器)
  src/alphaclip_playback.*       AlphaClipStreamPlayback(VideoStreamPlayback):一个 ac_player + 时钟
  src/alphaclip_texture.*        AlphaClipTexture(Texture2D):平面贴图、离屏视口、输出
  src/register_types.cpp         入口 alphaclip_godot_init
  scripts/build_godot_win64.sh、build_godot_android_arm64.sh
  third_party/godot-cpp          子模块,10.0.0-stable(507ed9d)
  project/                       Godot 工程
    addons/alphaclip/            插件本体:alphaclip.gdextension、bin/(git 忽略)、shaders/alphaclip_spatial.gdshader、README.md
    demo/                        demo.tscn + demo.gd、clips/(samples/m4、m7 里两个片子的拷贝)
    tests/                       m8_runner.gd(导出画面)、m8_behaviour.gd(行为)、smoke.gd
shaders/generate.py              生成脚本:主源 → Godot Shading Language(.gdshader 或 C++ 头文件)
shaders/*.frag.glsl              主源:采样器行加了 `// filter:` 标注;边缘主源的 Alpha() 改成带坐标参数
core/tests/test_godot.py         129 项
```

## 决定

### 1. 用 godot-cpp(用户确认下载)

设计 §9.2 写的就是 godot-cpp。本机没有,问过之后下载:`godotengine/godot-cpp` 的 `10.0.0-stable`(MIT),浅克隆只有约 1 MB,作为子模块放在
`bindings/godot/third_party/godot-cpp`。**godot-cpp 从 10.x 起不再跟 Godot 同号**:一个版本用 `api_version` 选目标引擎版本(4.3–4.7),
这里选 4.7(`GODOTCPP_API_VERSION`),`alphaclip.gdextension` 里 `compatibility_minimum = "4.7"`。按官方说明,面向旧版本构建的扩展能在新版本里用,
反过来不行;我只有 4.7.2 可测,所以没有往低里选。

`build_profile.json` 让 godot-cpp 只生成用到的类:完整生成是一千多个文件、编译几分钟,现在是一百来个、几秒钟,库也小(3.4 MB,其中核心和 libvpx 占大头)。

### 2. 先离屏画成一张预乘 RGBA 贴图,而不是把着色器挂在播放器节点上(偏离设计 §9.2)

设计写的是"把着色器挂在 CanvasItem 材质上"。实际做的和 Unity 绑定(M2 的同一个偏离)、预览页一样,是**两步**:

```
Y/U/V[/A] 平面贴图 ──[alphaclip_yuv_to_rgba]──▶ 输出(画面尺寸,预乘 RGBA)             没有边缘处理时
Y/U/V[/A] 平面贴图 ──[alphaclip_yuv_to_rgba]──▶ 中间目标 ──[alphaclip_edge]──▶ 输出    sidecar 要求边缘处理时
```

理由:

- `VideoStreamPlayer` 只认 `get_texture()` 返回的**一张**贴图;三四个平面加一堆参数没法通过它交给节点上的材质。
- 边缘处理要在整张画面上读 13 个 texel,必须是单独一遍;直接挂在节点上就得每个像素算 13 次 YUV → RGB。
- 直通色(非预乘)的片子被缩放时,先转成预乘再缩放才不会把透明处的颜色渗进边缘。
- 三个绑定走同样的两步,画面才能逐像素对得上(现在 Godot 和 Unity 的 M7 画面在同一块显卡上逐字节相同)。

代价:多一张 w×h×4 的贴图(开边缘处理时两张)和每个新帧一到两次全屏绘制;没有量过耗时。

离屏绘制用的是 `RenderingServer` 的视口,不是节点:`viewport_create` + `canvas_create` + 一个盖满的矩形 + 材质,更新模式 `VIEWPORT_UPDATE_ONCE`
(只在上传了新帧时重画)。这样在 Forward+、Mobile、Compatibility 三种渲染器下都能用(`RenderingDevice` 的做法在 Compatibility 下没有)。
`AlphaClipTexture` 是自己注册的 `Texture2D` 子类,`_get_rid()` 返回输出视口的贴图;它**拥有**全部图形对象,所以回放没了、贴图还被别人拿着时,它仍然有效(显示最后一帧)。

### 3. 输出是预乘的,使用者要设混合模式

和格式的约定一致(`One OneMinusSrcAlpha`)。Godot 的 2D 默认是直通 alpha 混合,所以 `VideoStreamPlayer` 上要放一个 `CanvasItemMaterial`,
Blend Mode = Premult Alpha(引擎自带,不用自定义着色器)。不设的后果就是测试里的对照:软边暗 19 级。没有做"输出直通色"的选项:
直通色贴图被双线性缩放时边缘会出问题,而且和其他绑定的输出就不一样了。

Godot 的 2D 管线直接在编码值(sRGB)上工作,相当于 Unity 的 Gamma 工程,所以两个着色器的 `uLinearOutput` 恒为 0。

### 4. 3D:单独一个手写的着色器

`addons/alphaclip/shaders/alphaclip_spatial.gdshader`(`unshaded, blend_premul_alpha`),读输出贴图。贴图**不能**加 `source_color`:
引擎会对预乘值做 sRGB → 线性,软边变暗。着色器自己换算,而且两类渲染器要的东西不一样:

- Forward+ / Mobile:`ALBEDO` 是线性值,在线性空间混合 → 除掉 alpha、转线性、乘回去(和 Unity Linear 工程里的做法一样)。
- Compatibility(`OUTPUT_IS_SRGB` 为真):`ALBEDO` 是**编码值**,引擎自己转线性,写出前再编码,混合发生在编码值上 → 原样交出去。
  这个渲染器的两次换算是两个不同的近似公式(`drivers/gles3/shaders/tonemap_inc.glsl`),不能互相抵消,暗的值会更暗:软边带符号均值约 −2 级。
  对任何贴图都一样,没有在着色器里去补偿它(那样就把引擎内部的公式写死在我们这边了)。

### 5. 着色器生成脚本(设计 §8.3),只做了 Godot 后端

`shaders/generate.py`:`godot --out-dir`(写 `.gdshader`)和 `godot-header --out`(写成 C++ 字符串常量)。扩展库在**构建时**生成头文件并编进去
(运行时用 `RenderingServer.shader_set_code`),仓库里没有生成物,所以不存在"手改了生成文件"或"忘了重新生成"。

它是逐行的文本变换,不重排也不改写算式:去掉 `#version` / `precision` / `in` / `out`,`main()` → `fragment()`,`vUv` → `UV`,`oColor` → `COLOR`,
`uniform sampler2D` 加上 `filter_*` 和 `repeat_disable`,前面加 `shader_type canvas_item; render_mode blend_disabled, unshaded;`
(这两个模式下 Godot 的 canvas 着色器把我们的输出原样写进目标,已对照引擎源码 `canvas.glsl` 确认)。uniform 的名字保持主源的(`uTexY` …)。

为此主源改了两处(都不改变算术;预览页仍然原样使用主源,`test_preview.py` 208 项通过,和 Unity 仍然逐字节相同):

- 每个采样器行尾加 `// filter: nearest|linear`。这是生成脚本读的,缺了会报错。
- 边缘主源的 `Alpha(dx, dy)` 改成 `Alpha(uv, dx, dy)`:Godot 的着色语言里,入口函数之外看不到 `UV` 这类内置量。

主源里有它不认识的写法时,生成脚本**拒绝**而不是猜(测试里有 5 种)。**Unity 后端没有做**:Unity 的两个着色器仍是手写的,靠 `test_preview.py` C 部分对齐。

### 6. 打不开的片子:返回一个"什么都不播"的回放,而不是 null

`_instantiate_playback` 返回 null 时引擎自己会再打一条 `Plugin returned null playback`,连"还没设文件"的流也会。所以总是返回一个回放对象:
打不开时它没有贴图、不会进入播放状态,原因打一条以 `AlphaClip: ` 开头的错误(带核心的 `ac_last_error` 文本),并留在 `stream.get_last_error()` 里。

## 行为(都有测试)

| | |
|---|---|
| 打开 | `VideoStreamPlayer.set_stream` 时就同步打开:引擎在那一刻取贴图并记下尺寸。整个文件用 `FileAccess` 读进内存,同一个流的多个回放共用这份字节 |
| sidecar | `stream.sidecar`(文本)优先;为空则读片子旁边的 `<名字>.acmeta.json`;都没有就是自动模式 |
| 解码线程 | 第一次 `play()` 才 `ac_start`。只是被赋了流的播放器(编辑器里的场景)不占线程 |
| 时钟 | `VideoStreamPlayer` 每帧给的 `delta × speed_scale` 的累加;`ac_acquire_frame(时钟)` 取到新帧就上传 |
| 片尾 | 最后一帧显示满它自己的时长,然后 `is_playing()` 变假(播放器发 `finished`),位置回到 0,画面留在最后一帧 |
| `stop()` | 不再播放,位置回 0,画面保留;下次 `play()` 从头开始 |
| 循环 | 两种:`stream.loop`(核心里无缝循环,pts 连续增长,位置在一遍之内)和播放器自己的 `loop`(播完重新 `play()`) |
| 暂停 | 播放器的 `paused`、场景树暂停都会停住时钟;解码线程在队列满时自己停 |
| 属性改动 | `loop`、`sidecar`、默认矩阵 / 范围 / 色度位置改动时发 `changed`,播放器会换一个新的回放 |
| 日志 | 错误统一以 `AlphaClip: ` 开头,带核心的文本 |

没有做的(设计 §9.4):全局实例上限和降级为静态首帧;音频。暂停时 seek 不会刷新画面(播放器暂停时不调用 `update`)。

## 测试方法(`core/tests/test_godot.py`)

- **A(16 项)** 生成脚本:Godot 文本逐条语句等于主源;uniform 和采样器过滤方式;5 种该拒绝的主源;命令行。不需要 Godot。
- **B** 画面:复用 `test_preview.py` 的作业表(Gamma 那一半,82 张),Godot 里的 `tests/m8_runner.gd` 把每个片子放进 `SubViewport` 里的
  `VideoStreamPlayer`(背景是 `ColorRect`),把输出、合成、边缘处理的中间结果导出成原始 RGBA;判定和预览页的 B 部分相同
  (CPU 参考 `reference.py`、M4 的真值判据和两个负向对照、放大、keyed、边缘处理)。解码帧和 `ac_info` 从 `alphaclip preview` 的服务取。
- **C** 和 Unity 的 Gamma 导出(`build/m7-unity/dump-gamma`)逐像素比。
- **D** 行为(`tests/m8_behaviour.gd`):上表各项、5 种坏输入 + 截断的片子 + 空流、300 次创建销毁、循环浸泡;以及 Godot 日志里除了坏输入该有的 6 条错误之外没有别的错误或警告。
- **E** 3D:正交相机 + 刚好铺满的四边形,对 M4 的真值(Forward+ / Mobile 按线性混合,Compatibility 按编码值混合),对照是把贴图当普通透明贴图用的 `StandardMaterial3D`。

**取到"第 N 帧"的办法:** `speed_scale = 0` 后 `play()` 再设 `stream_position`:时钟停在那个时刻,seek 之后核心交出的第一帧就是那一刻该显示的帧。

没有泄漏的依据:绑定里三个计数器(回放、核心播放器、贴图,`AlphaClipStream.get_live_counts()`)、渲染器的贴图内存、引擎自己的静态内存。
**核心里 malloc 的内存在 Godot 里没有单独量**(核心在 M1 / M2 用同样的调用序列查过)。

## 踩过的坑

- **GDExtension 里文件作用域不能有 Godot 类型的对象**(`RID`、`String`、`Ref<>` 里只有空 `Ref` 没事)。它们的构造函数要调用引擎接口,而这时库正在被加载、接口还没交过来:
  `LoadLibrary` 直接失败,错误 1114("DLL 初始化例程失败"),Godot 只报 `Can't open dynamic library`。用 Python 的 `ctypes.WinDLL` 加载同一个文件能复现。
  共享的着色器因此存成 `int64` 的 id(`RID::get_id` / `rid_from_int64`),加载器存成普通指针。
- godot-cpp 的 CMake 在 clang 下给所有使用者加 `-lstdc++`;llvm-mingw 只有 libc++。在我们的 CMakeLists 里把它的 `INTERFACE_LINK_OPTIONS` 清掉,自己给 `-static`。
- `build_profile.json` 里要有 `OS`:godot-cpp 自己的 `print_string.cpp` 用到它(10.0.0 的"必带"名单里没有)。
- godot-cpp 的 `String + "字面量"` 有歧义(`String` 和 `StringName` 两个重载):写成 `String("...")`。
- 没被编辑器打开过的工程没有 `.godot/extension_list.cfg`,直接运行不会加载扩展:先 `godot --headless --path <工程> --import` 一次(测试脚本会做)。
- `--headless` 用的是什么都不画的假渲染器,读回的贴图没有内容;画面测试必须开窗口。窗口最小化时 Godot 整个不渲染,所以也不能最小化。
- 没有父视口的 `RenderingServer` 视口排在根视口**之后**画,画面晚一帧。把输出视口设成根视口的子视口(`viewport_set_parent_viewport`),子视口先画;中间目标再设成输出视口的子视口。
- `queue_free()` 在一帧的处理结束时生效;从 `RenderingServer.frame_post_draw` 恢复的协程已经在那之后了,要再等**两**帧对象才真的没了(第一次跑计数对不上就是这个)。
- Godot 的着色语言里,自定义函数访问不到 `UV`、`COLOR` 等内置量;uniform 采样器可以。
- Mobile 渲染器的 3D 缓冲是 10 位的:接近黑色处和 CPU 模型最多差 7 级(0.5% 的值超过 2 级),平均 0.11;Forward+ 最多差 2。
- Git Bash 的 heredoc 里只要内容带单引号就可能整段解析失败(M7 记过一次,这次又踩了):带引号或转义的修改一律写成脚本文件再运行。
- Godot 会给脚本、着色器、`.gdextension` 和我们的 `.webm` 生成 `.uid` 文件,要一起提交;`project/.godot/` 是缓存,git 忽略。

## 没有测的,写进来免得被当成测过

导出的游戏(没有导出模板)、发布版的库、Android(只交叉编译)、Godot 4.7.2 以外的版本、HDR 2D 视口、渲染线程单独一条的模式、`load_threaded`、
在编辑器界面里手动操作、性能、1080p、真实素材、音频。详见结论。
