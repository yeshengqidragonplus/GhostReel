# M7 笔记

M7 = 边缘与 keyed:边缘后处理;绿幕 + 查找表抠图与生成器(设计文档 FR-7、FR-8、TR-5、§8.2 第 4 项、§8.4、§11),完成标准"质量指标达标,有对比图"。
结论见 [m7-conclusion.md](m7-conclusion.md)(定稿,2026-11-20:用户按现状定稿,质量指标只达到一部分;没有做的改进想法也记在那里)。本文记录 M7 里做的设计决定、规则、命令、测量方法和踩过的坑。
改 `core/src/{keylut,meta}.*`、两个着色器(`shaders/`、Unity 的 `YuvToRgb.shader` / `Edge.shader`)、`tools/cli/key.cpp` 或 `ac_info` 之前先读它;更早的决定见 [m1-notes.md](m1-notes.md) 到 [m6-notes.md](m6-notes.md)。

## 代码布局(M7 新增和改动)

```
core/src/keylut.{h,cpp}                    抠图规则(KeyMatte / KeyColor)、32³ 查找表(BuildKeyLut)、边缘权重(EdgeWeights)
core/src/meta.{h,cpp}                      sidecar 的 keyed 对象和 edge 对象(schema 仍是 1)
core/include/alphaclip.h, core/src/api.cpp AC_ALPHA_KEYED = 4;ac_info 扩到 104 字节;新增 ac_get_lut(第 15 个导出);ac_version 0.1.0-m7
shaders/alphaclip_yuv_to_rgba.frag.glsl    第一遍:加了 uTexLut 和 SampleLut(uAlphaMode 4)
shaders/alphaclip_edge.frag.glsl           新:边缘处理那一遍(主源)
bindings/unity/package/Runtime/            AcNative(AcInfo 104 字节、ac_get_lut)、AlphaClipPlayer(查找表贴图、中间目标、边缘一遍)、
                                           Resources/AlphaClip/YuvToRgb.shader(查找表)、Resources/AlphaClip/Edge.shader(新)
bindings/unity/TestProject/Assets/Editor/AlphaClipEditModeM7Tests.cs   -acM7Cases <目录>:画 keyed 和边缘用例并导出
bindings/unity/scripts/run_editmode_tests.ps1                          新增 -M7Cases
tools/cli/key.cpp                          新命令 alphaclip key;YuvToRgb / LutAlpha / MakeKeyedMeta 给 encode 和 verify 共用
tools/cli/{encode,inspect,verify,preview,main}.cpp   encode --mode keyed;inspect / verify 认识 keyed;预览服务 GET /api/clips/<id>/lut
tools/preview/www/{renderer,app,api,autotest,uitest}.js, index.html, style.css   查找表贴图、边缘一遍、抠图和边缘参数的滑块、取色、"原始画面"
core/tests/reference.py                    新:两份着色器的 CPU 参考(numpy),test_preview.py 和 test_keying.py 共用
core/tests/test_keying.py                  新:边缘算术、alphaclip key、对真值的质量测量、对比图(116 项)
core/tests/test_meta.py                    keyed / edge 的解析、查找表对独立参考(171 项,原 103)
core/tests/test_preview.py                 M7 用例:keyed、边缘、对 Unity、页面操作;--write-m7-cases
core/tests/test_authoring.py               encode --mode keyed(186 项,原 181)
samples/m7/                                gen_clips.ps1、4 个 keyed 片 + sidecar、edge_shapes 片、9 张真值 PNG
core/spikes/m7_keying/                     两个一次性的实验脚本(上限实验、"制作时选幕布色"的模拟),结论里引用了它们的数字
```

## 决定:查找表由参数生成,不是文件

设计文档 §6.2 写的是随片子发一个 `clip.aclut.png`。开工前问了你,你选了"运行时由参数生成":sidecar 的 `keyed` 对象只有几个数,核心打开片子时算出 32×32×32 的表(`ac_get_lut`),绑定把它传成一张贴图。

- 每个片子仍是两个文件;核心不需要 PNG 读取器;Unity 里没有"PNG 被当成普通贴图导入(sRGB、压缩、mipmap)"的坑;预览页拖滑块就是重开一次片子。
- 代价:**抠图规则成了格式的一部分**(改规则 = 老片子变样,要么加字段并保持默认行为,要么升 schema);别的工具做的表用不了。
- sidecar 里写 `keyed.lut` 会被拒绝(`AC_ERR_UNSUPPORTED`),不是悄悄忽略;以后要支持显式的表文件就从这里放开。

