# AlphaClip(暂定名)— 跨引擎透明视频插件:需求与设计方案

- 状态:**草案 v0.2**(v0.1 于 2026-11-04;v0.2 于 2026-11-05 按 [M0 结论](../docs/m0-conclusion.md)修订,改动处都标了「M0」;M1 完成后又在 §7.2、§11、§13.1 补了「M1」标注,见 [M1 结论](../docs/m1-conclusion.md);M2 完成后在 §9.1、§11、§13 补了「M2」标注,见 [M2 结论](../docs/m2-conclusion.md);M3 完成后在 §3、§9.1、§11、§13 补了「M3」标注,见 [M3 结论](../docs/m3-conclusion.md);M4 完成后在 §6.3、§7.2、§8.2、§9.1、§11、§13.1 补了「M4」标注,见 [M4 结论](../docs/m4-conclusion.md);M5 完成后在 §3.3、§11、§13.1 补了「M5」标注,见 [M5 结论](../docs/m5-conclusion.md);M6 实现后在 §3.3、§8.3、§11、§13.1、附录 B 补了「M6」标注,见 [M6 结论](../docs/m6-conclusion.md);M7 实现后在 §3.3、§6.3、§8.2、§8.4、§11、§13.1、附录 B 补了「M7」标注,见 [M7 结论](../docs/m7-conclusion.md);M8 实现后在 §8.3、§9.2、§9.4、§11、附录 B、附录 C 加了 M8 标注,见 [M8 结论](../docs/m8-conclusion.md))
- 用途:作为新项目的起点文档。新项目里把本文件放进 `docs/`,让 Claude 先读它再动手。
- 开发节奏:**小步慢做,每个里程碑独立可验证、可随时暂停**(见第 11 节)。
- 范围:一套 C++ 核心 + Unity / Godot 4 / Cocos Creator 3.x 三个薄绑定 + 离线制作工具。

> 关于来源:本方案受一款商业手游里的视频插件(Leviathan)启发。我们只借鉴"用标准视频加透明数据、在 GPU 里还原透明"这一思路,
> **不复刻它的文件格式、代码和资源**。第 12 节说明了合规边界,附录 A 记录当时观察到的事实。

---

## 1. 背景与问题

游戏里的特效和演出常常需要"带透明的视频"(循环背景光效、建筑建造动画、活动出场演出等)。现有方案各有短板:

| 引擎 | 现状 | 短板 |
|---|---|---|
| Unity | 自带 `VideoPlayer` | Android 上黑屏、机型差异大(编码档次、解码器数量限制等);逐像素透明只文档化支持 ProRes 4444 和 WebM/VP8,Android 上官方建议转码并勾选 Keep Alpha 才稳定;VP9 不支持导入(Unity 6 文档,2026-11 核对) |
| Godot 4 | 自带 `VideoStreamPlayer` | 据我所知只支持 Theora(.ogv),没有 VP9/H.264,更没有透明 |
| Cocos Creator 3.x | 自带 `VideoPlayer` 组件 | 各平台走各自原生播放器,行为不一致,不支持透明 |

目标是**一套统一的格式、统一的解码、统一的渲染效果**,在三个引擎里表现一致,并且不依赖设备自带的硬件解码器。

## 2. 目标与非目标

### 2.1 目标

1. 播放带透明的短视频(典型 1~10 秒、循环或单次),三个引擎效果一致。
2. 使用标准、开放的视频编码(首选 VP9,WebM 容器),普通播放器也能打开原始画面。
3. 透明通道支持多种来源(第 5 节的四种模式),制作方可按素材选择。
4. 软解为主,行为可预测,不受机型硬解差异影响。
5. 有配套离线工具:编码、校验、预览、调参。
6. 每个引擎的接入代码尽量薄,核心逻辑只写一份。

### 2.2 非目标(v1 明确不做)

- 通用视频播放器、流媒体、直播、DRM、字幕、章节。
- H.264 / HEVC(专利和授权成本);AV1 作为后期可选项。
- 长视频(几分钟以上)和 4K。软解扛不住,且不是目标场景。
- 视频编辑、剪辑、特效合成。
- 首期不做 iOS、macOS、WebGL(放在里程碑后段,见第 11 节)。

## 3. 需求

### 3.1 功能需求(FR)

| 编号 | 需求 | 优先级 |
|---|---|---|
| FR-1 | 打开:从内存字节(`byte[]`/TextAsset)和文件路径两种来源 | P0 |
| FR-2 | 异步 Prepare,带回调:已就绪、播放结束、出错 | P0 |
| FR-3 | 播放控制:Play / Pause / Stop / Seek / Loop | P0 |
| FR-4 | 不透明视频播放(YUV→RGB) | P0 |
| FR-5 | 透明模式:`packed_right`、`packed_bottom`(并排拼接) | P0 |
| FR-6 | 透明模式:`native_alpha`(WebM 原生 alpha,yuva420p) | P1 |
| FR-7 | 透明模式:`keyed`(绿幕 + 参数/查找表抠图) | P2 |
| FR-8 | 边缘处理:收缩、羽化、去噪(可选后处理) | P2 |
| FR-9 | 输出预乘 alpha,便于直接叠加到 UI 和场景 | P0 |
| FR-10 | 多实例同时播放,有总数上限和降级策略 | P1 |
| FR-11 | 音频(可选):单独一个音轨解码并交给引擎音频系统 | P3 |
| FR-12 | 无缝循环(循环点不闪、不卡) | P1 |
| FR-13 | 引擎内资源导入:编辑器里直接拖入即可预览 | P1 |

### 3.2 非功能需求(NFR)

| 编号 | 需求 | 说明 |
|---|---|---|
| NFR-1 | 性能 | 解码 + 上传的耗时要有可测的预算。**初始目标待基线测量后确定**(M3 之后校准),先定义指标:解码 ms/帧、上传 ms/帧、主线程占用、掉帧率。**M3:** 已有第一份真机基线(Pixel 6a、640×360、30 fps 合成片、未固定核):解码线程 4.7 ms/帧(不透明)/ 6.3(alpha 片),主线程 `Present` 约 0.22 ms/Unity 帧(CPU 侧提交,GPU 侧未量),10 秒 300 帧丢 0;指标定义、数字和限制见 docs/m3-conclusion.md;目标值仍待 §13.2 的规格确定 |
| NFR-2 | 内存 | 帧队列长度可配置(默认 4);单实例常驻内存可查询 |
| NFR-3 | 包体 | 核心库(仅 libvpx + libwebm,arm64)目标 < 2 MB,待实测 |
| NFR-4 | 稳定性 | C 接口不抛异常,统一返回错误码;任何格式错误都不能崩溃 |
| NFR-5 | 线程安全 | 解码线程与主线程之间只通过有界队列通信 |
| NFR-6 | 可测试 | 解码结果可与 ffmpeg 参考输出逐帧对比 |
| NFR-7 | 合规 | 只用宽松许可的依赖(BSD / MIT / Apache);FFmpeg 仅在需要时动态链接 |
| NFR-8 | Android 兼容 | 原生库要满足 Google Play 对 16 KB 页大小的要求(要求细节在做 M3 时按官方最新文档核对)。**M3:** `libalphaclip.so` 与 APK 里的 5 个库 ELF LOAD 段都对齐 0x4000;AAB / Play Console 检查和 16 KB 页设备上的加载**没有做**(见 docs/m3-conclusion.md) |

### 3.3 工具需求

| 编号 | 需求 |
|---|---|
| TR-1 | 命令行 `alphaclip encode`:把素材编成 VP9 + 透明数据,输出标准文件 + 元数据 |
| TR-2 | 命令行 `alphaclip inspect`:打印编码、分辨率、帧率、透明模式、元数据版本 |
| TR-3 | 命令行 `alphaclip verify`:用核心库解码,与参考输出逐帧比对 |
| TR-4 | 本地预览页:拖入文件、切换背景色、调参数,所见即所得 |
| TR-5 | `keyed` 模式的参数/查找表生成器(P2,研究性质) |

