# AlphaClip for Godot 4

带透明通道的 VP9 / WebM 视频,软件解码,用引擎自带的 `VideoStreamPlayer` 播放。("AlphaClip" 只是暂用名。)

状态:M8,只在 **Windows、Godot 4.7.2** 上验证过(见仓库的 `docs/m8-conclusion.md`)。没有音频。

## 安装

把整个 `addons/alphaclip` 文件夹放进你的工程的 `addons/` 下。`bin/` 里要有扩展库(由仓库里的
`bindings/godot/scripts/build_godot_win64.sh` 编译并拷进来,不随仓库提交):

```
addons/alphaclip/
  alphaclip.gdextension
  bin/libalphaclip_godot.windows.template_debug.x86_64.dll     编辑器和调试版导出用
  bin/libalphaclip_godot.windows.template_release.x86_64.dll   发布版导出用
  shaders/alphaclip_spatial.gdshader                           3D 用的着色器
```

GDExtension 不需要在"插件"面板里启用;编辑器扫描到 `alphaclip.gdextension` 就会加载。

## 最少的用法

1. 把 `clip.webm`(和同名的 `clip.acmeta.json`,如果有)放进工程。编辑器会把 `.webm` 识别成 `AlphaClipStream`。
2. 加一个 `VideoStreamPlayer`,把 `.webm` 拖到它的 `Stream` 上。
3. **给这个节点一个混合模式为 Premult Alpha 的材质**:Inspector → CanvasItem → Material → New CanvasItemMaterial → Blend Mode = Premult Alpha。
   画面是**预乘 alpha** 的;不设这一项,软边会有一圈暗边。
4. 播放(`autoplay`,或者 `play()`)。

用代码写是这样(`demo/demo.gd` 里有完整的例子):

```gdscript
var stream := load("res://clips/clip.webm") as AlphaClipStream
stream.loop = true                                   # 在解码器里无缝循环
var player := VideoStreamPlayer.new()
player.stream = stream
var material := CanvasItemMaterial.new()
material.blend_mode = CanvasItemMaterial.BLEND_MODE_PREMULT_ALPHA
player.material = material
add_child(player)
player.play()
```

## 透明是怎么来的

和其他引擎的绑定一样,由同名的 sidecar 文件 `clip.acmeta.json` 决定(格式见仓库的 `docs/m4-notes.md` 和 `docs/m7-notes.md`,
用仓库的 `alphaclip encode` / `alphaclip key` 生成):

| `alpha_mode` | 含义 |
|---|---|
| (没有 sidecar) | 文件带 alpha 流就按 `native_alpha`,否则不透明 |
| `native_alpha` | WebM 自带的 alpha 流 |
| `packed_right` / `packed_bottom` | alpha 作为灰度图拼在画面右边 / 下边 |
| `keyed` | 绿幕(或别的纯色幕布)视频,按 sidecar 里的参数边播边抠 |

sidecar 里的 `edge`(收缩、羽化、去噪)也会生效。

## 类

**`AlphaClipStream`**(继承 `VideoStream`,就是 `VideoStreamPlayer.stream` 要的那种资源)

| 属性 / 方法 | 说明 |
|---|---|
| `file` | `.webm` 的路径(`VideoStream` 自带的属性) |
| `loop` | 在解码器里无缝循环:片子永不结束,不发 `finished`。`VideoStreamPlayer` 自己的 `loop` 也能用,它是"播完再重新开始",衔接处会多停一帧左右 |
| `sidecar` | 直接给出 sidecar 的文本;留空就用片子旁边的 `.acmeta.json` |
| `default_matrix`、`default_full_range`、`chroma_siting` | sidecar 没写矩阵 / 范围时用的默认值(默认 BT.709、limited、色度左对齐);sidecar 写了就以 sidecar 为准 |
| `get_last_error()` | 片子打不开时的原因(同时会在输出里打一条以 `AlphaClip: ` 开头的错误);打不开的片子不会崩,只是什么都不播 |
| `AlphaClipStream.get_core_version()` | 解码核心的版本号 |

这些属性在**把流交给播放器之前**设好。之后再改,正在用这个流的播放器会换成一个新的回放:播放停下,要重新 `play()`。
`load()` 对同一个路径返回同一个资源对象,所以改它会影响所有用到它的播放器。

**`AlphaClipTexture`**(继承 `Texture2D`):`VideoStreamPlayer.get_video_texture()` 返回的就是它,**预乘的 RGBA,尺寸是画面尺寸**。
可以拿去给别的节点或材质用。`get_frame_pts()`(当前画面的时间,秒)、`get_frames_shown()`、`get_clip_info()`、`has_edge_pass()`。

## 在 3D 里用

把 `get_video_texture()` 交给一个用 `shaders/alphaclip_spatial.gdshader` 的 `ShaderMaterial`(参数名 `clip_texture`),挂在四边形上。
不要把它当普通的透明贴图塞进 `StandardMaterial3D` 的 albedo:那样软边会偏暗(贴图是预乘的)。

## 已知的限制

- 只有 Windows x86_64 的库;Android arm64 的库能编译出来,但没有在设备上加载过,`alphaclip.gdextension` 里也没有列它。
- 导出的游戏没有试过(本机没有装导出模板):`.webm` 和 `.acmeta.json` 是否被自动打进包、发布版的库能否加载,都没有验证。
- 没有音频。暂停时 seek,画面要到继续播放才更新。播完之后 `stream_position` 回到 0,画面停在最后一帧。
- 整个文件读进内存;每个播放中的片子占一个解码线程。打开了 HDR 2D 的视口没有试过。
- Compatibility 渲染器的 3D 里,软边会暗约 2 个灰度级(那个渲染器自己的近似换算,任何贴图都一样)。2D 没有这个问题。