## sidecar(schema 仍是 1)

M4 的核心对 `keyed` 和非零的 `edge` 返回"不支持";M7 的核心接受它们。老核心读到新 sidecar 会明确拒绝,所以没有升 schema。

**`keyed`**(只在 `alpha_mode` 是 `keyed` 时读;别的模式下整个对象被忽略)

| 字段 | 必填 | 取值 | 说明 |
|---|---|---|---|
| `key_color` | 是 | `[r, g, b]`,三个 0..255 的整数 | 幕布色,**是解码并做完 YUV→RGB 之后的颜色**;最大的那个通道就是"幕布通道"(并列时取靠前的) |
| `floor` | 否,默认 0 | 0..1 | matte 低于它 → 全透明 |
| `ceil` | 否,默认 1 | 0..4,且 ≥ `floor` + 0.01 | matte 高于它 → 全不透明。**可以大于 1**(见下) |
| `gamma` | 否,默认 1 | 0.1..10 | 对 floor / ceil 之后的值取幂 |
| `balance` | 否,默认 0 | 0..1 | 幕布通道和另两个通道的"参考值"比:0 = 较大者,1 = 较小者 |
| `despill` | 否,默认 1 | 0..1 | 去掉多少残留的幕布色 |
| `lut_size` | 否 | 只能是 32 | 别的值 → `AC_ERR_UNSUPPORTED` |
| `lut` | — | — | 出现就 `AC_ERR_UNSUPPORTED`(不支持表文件) |

- `keyed` 模式**必须写 `matrix` 和 `color_range`**(否则 `AC_ERR_FORMAT`):幕布色是转换之后的颜色,转换方式交给各个绑定自己定的话它就没有意义。
- 幕布色必须"站得出来":幕布通道减参考值 ≥ 0.125(32 级),否则 `AC_ERR_FORMAT`(灰色、黄色这样的颜色没法抠)。
- 文件自己带 alpha 流 → `AC_ERR_FORMAT`(和 packed 一样,自相矛盾)。`content_size` 写了就必须等于视频尺寸。
- `premultiplied` 在 keyed 下没有意义,被忽略;`ac_info.premultiplied` 恒为 1(表里存的是预乘色)。

**`edge`**(所有带透明的模式都可用)

| 字段 | 取值 | 说明 |
|---|---|---|
| `shrink` | ≥ 0,像素 | 边缘向里收多少 |
| `feather` | ≥ 0,像素 | 收完之后再向里柔化多少 |
| `denoise` | 0..1 | 孤立小点去掉多少 |

- `shrink + feather ≤ 2`,`denoise ≤ 1`;超出 → `AC_ERR_UNSUPPORTED`(格式没错,只是这一遍够不着);负数、不是数 → `AC_ERR_FORMAT`。
- `opaque` 片子上写 `edge` 被接受但关闭(`ac_info` 里是 0 和权重 1,0,0):没有 alpha 可处理。

## 抠图规则(`core/src/keylut.cpp`,写死在格式里)

记幕布色 K、像素颜色 C(都是 0..1),幕布通道 s,另两个通道 o1、o2:

```
ref(X)   = (1 − balance) · max(X[o1], X[o2]) + balance · min(X[o1], X[o2])
d(X)     = X[s] − ref(X)                       幕布通道"站出来"多少
matte    = 1 − d(C) / d(K)                     幕布色 = 0;幕布通道不站出来 = 1;比参考值还低 → 大于 1;不截断
alpha    = clamp((matte − floor) / (ceil − floor), 0, 1) ^ gamma
P        = clamp(C − (1 − alpha) · K, 0, 1)    预乘色:画面 = alpha·前景 + (1 − alpha)·幕布,把幕布那一份减掉
P[s]    −= despill · max(0, P[s] − max(P[o1], P[o2]))     去溢色:幕布通道不许高出另两个
P        = min(P, alpha)
```

- **为什么 `ceil` 可以大于 1。** 这条规则只有在"前景的 d = 0"(灰、白、黄、青这类幕布通道刚好不站出来的颜色)时才精确。偏红、偏暖的主体 d < 0,matte 在主体内部是 1.2–2.4,
  软边上的 matte 就是"alpha × 那个数";`ceil` 取 1 时软边被放大成近两倍硬(第一次测量:暖色主体软边 alpha 偏大 41 级,叠白底边缘暗 26 级)。把 `ceil` 放到主体自己的 matte 上就对了。