> **M5(2026-11-06 实现,2026-11-10 定稿):** TR-1 到 TR-3 已在 `alphaclip.exe` 里实现(`encode` / `inspect` / `verify`,C++,见 `docs/m5-notes.md`)。与上面的需求的差异:① `encode` 调用**外部 ffmpeg**(libvpx-vp9;GPL,所以只当程序启动,不链接、不随包发行),输入是视频文件或 PNG 序列;
> ② 颜色默认**预乘**(`--straight` 保持原样,没有扩边);③ `encode` 写出之前先跑 `verify`;④ `verify` 除了"与参考输出逐帧比对"(对 ffmpeg 逐字节)还查时间戳、两路关键帧是否对齐、Cues、seek、alpha 合理性;没有做对源素材的 PSNR。
>
> **M6(2026-11-15 实现并定稿):** TR-4 做成了 `alphaclip preview [clip.webm]`(见 `docs/m6-notes.md`):exe 里起一个只监听 127.0.0.1 的小服务,用原生核心解码,
> 页面(WebGL2,嵌在 exe 里)按引擎的两步画出来。可以拖入文件、切换背景色和棋盘格、缩放、切 Gamma / Linear、改 sidecar 的字段并导出;
> "调参数"目前只有 sidecar 的字段和默认的矩阵 / 范围 / 色度位置,抠图和边缘参数要等 M7。与"本地预览页"的字面差异:页面离不开 exe(没有做 WebAssembly 核心)。
>
> **M7(2026-11-20 实现并定稿,质量指标部分达到):** TR-5 做成了 `alphaclip key <clip.webm>`(见 `docs/m7-notes.md`):从片子里量出幕布色和 floor / ceil / balance,写出 keyed 的 sidecar;
> `encode --mode keyed` 一步编码加测量。**与草案的差异:没有查找表文件**——你选了"运行时由参数生成",sidecar 里只有抠图参数,核心打开片子时自己建表。
> 预览页(TR-4)补上了抠图和边缘参数的滑块、从画面取色、"原始画面"。质量指标只达到一部分,见 M7 结论。

## 4. 总体架构

```
 制作端                                    运行端
┌──────────────────────┐   文件包    ┌────────────────────────────────────────────┐
│ alphaclip CLI        │ ─────────▶ │  引擎绑定 (Unity / Godot / Cocos)           │
│  encode/inspect/verify│            │   ├─ 播放组件 (控制、事件、资源加载)         │
│ 预览页 (WebGL)        │            │   ├─ 纹理上传 (Y/U/V[/A] 平面)              │
└──────────────────────┘            │   └─ 着色器 (YUV→RGB、透明还原、边缘)         │
                                    │            ▲                                │
                                    │            │ C ABI                          │
                                    │  C++ 核心 (alphaclip core)                  │
                                    │   ├─ 解封装 (webm_parser)                   │
                                    │   ├─ 解码线程 (libvpx → YUV[A] 帧)          │
                                    │   └─ 有界帧队列 + 时钟                       │
                                    └────────────────────────────────────────────┘
```

**分层原则**

1. 核心只做"字节进、YUV(A) 帧出",**不碰任何图形 API**。
2. 绑定只负责三件事:把字节交给核心、把平面数据传成纹理、用着色器画出来。
3. 着色器逻辑**写一份源,生成各引擎版本**(第 7 节),避免三套各自漂移。

## 5. 透明模式设计

| 模式 | 视频里放什么 | 透明数据在哪 | 优点 | 代价 |
|---|---|---|---|---|
| `opaque` | 普通画面 | 无 | 最简单 | 无透明 |
| `packed_right` / `packed_bottom` | 画面 + 灰度透明通道并排 | 同一个视频 | 一个文件,实现简单 | 有效分辨率减半或解码量加倍 |
| `native_alpha` | yuva420p | WebM 的附加块(BlockAdditional) | 全分辨率,透明精度最高 | 制作端需要真透明素材;**M0 已验证可行**(Windows 与 Pixel 6a 上与 ffmpeg 逐字节一致)。代价:每个实例要**两个解码器**(彩色、alpha 各一个),alpha 路额外约 +32%~+45%(Pixel 6a)/ +69%(Windows 纯 C)的解码时间;两路关键帧必须对齐 |
| `keyed` | 绿幕(或其他纯色)背景画面 | 一个小的参数/查找表文件 | 素材只需绿幕,不需要真透明 | 抠图质量依赖算法与调参;研究成本最高 |

> `keyed` 的思路来自对那款游戏的观察(附录 A):视频本体不带 alpha,另存参数加一张颜色查找表,运行时在着色器里还原颜色和透明。
> 这里只借鉴思路,算法和文件格式自行设计。

**选择建议**:有真透明素材 → `native_alpha`;只有绿幕素材 → `keyed`;最简单可用 → `packed_*`。

## 6. 文件与元数据设计(自研,v0.1)

### 6.1 原则

- **画面文件始终是标准 WebM**,任何播放器都能打开(此时看不到透明)。
- 透明相关参数放在**同名 sidecar 元数据**里,必要时再附加查找表图片。
- 元数据带版本号,核心库对未知版本拒绝加载并返回明确错误。
- 后期可选:把 WebM + 元数据 + 查找表打成一个单文件,方便资源包管理(P3)。

### 6.2 文件组成

```
clip.webm              标准 WebM (VP9)
clip.acmeta.json       元数据(必需,即使是 opaque 也带,方便统一流程)
clip.aclut.png         查找表(仅 keyed 模式)
```

### 6.3 元数据字段草案

```jsonc
{
  "schema": 1,
  "alpha_mode": "opaque | packed_right | packed_bottom | native_alpha | keyed",
  "premultiplied": true,            // 输出是否预乘(着色器按此处理)
  "color_range": "limited | full",  // YUV 取值范围
  "matrix": "bt601 | bt709",
  "content_size": [986, 572],       // 有效画面尺寸(packed 模式下和视频尺寸不同)
  "loop_hint": true,
  "edge": { "shrink": 0.0, "feather": 0.0, "denoise": 0.0 },
  "keyed": {                        // 仅 keyed 模式
    "lut": "clip.aclut.png",
    "lut_size": 32,
    "key_color": [0, 254, 0],
    "floor": 0.0, "ceil": 1.0, "gamma": 1.0
  }
}
```

字段名和含义在 M1 之后可能调整,**以核心库的 schema 校验为准**。

> **M4:** schema 1 已在核心里实现,字段表、默认值和每条规则见 `docs/m4-notes.md`。与上面草案的差异:① sidecar 可选(没有时是"auto":文件带 alpha 流就按 `native_alpha`,否则 `opaque`),工具(M5)总会写它;
> ② `premultiplied` 定义为"视频里的颜色**已经**乘过 alpha"(默认 `false`);③ `color_range` / `matrix` 没写时由绑定自己的设置决定,写了就优先;④ `alpha_mode: keyed` 和非零的 `edge` 返回 `AC_ERR_UNSUPPORTED`(M7),
> 其他不认识的键忽略、重复的键拒绝;⑤ packed 的 alpha 图存成**亮度**(和颜色用同一个 `color_range`),`content_size` 必须是偶数;⑥ `opaque` 不解码文件里的 alpha 流,`packed_*` 的文件带 alpha 流则拒绝。
>
> **M7:** `alpha_mode: keyed` 和 `edge` 已实现(schema 仍是 1),字段表和规则见 `docs/m7-notes.md`。与上面草案的差异:① **没有 `clip.aclut.png`**,`keyed.lut` 写了会被拒绝(`AC_ERR_UNSUPPORTED`),
> 表由核心按 `keyed` 的参数生成;② `keyed` 的字段是 `key_color`(必填)、`floor`、`ceil`(可到 4)、`gamma`、`balance`、`despill`,`lut_size` 只能是 32;③ keyed 必须同时写 `matrix` 和 `color_range`(幕布色是转换之后的颜色);
> ④ `edge` 的 `shrink + feather ≤ 2` 像素、`denoise ≤ 1`,超出返回 `AC_ERR_UNSUPPORTED`;`opaque` 上的 `edge` 被接受但不起作用。

## 7. 核心库设计(C++17,C ABI)

### 7.1 依赖

| 依赖 | 用途 | 许可 |
|---|---|---|
| libvpx | VP8/VP9 解码(自带 NEON 优化)。**M0:** `native_alpha` 要开两个解码器实例,alpha 流的 Y 平面就是全范围 0–255 的 alpha | BSD-3 + 专利授权 |
| libwebm | WebM 解封装。**M0:** 用事件回调式的 `webm_parser`,**不是** `mkvparser`(后者读不到 BlockAdditions);上游默认不编它,需直接编译其源码(CMake 选项 `ENABLE_WEBM_PARSER`) | BSD-3 |
| dav1d(可选,后期) | AV1 解码 | BSD-2 |
| FFmpeg(可选) | 仅当必须支持其他容器/编码时,动态链接 | LGPL(取决于构建选项) |

### 7.2 C 接口草案

```c
typedef struct ac_player ac_player;

typedef enum {
  AC_OK = 0, AC_AGAIN,           // AGAIN:当前没有新帧
  AC_ERR_IO, AC_ERR_FORMAT, AC_ERR_UNSUPPORTED,
  AC_ERR_DECODE, AC_ERR_STATE, AC_ERR_OOM
} ac_status;

typedef struct {
  int32_t width, height;         // 视频尺寸
  int32_t content_w, content_h;  // 有效画面尺寸
  int64_t duration_us;
  float   fps;
  int32_t has_alpha_plane;       // 是否有第 4 个 A 平面
} ac_info;

typedef struct {
  const uint8_t* plane[4];       // Y, U, V, A(可为空)
  int32_t stride[4];
  int32_t width, height;
  int64_t pts_us;
  uint32_t flags;
} ac_frame;

ac_status ac_open_memory(const uint8_t* data, size_t len, const char* meta_json,
                         ac_player** out);          // data 在播放器存活期间必须有效
ac_status ac_open_file(const char* path, const char* meta_json, ac_player** out);
ac_status ac_get_info(ac_player*, ac_info*);
ac_status ac_start(ac_player*);                      // 启动解码线程
ac_status ac_seek(ac_player*, int64_t pts_us);
ac_status ac_acquire_frame(ac_player*, int64_t clock_us, ac_frame* out);
ac_status ac_release_frame(ac_player*, ac_frame*);
const char* ac_last_error(ac_player*);
void ac_close(ac_player*);
```

> **M1:** 上面是 v0.1 的草案;实际接口以 `core/include/alphaclip.h` 为准。主要差异:新增 `ac_decode_next`(同步解码,工具和测试用)、
> `ac_set_queue_depth`、`ac_set_loop`、`ac_get_stats`(解码帧数、丢帧数、解码线程耗时等,即 NFR-1 的指标);状态码新增 `AC_END` 和 `AC_ERR_ARG`;
> `ac_info` 新增 `packet_count`、`loop_period_us`;`meta_json` 暂不支持(传非空返回 `AC_ERR_UNSUPPORTED`,M4 再做)。
> 完整的决定和理由见 `docs/m1-notes.md`。
>
> **M4:** `meta_json` 已实现(见 §6.3 的 M4 注):`NULL` 或 `""` = 无 sidecar,非法的返回 `AC_ERR_FORMAT`,核心不支持的返回 `AC_ERR_UNSUPPORTED`,sidecar 在读文件之前检查;
> `ac_info` 扩到 80 字节,在末尾追加 `alpha_mode`、`premultiplied`、`color_range`、`matrix`、`loop_hint`、`alpha_x`、`alpha_y`、`reserved`,`content_w/h` 是真值,`has_alpha_plane` 仅在 `native_alpha` 为 1;
> `ac_frame` 不变(packed 模式下仍是整个编码帧,裁剪是着色器的事)。决定见 `docs/m4-notes.md`。

### 7.3 线程与时钟

- 一个解码线程:解封装 → 解码 → 写入有界环形队列(默认 4 帧)。
- 主线程每帧调用 `ac_acquire_frame(clock)`:取出 `pts <= clock` 的最新一帧,更早的直接丢弃。
- 时钟由绑定提供(默认用引擎的游戏时间;有音频时以音频为主时钟,P3)。
- 循环:到达末尾后 `seek(0)` 并给后续帧加上 `pts` 偏移,保证时钟连续。
- **M0:** `native_alpha` 里,同一个数据包的彩色数据和 BlockAdditional(BlockAddID 1)分别交给两个解码器。
  seek 只能落在 Cues 指向的、**两路都是关键帧**的位置(从非关键帧起解码会返回错误,不会崩溃)。
  `webm_parser` 是流式解析器,容器层 seek 要自己维护 Cues 表,并在跳转后调用 `WebmParser::DidSeek()`。
- **M0:** 码流里的色彩空间和范围信息是"未指定",`matrix` / `color_range` 必须来自 sidecar 元数据,不能依赖码流。

### 7.4 错误处理

- 所有函数返回 `ac_status`,不抛异常;`ac_last_error` 给出人能读的原因。
- 对非法输入(损坏的 WebM、超大分辨率、元数据不合法)一律返回错误,**不允许崩溃**(后期加模糊测试)。

## 8. 渲染设计

### 8.1 纹理

- Y、U、V(以及可选的 A)各一张单通道 8 位纹理(`R8`)。U、V 为半分辨率。
- 纹理必须是**非 sRGB**,否则颜色会被错误地转换。

### 8.2 着色器职责

1. YUV → RGB(按元数据的 `matrix` 与 `color_range`)。
2. 透明还原:`packed_*` 读另一半画面的灰度;`native_alpha` 读 A 平面;`keyed` 读查找表。
3. 输出预乘 alpha(混合模式为 `One OneMinusSrcAlpha`)。
4. 可选边缘后处理(收缩、羽化、去噪),放在单独一遍里,默认关闭。

> **M4:** 第 1–3 项做在一个着色器里(Unity 手写版本)。输出是**预乘 RGBA**;Gamma 项目里直通色乘 alpha、预乘色原样输出并限制在 ≤ alpha,Linear 项目里在线性值上预乘(预乘色先除掉 alpha 再转线性再乘回去),
> 在线性帧缓冲里混合。packed 的 alpha 读另一半画面的**亮度**(同一个 `color_range`),`native_alpha` 读 A 平面(全范围);packed 下色度查找被限制在画面自己的色度样本内,否则灰色 alpha 图会渗进颜色边缘。
> 第 4 项和 `keyed` 还没有(M7)。细节见 `docs/m4-notes.md`。
>
> **M7:** 第 4 项做成了单独的一遍(主源 `shaders/alphaclip_edge.frag.glsl`,Unity 的 `Edge.shader`):只改 alpha、只降不升,读 13 个 texel(腐蚀 0 / 1 / 2 像素的加权混合,权重由核心从 `shrink`、`feather` 算好;
> `denoise` 是"先腐蚀再长回来")。开了它时第一遍把编码值画进一张非 sRGB 的中间目标,由这一遍做 Linear 的转换。`keyed` 在第一遍里读查找表(结果当作已预乘的颜色走原来的路径)。细节见 `docs/m7-notes.md`。

### 8.3 一份源,多端生成