- **固有的歧义。** 只看一个像素,"半透明的鲜艳红"和"不透明的暗一点的红"是同一个颜色。主体的颜色离幕布色远近不一(matte 分布宽)时,`ceil` 只能照顾最靠近幕布的那些颜色(保证主体不被抠穿),
  其余颜色的软边就偏硬。这不是调参能解决的,见结论里的上限实验。
- 表:1024×32 RGBA,32 个 32×32 切片横排,texel `(x = b·32 + r, y = g)` 存颜色 `(r, g, b)/31` 的结果(预乘色 + alpha),四舍五入到 8 位。
  `keylut.cpp` 用 `-ffp-contract=off` 编译,保证各平台算出同一张表(`gamma ≠ 1` 时用了 `pow`,不同 libm 可能差 1 级)。
- 着色器采样(§8.4):`p = rgb·31`;切片内的红、绿靠硬件双线性(texel 中心取样,不会串到相邻切片);相邻两个蓝色切片在着色器里 `mix`。

## 边缘处理(`shaders/alphaclip_edge.frag.glsl`)

单独一遍,默认关闭;只改 alpha,**只降不升**,同一像素的颜色按比例跟着缩(直通色不变),不发明颜色。读 13 个 texel(中心加城市街区距离 ≤ 2 的邻居):

```
e1(q) = q 和它上下左右四个邻居里最小的 alpha          (腐蚀 1 像素)
e2    = 中心的十字里最小的 e1                          (腐蚀 2 像素)
open  = 中心的十字里最大的 e1                          (先腐蚀再长回来:装不下一个十字的小点没了,边缘还在原处)
e0    = mix(alpha, open, denoise)
alpha' = w0·e0 + w1·e1 + w2·e2
```

- 权重 `(w0, w1, w2)` 由核心算好放在 `ac_info.edge_weight`(绑定不用各写一遍):它是"腐蚀 r 像素"(在整数之间线性插值)对 r 从 `shrink` 到 `shrink + feather` 的平均。
  例:shrink 1 → (0,1,0);shrink 0.5 → (½,½,0);feather 1 → (½,½,0);feather 2 → (¼,½,¼);shrink 1 + feather 1 → (0,½,½)。
- 效果(都在 `test_keying.py` 的 E 部分钉住):硬边 shrink 1 = 内移 1 像素;柔边整体平移并保持形状(0.5 就是半像素);feather 把硬边向里摊开;
  denoise 1 去掉 1×1、2×2 的点和 1–2 像素粗的线,3×3 的点剩一个十字,大块只丢四个角上的像素。
- 限制:腐蚀是**城市街区**度量,45° 的边只内移 0.7 像素;**针孔会被 shrink 放大**(腐蚀的本性),denoise 不补洞(不升 alpha);画面边界按"向外延伸"处理,贴边的主体不会从边上被腐蚀。
- 开关规则(每个绑定一样):`alpha_mode ≠ opaque` 且 (`edge_weight[0] < 1` 或 `edge_denoise > 0`)。
- **两遍怎么接:** 开了边缘处理时,第一遍一律按 `uLinearOutput = 0` 画进一张**非 sRGB** 的 RGBA8 中间目标(存的是编码值),边缘那一遍读它(最近点取样),自己做"除掉 alpha → 转线性 → 乘回去"再写进最终目标。
  没开时和 M4 / M6 完全一样,一遍到底。

## ABI

- `ac_info` 80 → **104 字节**:原来的 `reserved` 改名 `lut_size`(keyed 时 32),末尾追加 `float edge_shrink, edge_feather, edge_denoise, edge_weight[3]`。
  五个地方都改了(`alphaclip.h`、`api.cpp` 的 `static_assert`、`AcNative.cs` 的 `AcInfo` + `CheckLayout`、`test_shared_lib.py` 的 `Info`、Unity 包里的 `.dll` 和 `.so`)。
- 新函数 `ac_get_lut(player, &rgba, &width, &height)`:指向播放器自己持有的 131072 字节,到 `ac_close` 为止有效;不是 keyed → `AC_ERR_STATE`。导出函数从 14 个变成 15 个。
- Android 的 `libalphaclip.so` 重新交叉编译并同步进 Unity 包(NDK r30,裁剪后 720,680 字节,15 个导出,LOAD 对齐 0x4000);**没有装到手机上跑过**。