- 主源用 GLSL ES 3.0 写,放在 `shaders/`。
- 用一个小生成脚本产出:Unity ShaderLab(HLSL)、Godot Shading Language、Cocos `.effect`、预览页的 WebGL 版本。
- 每个引擎里都有"渲染一张固定测试图并和参考图比对"的黄金图测试(第 10 节),防止漂移。

> **M6:** 主源已经有了:`shaders/alphaclip_yuv_to_rgba.frag.glsl`(第 8.2 节的第 1–3 项),预览页原样使用它(WebGL2 就是 GLSL ES 3.0,不需要生成)。
> **生成脚本还没有做**,Unity 的 `YuvToRgb.shader` 仍是 M4 手写的那份;两份现在靠测试对齐:`core/tests/test_preview.py` 把预览页画的和 Unity 画的逐像素比,
> 同一块显卡上着色器输出逐字节相同。生成脚本留到做 Godot / Cocos 之前。
>
> **M8:** 生成脚本有了:`shaders/generate.py`,目前**只有 Godot 后端**(主源 → Godot Shading Language;逐行的文本变换,不重排算式,遇到不认识的写法就拒绝)。
> Godot 的扩展库在构建时生成着色器文本并编进库里,仓库里没有生成物。为此主源的每个采样器行加了 `// filter:` 标注,边缘主源的辅助函数改成带坐标参数(算术不变,
> 预览页和 Unity 的逐字节比较重新跑过)。**Unity 和 Cocos 的后端还没有**:Unity 的两个着色器仍是手写的,靠 `test_preview.py` 对齐。见 `docs/m8-notes.md`。
>
> **M9(2026-11-25 实现,2026-12-01 定稿):** 生成脚本有了 **Cocos 后端**(`generate.py cocos`,产出两个 `.effect`)。和 Godot 不同,生成物**提交在仓库里**(`bindings/cocos/project/assets/alphaclip/shaders`):编辑器要把 effect 当资源导入,测试检查它们和生成脚本的输出一致。
> 片元程序仍是主源的文本,有几处是 effect 编译器强制的:uniform 进一个没有隐含填充的块、vec3 用 vec4 承载、入口是返回颜色的 `frag()`、`textureLod` 写成引擎的包装 `fragTextureLod`(唯一一处语句和主源不同,只差这个名字);过滤方式由绑定设在贴图上。主源没有改。**Unity 后端仍然没有。**见 `docs/m9-notes.md`。

### 8.4 `keyed` 模式的查找表采样

- 查找表是 32×32×32 的 3D 表,排成 1024×32 的横条图。
- 2D 横条采样需要手动做三线性:先在两个相邻切片内做双线性,再在切片间插值。
- 注意:**Unity 项目若使用 Linear 色彩空间**,需要在着色器里补上 sRGB/线性转换,否则抠边颜色会偏(已列入风险)。

> **M7:** 按上面做了:表是 1024×32 的 RGBA8(非 sRGB、双线性、无 mipmap),texel `(b·32 + r, g)`;切片内靠硬件双线性(在 texel 中心取样,不会串到相邻切片),两个相邻的蓝色切片在着色器里插值。
> 表里存的是**预乘色 + alpha**,由核心生成(`ac_get_lut`),不是文件。Linear 下沿用 M4 的"除掉 alpha → 转线性 → 乘回去"。浏览器和 Unity 的输出对 CPU 参考最大差 1 级,同一块显卡上两者逐字节相同。

## 9. 引擎绑定设计

> 下面各引擎的具体 API 名称,在实现阶段必须按**对应版本的官方文档**核对,本文只定结构。

### 9.1 Unity

- 形态:UPM 包 `com.<你的域名>.alphaclip`。
- 结构:
  - `Runtime/`:`AlphaClipPlayer`(MonoBehaviour,控制与事件)、`AlphaClipGraphic`(UGUI)、`AlphaClipRenderer`(世界空间)。
  - `Plugins/`:`Android/arm64-v8a/libalphaclip.so`、`Windows/x86_64/alphaclip.dll`、(后期)macOS、iOS。
  - `Shaders/`:生成的 ShaderLab。
  - `Editor/`:导入器(`.webm` + `.acmeta.json` 识别为一个资源)、预览 Inspector。
- 数据来源:
  - 内存:`TextAsset.bytes` / `byte[]`(固定内存地址传给核心)。这也是那款游戏的做法:视频存成 TextAsset 随 AssetBundle 下发。
  - 文件:`StreamingAssets` 在 Android 上位于 APK 内,不能直接当文件路径用,需要先读出字节或拷到可读目录。
- 纹理上传:
  - v1:`Texture2D.LoadRawTextureData(IntPtr, size)` + `Apply(false)`,实现最简单。
  - v2(优化):原生渲染插件 + `GL.IssuePluginEvent`,在渲染线程用 `glTexSubImage2D` / Vulkan 暂存缓冲上传,减少主线程停顿。

> **M2:** 实际做出来的包是 `com.alphaclip.video`(`AlphaClipPlayer`、`AlphaClipRendererBinder`;`AlphaClipGraphic` / `AlphaClipRenderer` 没做,
> 任何材质、RawImage 或相机直接用 `Output` 这张 `RenderTexture` 即可)。纹理上传用的是上面的 v1。**与上面的结构不同的一点:** 组件不让每个渲染器自己画三个平面,
> 而是把 Y/U/V 用着色器 `Graphics.Blit` 到一张 RGBA 的 `RenderTexture`,代价是多一张 w×h×4 字节的贴图和每个新帧一次全屏绘制,好处是不依赖具体渲染管线和 UI 着色器、
> 以后 alpha(预乘)可以直接写进它的 alpha 通道;M3 的基线若显示这一遍成问题再改。时钟是 `Time.unscaledTimeAsDouble`,从 `Play()` / `Seek()` 之后的下一次 `Update` 起算。
> 着色器是手写的 Unity 版本,单一主源加生成脚本(§8.3)还没有做。完整的决定见 `docs/m2-notes.md`。
>
> **M3:** Android 上 StreamingAssets 在 APK 里,组件用 `UnityWebRequest` 读出字节再 `Open(byte[])`(来源含 `://` 时自动走,`OpenUriAsync` / `OpenStreamingAssetsAsync`),整个文件进内存;
> 包因此依赖 `com.unity.modules.unitywebrequest`。上面"多一张贴图、每个新帧一次全屏绘制"在 Pixel 6a、640×360 下实测不成问题(上传 0.23 ms + 绘制提交 0.13 ms/张画面,CPU 侧),所以没有改;1080p 没有量。
> 基线用的是"没固定核"的应用内基准,和 M1 固定核的表不是同一个实验。决定和方法见 `docs/m3-notes.md`。
>
> **M4:** `Output` 现在是**预乘 RGBA**,尺寸是画面尺寸(packed 下比编码帧小)。sidecar 的来源有四种:显式文本、同名 `.acmeta.json` 文件(`OpenFile`)、`TextAsset`(组件的 `MetaAsset`)、
> 同位置的 URI(`OpenUriAsync`,Android 的 APK 里同样适用,没有就当没有);sidecar 里的矩阵和范围优先于组件设置。新增两个预乘混合的着色器(场景用 `AlphaClip/UnlitPremultiplied`、UGUI 用 `AlphaClip/UIPremultiplied`)
> 和 `AlphaClipMaterials`;**没有做 UI 绑定组件**(`RawImage` 的用法写在 README 里)。决定见 `docs/m4-notes.md`。

### 9.2 Godot 4

- 形态:GDExtension(`godot-cpp`),注意 `godot-cpp` 版本需与引擎小版本匹配。
- 类:`AlphaClipStream : VideoStream`、`AlphaClipStreamPlayback : VideoStreamPlayback`,这样可以直接用现成的 `VideoStreamPlayer` 节点。
- 纹理:用 `ImageTexture` / `RenderingServer` 更新平面纹理;着色器用 Godot Shading Language。
- 透明合成:把着色器挂在 `CanvasItem` 材质上;3D 场景另做 `ShaderMaterial` 版本。

> **M8:** 做出来的是 `bindings/godot`:GDExtension(godot-cpp 10.0.0-stable;它从 10.x 起不再和 Godot 同号,用 `api_version` 选引擎版本,这里按 4.7 构建),
> 类是 `AlphaClipStream`(`VideoStream`,`.webm` 直接加载成它)、`AlphaClipStreamPlayback`、`AlphaClipTexture`,引擎自带的 `VideoStreamPlayer` 可以直接播。
> **与上面的结构不同的一点:** 没有把着色器挂在播放器节点的材质上,而是和 Unity 绑定(M2)一样分两步:先用 `RenderingServer` 的离屏视口把平面画成一张**预乘 RGBA** 贴图
> (sidecar 要求边缘处理时再过第二遍),`VideoStreamPlayer` 拿到的就是这张贴图;使用者要给节点设一个混合模式为 Premult Alpha 的 `CanvasItemMaterial`。
> 理由:播放器只认一张贴图;边缘处理必须是单独一遍;缩放直通色素材时不渗色;三端画面可以逐像素对齐(同一块显卡上 M7 的画面和 Unity 逐字节相同)。
> 3D 用手写的 `addons/alphaclip/shaders/alphaclip_spatial.gdshader`。只在 Windows、Godot 4.7.2 上用官方编辑器程序直接运行工程验证过;
> 导出的游戏、Android、性能、音频没有做。见 `docs/m8-notes.md` 和 `docs/m8-conclusion.md`。

### 9.3 Cocos Creator 3.x

- 原生平台:原生引擎扩展(C++ + JSB 绑定),TypeScript 组件 `AlphaClipPlayer`。
- 纹理:通过引擎提供的纹理更新接口上传平面数据;材质用自定义 `.effect`。
- Web 平台:**不走原生库**,单独做一个 TypeScript 实现(浏览器自带 WebCodecs 或 WASM 版 libvpx),放在后期里程碑,先不承诺。

> **M10(2026-12-01,只评估、没有做):** Cocos 的原生插件机制没有 web 平台;Cocos 3.8 官方文档有"自定义加载 wasm"的做法,所以 Web 上可行的路是"把核心编成 WebAssembly,在 `alphaclipNative` 这个脚本对象(`AlphaClipNative.ts` 里定义的那张函数表)后面换成 WASM 实现"(同步解码接口 `ac_decode_next`,不用线程),脚本侧和 effect 不用动;浏览器自带的 WebCodecs 不作主路径。要做需要先下载 Emscripten。见 `docs/m10-assessment.md`;用户选了不做。

> **M9(2026-11-25 实现,2026-12-01 定稿):** 做出来的是 `bindings/cocos/project` 里的两部分:原生插件 `native/plugins/alphaclip`(引擎的原生插件机制,`cc_plugin.json`;JSB 胶水由游戏工程自己的编译器编,核心是带 C 接口的**预编译共享库**,和 Unity 包里的是同一个二进制)和脚本 `assets/alphaclip`(`AlphaClipPlayer` 等)。
> **与上面的结构不同的一点**(和 M2、M8 相同的偏离):不是把自定义 effect 直接挂在显示它的渲染组件上,而是先离屏画成一张**预乘 RGBA** 的 `RenderTexture`(sidecar 要求边缘处理时两遍),精灵用手写的预乘混合 effect 显示它。平面数据每帧由胶水拷进脚本的 `Uint8Array`,再用 `Texture2D.uploadData` 上传。
> 在 Windows 原生构建上验证过(GLES3 和 Vulkan 两个后端,`test_cocos.py` 109 项;Vulkan 和 Unity 在同一块显卡上,M7 的画面逐字节相同)。**Android:Pixel 6a(GLES3,Mali-G78)上跑了同一套 109 项(2026-12-01),通过;**每打开一个片子进程内存会留下一截:Vulkan 上约 0.4 MB(要同时有"新建的 RenderTexture"和"相机往里画",复用 RenderTexture 就没有,用引擎自己的对照验证过),手机的 GLES3 上每次只有 5–8 KB 且和是否复用无关;没有修,"按尺寸复用 RenderTexture"用户选了先不做(2026-12-01),等 Android 上启用 Vulkan 或真实使用里反复打开关闭很多时再做。16 KB 页只要求我们自己写的库(`libalphaclip.so` 是 0x4000);引擎自己的库(`libcocos.so`)不归我们管(用户 2026-12-01 的决定)。只在原生构建里能用,编辑器预览和 Web 不行。见 `docs/m9-notes.md` 和 `docs/m9-conclusion.md`。

### 9.4 绑定层共同行为

| 行为 | 约定 |
|---|---|
| 生命周期 | 组件销毁时必须 `ac_close`;热重载/切场景不泄漏线程 |
| 并发上限 | 全局最多 N 个实例(可配置),超出时返回错误或降级为静态首帧 |
| 暂停 | 应用切后台时暂停解码线程,回到前台后恢复 |
| 日志 | 统一前缀,错误带 `ac_last_error` 的文本 |

> **M3 对这张表的状态(Unity 绑定):** 生命周期(销毁 ⇒ `ac_close`)已在 Unity 编辑器和 Pixel 6a 上跑通(含加载 StreamingAssets 期间销毁物体);
> "进后台暂停"目前只靠"队列满了解码线程自己停",没有单独实现,也没有在设备上验证;并发上限与降级为静态首帧(FR-10)没做;日志:Unity 绑定的错误日志统一带 `AlphaClipPlayer: ` 前缀、文本含核心的 `ac_last_error`,跨引擎的统一前缀等有第二个绑定时再定。见 `docs/m3-conclusion.md`。
>
> **M8 对这张表的状态(Godot 绑定):** 生命周期:回放销毁 ⇒ `ac_close`,300 次创建销毁之后回放、核心播放器、贴图的计数都归零;暂停:`VideoStreamPlayer` 的暂停和场景树暂停
> 都会停住时钟(测过),"应用切后台"没有单独验证;并发上限没做;日志:错误以 `AlphaClip: ` 开头并带 `ac_last_error` 的文本(Unity 绑定的前缀是 `AlphaClipPlayer: `,两边还没有统一)。
>
> **M9 对这张表的状态(Cocos 绑定):** 生命周期:组件销毁 ⇒ `ac_close`,300 次创建销毁之后播放器、核心片子、贴图对象的计数都归零(但进程内存每次留下一截,见 §9.3 的说明);脚本引擎关闭时胶水关掉所有还开着的片子;暂停:组件的 `pause()` 和 `director.pause()` 都会停住时钟(测过),"应用切后台"没有验证;并发上限没做;日志:错误以 `AlphaClip: ` 开头并带核心的文本(和 Godot 绑定一致)。

## 10. 测试与质量

| 类别 | 做法 |
|---|---|
| 解码正确性 | 同一段视频,核心库输出的 YUV 与 ffmpeg 参考输出逐帧比较(MD5 / PSNR) |
| 着色器黄金图 | 每个引擎渲染固定测试画面,与参考图比对(允许小容差) |
| 透明质量 | 用已知真值(带 alpha 的渲染)合成绿幕,再抠回,计算 alpha 误差 |
| 性能基线 | 解码 ms/帧、上传 ms/帧、主线程占用、内存;在 Pixel 6a 上先测,后续补低端机。**M3:** 第一份应用内基线已有(未固定核、640×360、CPU 侧提交时间,见 `docs/m3-conclusion.md`);固定核、低端机、1080p、并发、GPU 侧耗时未测 |
| 稳定性 | 循环播放 1 小时浸泡;反复创建销毁 1000 次;损坏文件模糊测试 |
| 测试素材 | **只用自己生成的测试片**,不使用任何第三方游戏的素材 |

## 11. 里程碑(小步慢做)