## 命令行

```bash
alphaclip key clip.webm                      # 量幕布色、floor、ceil、balance,写 clip.acmeta.json(已存在要 --force)
alphaclip key clip.webm --print              # 只把 sidecar 打到标准输出
alphaclip key clip.webm --key-color 20,220,50 --ceil 1.2 --balance 0 --shrink 1 --dump-lut lut.rgba
alphaclip encode shot/green_%04d.png --out out/clip.webm --fps 30 --mode keyed [--key-color R,G,B]   # 编成不透明片 + keyed sidecar
```

`alphaclip key` 的自动测量(`tools/cli/key.cpp`,默认取 8 帧):

- **幕布色:** 画面外圈(短边的 1/16)像素的逐通道中位数,再取外圈里与它相差 ≤ 24 级的像素的平均。**外圈里不到一半是这个颜色 → 拒绝**(让你给 `--key-color`);太灰也拒绝。
- **floor:** 外圈的幕布像素 matte 的 99% 分位 × 1.5 + 0.01,至少 0.02。(第一版在整幅画面上量,把柔边像素也算了进去,得到 0.19;噪声只能在"只有幕布"的地方量,所以改到外圈。)
- **ceil:** 找"主体深处"——离最近的幕布像素至少有"最深处的一半"那么远的像素(避开软边),取它们的 matte 的 0.2% 分位再减 0.02,限制在 0.5..4。这样主体本身不透明,软边又不被多余地放大。
- **balance:** 0、0.25、0.5、0.75、1 里选"主体 matte 的平均 ÷ ceil"最小的那个(主体颜色看起来最"齐")。这个比值工具会打印出来,**超过 1.25 就警告**:它直接预告了软边平均会偏硬多少。
- `--floor / --ceil / --balance / --key-color` 给了数就用给的。`matrix` / `color_range` 取已有 sidecar 的,没有就 bt601 / limited(`encode` 的默认)。
- **ceil 和 balance 的自动规则是看到第一次测量结果之后加的**(第一版是 `ceil = 1 − floor`、`balance = 0`),请按这个身份看待下面"自动参数"的数字;它们在 `test_authoring.py` 里另一份素材(工具自己编的 CRF 24 片)上只验证了"能跑通、幕布色量得对",没有另做质量测量。

`inspect` 多打印 `edge:` 一行和 keyed 的参数;`verify` 对 keyed 片子按表统计"多少变透明 / 不透明 / 介于之间",不到 1% 变透明或几乎没有不透明就警告。

## 预览页

- 服务新增 `GET /api/clips/<id>/lut`(131072 字节;不是 keyed → 404);片子的 `info` 里多了 `lut_size`、`edge_shrink` / `edge_feather` / `edge_denoise` / `edge_weight`(用 `%.9g` 打印,页面拿到的就是核心的那个 float)。
- 页面:sidecar 编辑区多了 keyed 的幕布色、floor / ceil / gamma / balance / despill 滑块和 edge 的三个滑块(shrink 和 feather 互相让位,保持和 ≤ 2);
  "内容"里多一项"原始画面"(不抠图、不做边缘处理);"从画面取色"显示原始画面,点一下取 5×5 像素的平均当幕布色。每次改动都是带着新 sidecar 重开片子,核心说了算。
- `renderer.js`:`setClip` 在平面布局没变时保留贴图和当前帧(拖滑块时画面不闪);`setLut`;`drawOutput({source})`;`readPre()` 给测试用。

## Unity 绑定

- `AlphaClipAlphaMode.Keyed`;`AlphaClipInfo` 多了 `EdgeShrink / EdgeFeather / EdgeDenoise / EdgePass`。
- keyed:`ac_get_lut` 的字节用 `LoadRawTextureData` 传成一张 `RGBA32`、linear、无 mipmap、双线性的 `Texture2D`。
- 边缘处理:多一张 `ARGB32`、`RenderTextureReadWrite.Linear`、点采样的中间 `RenderTexture` 和一次 `Graphics.Blit`;没开时和以前一样。

## 质量指标:事先定的,和量到的

**事先定的四条**(写进 `test_keying.py` 的常量,在第一次测量之前;见"结论"里对它们的评价):