每一步都应该**能独立验证、做完就能停**。没有硬性时间表。

| 阶段 | 内容 | 完成标准 |
|---|---|---|
| **M0 工具链** ✅ | 装好 CMake、Ninja、Windows 编译器、对应版本的 Android NDK;拉取 libvpx、libwebm;验证 libvpx 读 WebM alpha 的可行性 | 能编译出 Windows 和 Android arm64 的空库;alpha 可行性有结论。**已完成(2026-11-05),结论见 `docs/m0-conclusion.md`** |
| **M1 核心解码** ✅ | 核心库 + 命令行小工具:WebM → 逐帧输出 YUV(PNG 推到 M4,需要 sidecar 里的矩阵和范围)。含 seek 和循环的时钟逻辑(打开时建完整包索引,seek 不依赖 Cues) | 与 ffmpeg 参考输出逐帧一致(alpha 的参考输出要用 `-c:v libvpx-vp9`)。**已完成(2026-11-05),结论见 `docs/m1-conclusion.md`** |
| **M2 Unity 编辑器原型** ✅ | Windows 编辑器里播放不透明视频(核心的 Windows 共享库 + Unity 包;内置管线和 URP) | 画面正确、能循环、不泄漏。**已完成(2026-11-05),结论见 `docs/m2-conclusion.md`**(2022.3.62f2 和 6000.3.2f1;HDRP、Windows 播放器构建未测) |
| **M3 Android 真机** ✅ | 同一套代码在 Pixel 6a 上播放;记录性能基线 | 真机播放正确,基线数据入库。**已完成(2026-11-06),结论见 `docs/m3-conclusion.md`**(Unity 2022.3.62f2 开发构建,Pixel 6a / Android 15;画面与 Windows 编辑器最大差 1,丢帧 0,基线未固定核;Unity 6 上的 Android、AAB / Play 16 KB 检查、16 KB 页设备、固定核基线未做) |
| **M4 透明(基础)** ✅ | `packed_right`/`packed_bottom` + `native_alpha`,预乘输出 | 在 UI 和场景里叠加无黑边。**已完成(2026-11-06),结论见 `docs/m4-conclusion.md`**(Windows 编辑器,2022.3.62f2,内置管线和 URP,Gamma 和 Linear,场景和 UI 两条路径,对精确真值带负向对照;Pixel 6a 上的 M4、Unity 6、HDRP、`keyed`、边缘后处理、"直通色 + 透明处填黑"的素材未做) |
| **M5 制作工具** ✅ | `encode` / `inspect` / `verify` 命令行 | 一条命令把素材变成可播放的包。**已完成(2026-11-06 实现并验证,2026-11-10 定稿),结论见 `docs/m5-conclusion.md`**(Windows;外部 ffmpeg 编码,颜色默认预乘;`test_authoring.py` 181 项、3600 例变异、工具生成的四个片子过了 M4 的 Unity 矩阵 151/151 × 2;Pixel 6a、Unity 6 / URP / HDRP 上用工具生成的片子、真实素材、1080p 和编码速度、消毒器运行、自带编码器、扩边未做) |
| **M6 预览页** ✅ | 本地 WebGL 预览,和 Unity 渲染对比 | 预览与引擎结果肉眼一致。**已完成(2026-11-15 实现、验证并定稿),结论见 `docs/m6-conclusion.md`**(Windows;`alphaclip preview`:exe 里的本地服务用原生核心解码,WebGL2 页面用着色器主源画;`test_preview.py` 177 项在 Chrome 156 / Edge 157 上通过;与 Unity 2022.3.62f2 内置管线在同一块显卡上着色器输出逐字节相同、合成最多差 1 级,Gamma 和 Linear;"肉眼一致"以这些数字、对比图和用户的定稿为准;其他浏览器、URP / UI 路径 / Unity 6 / 真机上的对比、真实素材、性能、着色器生成脚本未做) |
| **M7 边缘与 keyed** ✅ | 边缘后处理;绿幕 + 查找表抠图与生成器 | 质量指标达标,有对比图。**已完成(2026-11-20 实现、验证,并由用户按现状定稿:质量指标只达到一部分),结论见 `docs/m7-conclusion.md`**(Windows;keyed 的表由核心按 sidecar 的参数生成,没有表文件;`alphaclip key` 自动量参数;边缘处理是单独一遍;预览页和 Unity 2022.3.62f2 在同一块显卡上逐字节相同;**事先定的四条质量指标,四个合成样本片没有一个全部达到**:幕布干净、主体不穿、中性色和暖色主体的合成误差达到了,软边 alpha 误差和颜色杂的主体的软边偏硬没有达到,原因是逐像素抠图的固有歧义;真实绿幕素材、硬边、设备、Unity 6 / URP / UI 路径、耗时未做) |
| **M8 Godot** ✅ | GDExtension,`VideoStreamPlayer` 可用 | 示例场景里播放透明视频。**已完成(2026-11-20 实现、验证并定稿),结论见 `docs/m8-conclusion.md`**(Windows,官方 Godot 4.7.2 直接运行工程;`test_godot.py` 129 项在五种渲染配置上通过;同一块显卡上 M7 的画面与 Unity 逐字节相同、其余最多差 1 级;两个着色器由 `shaders/generate.py` 从主源生成;导出的游戏、Android、其他 Godot 版本、性能、音频未做;Compatibility 渲染器的 3D 软边暗约 2 级,没有达到 M4 的限值) |
| **M9 Cocos** ✅ | 原生扩展 + TS 组件 | 示例工程里播放透明视频。**已完成(2026-11-25 实现、验证,2026-12-01 由用户按现状定稿),结论见 `docs/m9-conclusion.md`**(Cocos Creator 3.8.8;Windows 原生构建上 `test_cocos.py` 109 项在 GLES3 和 Vulkan 两个后端通过,Vulkan 上与 Unity 同一块显卡、M7 的画面逐字节相同,示例场景有截图;**Pixel 6a(GLES3)上也跑了同一套 109 项(2026-12-01,最后一遍 109/109,和 Unity 最多差 2 级,正好是限值)**;每次打开片子留下进程内存:Vulkan 上约 0.4 MB(复用 RenderTexture 可以止住,用引擎自己的对照验证过,没有做进绑定;用户选了先不做),手机的 GLES3 上没有这个问题;16 KB 页只管我们自己的库,引擎库不归我们管;Android 上的 Vulkan、手机屏幕上的示例场景、Release 构建、3D、性能、实例上限、切后台未做,只记在结论里) |
| **M10 扩展平台** ✅ | iOS / macOS / Cocos Web / WebGL(按需) | 每个平台单独评估。**已完成(2026-12-01,只做了评估,用户选了"到此为止"),结论见 `docs/m10-assessment.md`**(没有写任何平台的代码、没有下载任何东西。iOS / macOS:三个引擎的官方文档都要求 Mac + Xcode,这台电脑没有,做不了也验证不了;Web:能在这台电脑上做的是"核心编成 WebAssembly + Cocos Web"(要先下载 Emscripten,没装),Unity WebGL 和 Godot Web 太重,浏览器自带解码不作主路径;以上都**没有做**) |
| **可选** | 音频、AV1、原生硬解通道(MediaCodec) | 按需求单独立项 |

## 12. 许可与合规

1. **不复刻**那款游戏的文件格式、代码、着色器或任何资源;本方案只借鉴公开可知的通用思路(绿幕抠图、查找表、并排拼接透明)。
2. 本机 `E:\MergeIsland\exported_videos\` 里是从那款游戏导出的第三方视频,**不要放进新项目仓库**,也不要当测试素材。测试素材自己生成。
3. 依赖只选宽松许可;若引入 FFmpeg,必须动态链接并按其许可要求附带声明。
4. VP9 / AV1 相对 H.264 / HEVC 的授权成本更低,但**法务结论不是我给的**,正式发布前请让公司法务确认。
5. 本项目自身的许可证由你决定(见第 13 节待定项)。

## 13. 风险与待定事项

### 13.1 风险

| 编号 | 风险 | 缓解 |
|---|---|---|
| R1 | 软解 VP9 在低端 Android 上吃不消 | M3 建立基线;限制分辨率和并发;后期加 MediaCodec 通道。**M0/M1 数据点:** Pixel 6a、640×360、单线程,核心库解码线程(彩色加 alpha,含平面拷贝)约 1.1–1.4 ms/帧(大核)、2.2–2.4(中核)、4.4–4.8(小核);alpha 片比不透明片多约 40%;同一类核上单帧耗时就有 ±25% 的抖动,基线必须固定核、多次重复、记录频率和温度;目标规格未定,不要外推(见 docs/m1-conclusion.md)。**M3 数据点:** 应用内、未固定核、同一台手机、640×360:解码线程 4.7 ms/帧(不透明)、6.3(alpha 片),比 M1 固定小核的数慢约 1.4 倍(推断是调度器放在了小核且频率较低,没有记录运行期间的核和频率);固定核基线还没做(见 docs/m3-conclusion.md) |
| R2 | ~~libvpx 读不到 WebM 原生 alpha,或行为不稳定~~ | **已关闭(M0,2026-11-05):** `native_alpha` 可行,见 `docs/m0-conclusion.md`。残留的关键帧对齐问题见 R10 |
| R3 | Unity Linear 色彩空间下抠边偏色 | 着色器里显式处理转换;黄金图覆盖两种色彩空间。**M2:** 不透明的 YUV→RGB 路径在 Gamma 和 Linear 工程下读回都与独立 CPU 参考最大差 1(着色器按 `QualitySettings.activeColorSpace` 自动处理);`keyed` 的抠边路径还没做。**M4:** 透明合成在 Gamma 和 Linear 下都对精确 RGBA 真值验证过(半透明边缘带符号均值在 ±0.15 个灰度级以内,三个负向对照 −19…+21 / −6…+14),Linear 下在线性空间预乘、在线性帧缓冲混合;"直通色、透明处填黑"的素材 M4 没测过。**M5:** 在 CPU 上量了(`docs/m5-notes.md`):柔边素材怎么存都干净;1.5 像素的硬边上,直通且透明处填黑的素材在放大 2× 后软边均值 −2.5 个灰度级(暗圈),预乘 +1.5(略偏亮,不变暗),直通且颜色延续到透明区域下面的最准(0.0);GPU 上的放大没量 |
| R4 | 三个引擎的纹理上传接口细节和版本差异 | 每个引擎只做薄层;API 名称实现时核对官方文档 |
| R5 | Android 16 KB 页大小等平台新要求 | M3 时按 Google 官方最新文档核对并用对应 NDK 构建。**M0:** NDK r30 默认 16 KB 对齐(已验证 ELF 段对齐);APK 内 zip 对齐和 Play 检查留到 M3;Unity 2022.3 需 ≥ 2022.3.56f1 且 Burst ≥ 1.8.21。**M3:** ELF 层已验证(`.so` 与 APK 里 Unity 自己的库都是 0x4000);zip 对齐只在压缩存放的开发 APK 上通过,AAB / Play Console 检查未做 |
| R6 | `keyed` 抠图质量上限不明 | 放在 M7,先用并排/原生 alpha 打通主链路。**M7:** 量了(合成样本,10–14 像素宽的柔边):幕布干净、主体不穿;中性色和暖色主体叠到背景上的误差小(软边带符号均值 ≤ 1.7 级);颜色杂的主体软边偏硬,叠白底暗 12–16 级;软边 alpha 的平均绝对误差 11–33 级。上限实验:按真值拟合的表合成偏差可到 ±1.3 以内,但软边 alpha 仍有 5–12 级——只看一个像素分不清"半透明的鲜艳色"和"不透明的暗色"。真实素材没有测。见 `docs/m7-conclusion.md` |
| R7 | 着色器多端生成产生漂移 | 黄金图测试 + 单一主源。**M6:** 现在有两份手写的实现(GLSL 主源给预览页,Unity 的 HLSL),还没有生成脚本,所以漂移的风险是真实存在的;挡住它的是 `test_preview.py` 的对比(同一块显卡上逐字节相同)——改任何一份都要两份一起改并重跑。另外量到:Linear 下不同显卡之间在接近黑色处本来就差 2–3 级(与实现无关),跨显卡的黄金图不能按最大差来判 |
| R8 | 多实例同时解码导致卡顿 | 全局并发上限与降级策略(FR-10) |
| R9 | WebM 无 Cues 时 seek 慢或失败 | 制作工具强制写入 Cues;`verify` 检查。**M1:** 核心打开时扫描整个文件建完整的包索引,seek 不依赖 Cues,此风险对核心不成立;Cues 仍有意义(其他播放器、以后从磁盘流式读取)。**M5:** `encode` 用的 ffmpeg 默认写 Cues,`verify` 检查它们存在、每个 Cue 的簇位置 / 时间 / 相对位置都对得上包、且指向两路都是关键帧的包,没有 Cues 算失败 |
| R10 | `native_alpha` 的彩色流与 alpha 流关键帧不对齐(如场景切换),seek 后 alpha 无法解码(M0 新增) | M5 的 `verify` 检查"每个 Cues 指向的块,两路都是关键帧";M0 样本是固定 GOP,错位情况未测。**M5:** `encode` 固定 GOP(`-g N -keyint_min N`)让两路关键帧在同样的位置;`verify` 做了上面的检查和"有的包只在一路是关键帧"的警告;用测试里手工拼的 WebM(颜色每 30 帧、alpha 每 20 帧一个关键帧)得到了真实样本:Cue 指向的包只在颜色流是关键帧 → `verify` FAIL,核心仍解码正确、seek 退回到两路都是关键帧的点(只有第 0 帧时就从头解码),与 ffmpeg 一致。编码器自己因场景切换插入关键帧的素材没有构造过 |

### 13.2 待你决定的事项

- [ ] 项目正式名称(目前 AlphaClip 只是占位)
- [ ] 项目许可证
- [ ] 你们的素材主要是"真透明"还是"绿幕"?(决定 `keyed` 的优先级。**M7:** 仍未答复;它和下一条一起决定 keyed 的几个改进想法——制作时自动选幕布色、两路并行解码等——值不值得做,见 `docs/m7-conclusion.md` 的"记下来的想法")
- [ ] 典型分辨率、帧率、同时播放数量的上限
- [ ] 是否需要音频
- [ ] 目标 Unity 的最低版本(M0 核对:本机有 2022.3.20f1c1、2022.3.62f2、6000.2.10f1、6000.3.2f1;2022.3 要 ≥ 2022.3.56f1 才支持 16 KB 页。**M2:** 2022.3.62f2 和 6000.3.2f1 上测试都通过;用户日常用 6000,M3 前决定以哪个为准,6000 要装 Android 模块并解决 URP 17 依赖包的管理。**M3:** 没有得到答复,M3 按默认在 2022.3.62f2 上做完;Unity 6 上的 Android 没验证,仍待决定)
- [ ] 是否确定只做 VP9,不做 H.264
- [ ] 首期平台:Android arm64 + Windows 编辑器,是否同意

---

## 附录 A:对那款游戏 Leviathan 的观察(事实 + 推断)

**事实(直接从安装包里看到的)**

- 视频存放在 AssetBundle 里,以 TextAsset 字节形式存放:54 个文件。
  - 40 个是 WebM(VP9),2 个是 IVF(VP9),12 个是 `_alpha` 私有格式的透明数据文件。
  - 画面多为 986×572(地图建筑演出)和整屏 UI 背景;帧率以 24 为主,少量 25 和 30。
- 随包有精简的 FFmpeg(Android arm64):avcodec、avformat、avutil。构建配置里关闭了 swscale、avfilter、swresample、avdevice 和命令行程序。
- 有 13 个着色器,命名里能看到 `YUV420P`、`Alpha_Right`、`Alpha_Bottom`、`AlphaPro`、`ChromaKey`、`3D` 变体,以及边缘滤波和一个带锐化参数的着色器。
- `_alpha` 文件由"参数 JSON + 一张 1024×32 的 PNG(32 级 RGBA 查找表)"组成。JSON 里有绿幕背景色、抠图阈值、alpha 上下限与伽马、边缘去噪/收缩/羽化等字段。

**推断(没有验证)**

- 视频本体是绿幕画面,透明数据由离线工具生成,运行时在着色器里按查找表还原。
- 不走 swscale,YUV 平面直接上传 GPU 转 RGB。
- 选择自带 FFmpeg 的原因可能是机型差异和透明合成需求。

**没法判断的**

- 抠图的实际质量(没解码播放过)、离线工具的形态、业务代码实现(在加密的程序集里,未触碰)。

## 附录 B:建议的新项目目录结构

```
alphaclip/
├─ docs/                     本文档与后续设计记录
├─ core/                     C++17 + CMake
│  ├─ include/alphaclip.h
│  ├─ src/
│  ├─ third_party/           libvpx、libwebm
│  └─ tests/
├─ shaders/                  GLSL ES 3.0 主源 + 生成脚本
├─ bindings/
│  ├─ unity/                 UPM 包
│  ├─ godot/                 GDExtension
│  └─ cocos/                 原生扩展 + TS 组件
├─ tools/
│  ├─ cli/                   alphaclip 命令行
│  └─ preview/               本地预览页
└─ samples/                  自己生成的测试片和示例工程
```

> **实际进展(2026-11-06,M3 之后):** 已建的有 `docs/`(M0–M3 的结论、笔记和 M3 的设备基准数据)、`core/{include,src,scripts,tests}`、`core/third_party/{libvpx,libwebm}`(git 子模块)、
> `core/spikes/`(M0 的一次性代码,不在上图里)、`tools/cli`、`bindings/unity/{package,TestProject,scripts}`、`samples/{m0,m1}`。**本文档本身仍在 `plans/`,没有移进 `docs/`**
> (CLAUDE.md 和各结论文档都按 `plans/` 引用它,要移的话要一起改链接)。还没建的有 `shaders/`、`bindings/{godot,cocos}`、`tools/preview`。构建产物在 `build/`(git 忽略)。
>
> **M9 之后(2026-12-01):** `bindings/cocos` 已建(`project` 是 Cocos Creator 工程,绑定在它的 `assets/alphaclip` 和 `native/plugins/alphaclip` 里;`scripts` 是构建脚本);`shaders/generate.py` 多了 Cocos 后端;`core/tests/test_cocos.py` 是测试;`docs/` 多了 M9 的笔记和结论(已定稿)。上图里的目录现在都有了。
>
> **M8 之后(2026-11-20):** `bindings/godot` 已建(`src`、`scripts`、Godot 工程 `project`、子模块 `third_party/godot-cpp`);`shaders/generate.py` 是着色器生成脚本(只有 Godot 后端);`core/tests/test_godot.py` 是它们的测试;`docs/` 多了 M8 的笔记和结论(已定稿)。还没建的只剩 `bindings/cocos`。
>
> **M7 之后(2026-11-20):** `shaders/` 里有两个主源(第一遍和边缘处理),`samples/` 多了 `m7`,`docs/` 多了 M7 的笔记和结论(已定稿);`core/tests/reference.py` 是测试共用的着色器 CPU 参考;`core/spikes/m7_keying/` 是两个一次性的实验脚本。
>
> **M6 之后(2026-11-15):** `shaders/`(只有着色器主源,没有生成脚本)和 `tools/preview/www`(预览页)已建;`docs/` 里现在有 M0–M6 的结论和 M1–M6 的笔记,`samples/` 多了 `m4`。还没建的只剩 `bindings/{godot,cocos}`。

## 附录 C:本机环境(2026-11-04 初稿,2026-11-05 按 M0 更新,2026-11-06 按 M3 更新,2026-11-25 按 M9 补充)

| 项 | 状态 |
|---|---|
| Unity | 已装,编辑器在 `D:\Program Files\Unity\Hub\Editor`:2022.3.20f1c1、2022.3.62f2(都自带 NDK r23b)、6000.2.10f1、6000.3.2f1(后两者没装 Android 模块;**M3:** 2022.3.62f2 的 Android 模块已装,用它构建并在真机上跑过 APK;你自己的 MergeX2 工程可能同时在一个 2022.3.62f2 编辑器里开着) |
| Cocos Creator | 3.8.8,`C:\ProgramData\cocos\editors\Creator\3.8.8` |
| Godot | 官方 4.7.2 编辑器在 `E:\Tools\Godot_v4.7.2-stable_win64`(没有装导出模板);`D:\Tools\godot-4.7` 是引擎的源码(4.7.2),M8 核对接口用的是它 |
| Android SDK | `E:\AndroidSDK`;`ndk-bundle` 是空壳。M0 装了 NDK r30:`E:\AndroidSDK\ndk\30.0.16248370`;M3 用到 `build-tools\35.0.0`(zipalign、aapt2)和 `platform-tools\adb.exe` |
| Gradle 缓存(M3 新增) | `E:\Tools\gradle-home`,277.5 MB、988 个文件(Android Gradle Plugin 7.4.2 及依赖,你同意后下载;只通过 `GRADLE_USER_HOME` 给 Android 构建用) |
| 真机 | Pixel 6a(adb 已连接;M0、M1、M3 在上面跑过,Android 15 / API 35,Mali-G78,Vulkan,4 KB 页;每次往上装东西都要先问你) |
| 磁盘剩余(2026-11-06) | C: 约 30 GB,D: 约 27 GB,E: 约 88 GB;大的东西放 E: |
| 已有运行时 | Java 11、Python 3.12、Node、.NET |
| M0 新装(均不在 PATH,装在 `E:\Tools`) | CMake 4.4.4、Ninja 1.13.2、llvm-mingw(clang);另有 ffmpeg 9.0.2,仅作外部工具。Windows 上暂无 nasm,libvpx 为纯 C 构建 |
| 你自己的项目 | 已使用 YooAsset(`com.tuyoogame.yooasset`) |
| M9 新装(2026-11-25,你同意后) | Visual Studio 2022 Build Tools(只有 MSVC 14.44,`E:\Tools\VSBuildTools2022`,2.83 GB;沿用已有的 Windows SDK 10.0.19041;**使用许可由公司确认**);`E:\Tools\gradle-home` 里多了 Gradle 8.11.1、AGP 8.10.1 及依赖(下载 103.0 MB,其余从 `~/.gradle` 拷来);`E:\Tools\ndk-r23b-unity` 是指向 Unity 自带 NDK r23b 的联接(Cocos 引擎用 r30 编不过) |
| 真机(2026-12-01) | Pixel 6a(`23151JEGR03588`,Android 15,Mali-G78,有安全锁屏:每次跑测试要主人解锁);2026-11-25 手机没连,2026-12-01 连上后做了 M9 的真机运行(Debug APK 装上、跑、卸载,只写应用自己的目录) |
| 磁盘剩余(2026-11-25) | C: 约 22 GB,D: 约 22 GB,E: 约 74 GB(清理前) |

## 附录 D:新项目首次对话建议提示词

> 请先阅读 `docs/alphaclip-requirements-and-design.md`。
> 我们现在做 **M0**:只做工具链准备和 libvpx 读 WebM alpha 的可行性验证,不要写引擎绑定。
> 下载任何东西前先告诉我文件名、来源和大小,等我确认。
> 完成后给我一份 M0 结论,再决定 M1。