| | 指标 | 限值 |
|---|---|---|
| Q1 幕布干净 | 真值 alpha = 0 的像素里,抠完 alpha 仍 > 2 的比例 | ≤ 0.1% |
| Q2 主体不穿 | 真值 alpha = 255 的像素里,抠完 alpha < 253 的比例 | ≤ 0.1% |
| Q3 alpha 误差 | 平均绝对误差:全图 ≤ 2 级;软边(真值 alpha 5%..95%)≤ 8 级 | |
| Q4 合成误差 | 叠在白 / 灰 / 青 / 黑四种背景上:全图平均绝对误差 ≤ 2 级;每种背景的软边带符号均值 \|.\| ≤ 4 级 | |

**方法**(设计 §10):`samples/m7/gen_clips.ps1` 把已知的 RGBA(M4 的两个柔边圆盘,换三套颜色)按 `画面 = 颜色·alpha + 幕布·(1 − alpha)` 叠到幕布上、编成普通不透明片;
`alphaclip key` 写 sidecar;核心解码、建表;`reference.py`(着色器的 CPU 实现)抠回来,和真值比第 0、20、40 帧。GPU 上画的和这份 CPU 实现一致是 `test_preview.py` 另外验证的。

**量到的**(sidecar 用 `alphaclip key` 自动写出的那份,Gamma;数字来自 `test_keying.py` 的 INFO 行):

| 片子(主体颜色) | 自动参数 | 幕布残留:全部 / 离主体 ≥ 3 像素 | 主体不透明区:< 253 的比例 / 1% 分位 | alpha 平均绝对误差:全图 / 软边(带符号) | 合成平均绝对误差 | 软边带符号均值:白 / 灰 / 青 / 黑 | Q1–Q4 |
|---|---|---|---|---|---|---|---|
| `keyed_green_neutral`(灰、黄、青、白) | ceil 0.94,balance 0 | 0.94% / 0.04% | 0.23% / 254 | 1.82 / 10.9(−0.5) | 1.18 | −1.2 −1.5 −1.4 −1.7 | ✗ ✗ ✗ ✓ |
| `keyed_green_warm`(橙红,M4 的颜色) | ceil 1.565,balance 0 | 0.25% / 0.00% | 2.46% / 244 | 2.66 / 20.0(+0.4) | 1.47 | −0.7 −0.5 −0.5 −0.3 | ✗ ✗ ✗ ✓ |
| `keyed_green_mixed`(除绿以外的各种色相) | ceil 0.95,balance 0 | 0.91% / 0.02% | 0.03% / 255 | 3.83 / 33.1(+23.7) | 1.97 | −16.0 −4.2 −5.6 +7.7 | ✗ ✓ ✗ ✗ |
| `keyed_blue_warm`(橙红,蓝幕) | ceil 1.335,balance 0.25 | 0.52% / 0.00% | 0.07% / 255 | 2.21 / 23.8(+21.1) | 1.10 | −12.5 −2.0 −3.2 +8.6 | ✗ ✓ ✗ ✗ |

- Linear 下 alpha 的数字相同;合成:neutral 1.06(−1.6 −1.5 −1.5 −3.8,Q4 ✓),warm 1.53(−5.0 −1.6 −4.2 −2.9,Q4 ✗),mixed 2.10(−21.2 −7.0 −11.8 +0.9),blue_warm 1.65(−18.5 −5.4 −12.0 +4.6)。
- **第一版参数(ceil = 1 − floor = 0.98,balance 0)的数字**,对照用:warm 软边 alpha +41.3、叠白 −25.9;mixed +20.8 / −13.8;blue_warm +54.0 / −32.1;neutral 主体里 13.7% 的像素不到 253。
- **对照**(必须失败,确实失败):幕布色写成蓝的 → 100% 的幕布留下;把抠出来的预乘画面用直通 alpha 混合 → 软边 −15.9;warm 把 ceil 改回 1 → 叠白 −25.0。
- **上限实验**(`core/spikes/m7_keying/oracle_table.py`,一次性的实验脚本):把"每个颜色格子里真值的平均"直接当表(32³,用同样三帧拟合再在这三帧上评,偏乐观):
  软边 alpha 平均绝对误差 5.4 / 10.0 / 11.7 / 10.2(neutral / warm / mixed / blue_warm),主体里不到 253 的像素 0.6% / 10% / 13% / 15%,合成平均绝对误差 0.4–0.7,软边带符号均值都在 ±1.3 以内。
  也就是说:**在这些素材上,任何"一个颜色对应一个结果"的表都做不到 Q3 的"软边 ≤ 8 级"(四个里三个),但合成的偏差可以压到 ±1 左右**——前提是表按真值拟合,而不是由几个参数算出来。

## 测试

| 测试 | 内容 | 项数 |
|---|---|---|
| `test_meta.py` | keyed / edge 的每种合法、非法、不支持的写法;查找表对 Python 里另写的一份规则逐字节相同(9 组参数,`gamma ≠ 1` 允许差 1);边缘权重对公式和对数值积分;3000 例变异 | 171 |
| `test_keying.py` | E 边缘算术 27 项;K `alphaclip key` 及 inspect / verify;Q 质量测量和对照;P 对比图 | 116 |
| `test_preview.py` | A 服务(`/lut`、info 里的 edge);B keyed 输出对 CPU 参考、边缘那一遍对 CPU 参考(用显卡第一遍的实际输出当输入);C 对 Unity;D 页面上的 keyed / edge 操作 12 项 | 见结论 |
| `test_authoring.py` | `encode --mode keyed`、`--key-color`、没有幕布的素材被拒绝 | 186 |
| Unity 编辑模式 | 10 个 M7 用例(sidecar 到达、输出有透明、边缘只降不升)+ 导出 | 154 |

- keyed 输出对 CPU 参考的限值是事先定的(Gamma 最大 2 级;Linear 最大 4 级且超过 2 的不超过万分之一):硬件双线性的权重只有 8 位小数。实测最大 1。
- 边缘那一遍的 CPU 参考吃的是**显卡第一遍的实际字节**(`readPre()`),这样比的只是这一遍;两遍都在 CPU 上算再和显卡比,Linear 下最大差到 18(第一遍差 1 级,在接近黑的地方被 sRGB 编码放大),只作为 INFO 打印。

## 踩过的坑

- `alphaclip.exe` 被两个 5 天前留下的 `preview` 进程占着,链接报 "Permission denied"。用它们自己的 `POST /api/quit` 停掉的(没有杀进程)。
- 在 Git Bash 的 heredoc 里写带 `\\n` 的 Python 会被吃掉一层反斜杠;带转义的批量修改一律先写成脚本文件再运行。
- 中性色主体(幕布通道刚好等于参考值)正好踩在规则的拐点上:4:2:0 和编码噪声让一半的内部像素 matte 掉到 0.97–0.99,`ceil` 得留出余量(自动规则给了 0.94)。我原以为这是"最好的情况"。
- 幕布噪声要在只有幕布的地方量(见上);主体的 `ceil` 要在离边缘远的地方量。两个都是"在哪儿量"的问题,不是"怎么量"。
- 真值是 0 的像素里总有约 1% 抠完 alpha > 2:它们紧挨着主体(色度是半分辨率,边上 1–2 个像素带着一点主体的颜色)。离主体 3 像素以外是 0.00–0.04%。Q1 定义时没有想到这一圈。
- `test_authoring.py` 里原来用 `--mode keyed` 当"无效模式"的例子;`test_preview.py` 里用 `edge.shrink 1` 当"被拒绝的 sidecar"的例子。两处都要换。
- 角上的幕布像素 alpha 可能是 1–2(编码噪声),测试里别写"恰好 0"。
- Unity 的 C# 文件有的是 CRLF 有的是 LF;批量修改时逐个文件保持原样。

## 没有测的,写进来免得被当成测过

- **真实的绿幕素材。** 四个样本都是"在编码值上线性叠到纯色幕布上"的合成片,幕布完全均匀,没有阴影、反光、运动模糊、拍摄噪声;真实拍摄是在线性光下混合的,边缘还会有幕布的溢色。
- 柔边只有 10–14 像素宽的一种;1–2 像素的硬边(真实素材更常见)在 keyed 下没有量过(只在边缘处理的形状片上看过算术)。
- 设备(Pixel 6a)、Unity 6、URP、UI 路径(RawImage)、播放模式:M7 的 keyed 和边缘处理只在 Unity 2022.3.62f2、内置管线、编辑模式的场景路径上跑过。
- 边缘那一遍的耗时(每个像素 13 次取样)没有量。
- `alphaclip key` 的自动规则在别的素材上的表现;蓝幕只有一个样本;红幕只在表的测试里有。
- 新 C++ 代码没有消毒器运行;`key` 命令只做了 300 例变异(见结论)。
