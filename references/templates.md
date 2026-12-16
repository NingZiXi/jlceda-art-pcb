# 模板：立绘 + 用代码画的外框装饰

为什么这样做：
- 外框、条码、斜纹、文字、二维码框、电路走线、地形线都用代码画（地形线是一份固定的矢量图块），线条笔直、宽度一致，一定满足间距规则。
- 换角色只换立绘；改装饰只改配置，不用重新生图。
- 以前让生图模型直接画整张通行证，装饰每次都画歪、配色也不准，要逐个量、逐个重画，这是最耗时间的部分。

## 用法

```bash
python artpcb.py template --name pass-blue                 # 看空模板（装饰 + 立绘区标记），同时跑硬间距检查
python artpcb.py init --job J --template pass-blue         # 新建任务目录：artpcb.json + art/
python artpcb.py template --job J --out J/deco.png         # 带本板文字、不带人物的装饰预览
# 把正反面立绘放进 J/art/front.png、back.png，改 fields（名字等）
python artpcb.py build --job J --tag A                     # 立绘分色 → vtracer → 放进立绘区 → 盖上装饰 → 工艺规则 → 检查
python artpcb.py preview --job J --tags A                  # 模拟成品
python artpcb.py preview --job J --tags A --crop front:脸:10,30,30,45
```

- 还没 `snapshot` 时，`build` / `preview` 用模板自带的板框，只能在本地看效果。
- 写板前必须先对目标 PCB 跑 `snapshot`：`build` 会核对真实板框和模板是否一致；`install` 没有快照会拒绝执行。
- 立绘的位置由 `figure` 参数决定，不需要配准。

## 任务配置（artpcb.json）

```json
{
 "template": "pass-blue",
 "sources": {"front": "art/front.png", "back": "art/back.png"},
 "fields": {"name1": "KAY", "name2": "", "name_full": "KAY"},
 "figure": {"front": {"scale": 1.1, "anchor": [0.5, 0.3]}, "back": {"offset": [0, -2]}},
 "elements": {
  "front": {"remove": ["circ-tl-3"], "set": {"title1": {"cap": 3.4}}, "add": []},
  "back":  {"remove": [], "set": {"circ-qr-top": {"n": 3}, "name": {"plate": 0.4}},
            "add": [{"id": "my-bus", "type": "bus", "start": [3.6, 40], "path": [["E", 1.5], ["SE", 2.0], ["E", 1.0]],
                     "n": 3, "pitch": 0.7, "side": "right", "end_caps": ["ring", "pad"]}]}
 }
}
```

- `process` 不写时用模板的工艺。
- 文字和电路走线每块板都可能不同，**都放在任务配置里改**，不要改模板本身。只有要做一套新版式时才动模板。

## 元素类型

坐标都是该面视图下的 mm，y 向下。`tone` 取值：light（阻焊盖铜）、white（丝印）、gold（沉金开窗）、dark（清空成底色）。

| type | 参数 |
|---|---|
| border | 沿真实板框（含挖槽）往里 `inset` mm 的一圈框线，宽 `w`。新模板的外框用它最省事，板形不同也能贴合 |
| rect | `box`、`chamfer`（数值，或 [左上, 右上, 右下, 左下]）、`w`（给了就只画框线） |
| poly | `pts` |
| line | `pts`、`w`（平头、尖角连接） |
| xmark | `c`、`size`、`w`、`gap` |
| hatch | `box`、`pitch`、`w`、`slant`（每 mm 高度的横向偏移）、`orient` h/v |
| barcode | `box`、`seed`、`unit`、`orient` h（条沿 y 方向排列）/ v |
| text | `text`（可写 `{字段}`）、`x`、`top`、`cap`、`stretch`、`max_w`（超宽才压缩）、`width`（精确宽度）、`font`（单个元素换字体，中文用 msyhbd.ttc）、`backing`（文字背后的高亮块，如 `{"tone": "light", "pad": [0.25, 0.25]}`）、`rot` 0/90/270 |
| target | 准星：`c`、`r`、`w`、`tick`（伸出圆环的长度）、`gap`（伸进圆环的长度）、`dot`（中心圆点直径） |
| circle | `c`、`d`、`w`（不给就是实心圆） |
| qr_frame | `gap`、`w`、`corner_w`、`corner_len`、`chamfer`。框住板上真实的二维码填充图元 |
| trace | `pts`、`w`、`start` / `end`：ring / pad / square / smd / via |
| bus | `start`、`path` [[方向, 长度], ...]（方向 E W N S NE NW SE SW）、`n`、`pitch`、`side`（沿走向看在左还是右）、`w`、`start_cap`、`end_caps`（循环使用，`none` 表示无端头）、`end_stagger`（奇数根加长，负数缩短）、`start_stagger`（第 i 根起点往后错开 i 倍） |
| wkb | `file`（矢量图块；模板里的相对路径从模板目录算，任务 `add` 的从任务目录算；可含 `{字段}`）、`fit`（给一个框就等比缩放居中放进去，用于 logo，此时原图单位随意）、`align`（`bottom` / `top`：贴框的下沿 / 上沿，下面有文字时用 bottom 保持间距） |

**text 的说明**
- `rot: 90` 表示从下往上读：`x` 是字块左边，`top` 是字块下端。`rot: 270` 表示从上往下读：`x` 是字块左边，`top` 是字块上端。
- `rot: 90` / `270` 见上。

**bus 的说明**
- 一组平行走线，45° 折弯处自动嵌套，保持间距不变。
- 小刻板那种"从芯片引脚扇出"的效果用它最方便。

**通用参数**
- `id`
- `clear`：立绘离这个元素的距离，默认 0.15，文字 0.25
- `gap`：先画的装饰离它的距离
- `plate`：在元素后面垫一块暗色底板。可以给数值（四周外扩多少 mm），也可以给一个 box。文字压在花的立绘上时用它。

## 图层：哪些在人物上面，哪些在下面

- 默认（不写 `under`）是**前景**：压在立绘上面，立绘在它周围让出 `clear` 的距离（成品上是一圈暗边）。地形线、外框、文字、条码、QR 框都是前景。
- 加 `"under": true` 是**背景**：画在立绘下面，被人物挡住，只在"人物以外"露出来，并且自动让开前景元素。电路走线、芯片小条用它。
- "人物以外"的判断：立绘有透明通道时取透明处；没有时取画面的深色（底色）区域——四色里非深色的部分闭合 0.6 mm 后算人物。所以立绘保留完整背景时，电路只在背景的深色处露出来，和华法林成品一致。
- 哪个装饰在上、哪个在下，以实物成品为准。
- 前景元素按顺序绘制，后画的盖住先画的。

## 每块板加地形线、logo

模板里的固定地形线每块板都保留。要按这块板立绘的环境背景再加地形线，或者放用户自己的 logo：做成单位 mm、该面视图坐标的矢量，存成 wkb 放在任务目录，然后

```json
"elements": {"back": {"add": [{"id": "contours-extra", "type": "wkb", "file": "assets/contours-extra.wkb", "tone": "gold"}]}}
```

不加 `under` 就压在人物上面。logo 用 `fit` 放进指定框。pass-blue 正面的 `logo` 位放阵营图，用 `fields.logo` 选（见模板 README）；`wkb` 的 `file` 里可以写 `{字段}`，字段为空就不画。

电路走线装饰的默认样式照小刻板：
- 沉金，线宽 0.25 mm
- 焊环外径 0.7 mm、孔 0.34 mm
- 实心焊盘直径 0.7 mm，方焊盘 0.55 mm
- 贴片引脚 0.5 × 0.32 mm

## 新增模板

模板是可以一直往上加的：每套模板一个文件夹，`templates`、`template`、`init`、`build` 都按名字找，不用改任何代码。

1. **建骨架**（二选一）：
   ```bash
   python artpcb.py new-template --name my-card --job J        # J 是对新板子跑过 snapshot 的任务：板框、挖槽、留位取自真实板子
   python artpcb.py new-template --name pass-red --like pass-blue   # 同一板形的变体：复制整套（源码、图块、板框、说明）再改
   ```
   两个参数可以一起用：复制一套现有模板，但板框换成新板子的。
   骨架里有：`board/`、`src/make_template.py`（示例：沿板形的外框、一组背景走线、标题）、`README.md` 提纲、`assets/`。生成后会自动运行一次 `make_template.py`。
2. **画装饰**：在 `src/make_template.py` 里写元素列表，运行它。`tplkit.write()` 写入前会检查：每面 id 不重复、类型和色调合法、文字里的 `{字段}` 都有默认值、wkb 文件存在、`board/` 完整，有问题直接报错。
   - 有一份去掉人物的装饰参考图最好：照它量坐标，颜色和图层（人物上 / 人物下）以实物成品为准。
   - 每块板会变的东西（名字、引言等）做成 `fields`，不要写死在元素里。
   - 走线、文字这类以后每块板可能要删改的元素，id 取得清楚好记。
3. **看图、调坐标**：`python artpcb.py template --name my-card`，直到看着对、硬间距检查通过。
4. **试跑**：用一张自己画的测试图跑 `init`、`build`、`preview`，确认立绘区、遮挡区域和文字底板的效果。
5. **写说明**：补全 `README.md`：空模板截图（`preview.png`）、字段表、元素 id 表、给生图模型的立绘要求和正反面提示词模板（规则见 SKILL.md 第 1 步）。
6. **登记**：在 SKILL.md 的模板表里加一行。

只换颜色不用新做模板：改任务的 `process`；如果新工艺的四色和现有模板差别大，复制一套改 `tones`。

## 分色（tones）

立绘按"最近的原型色"分成四类：dark / light / white / gold。

- `merge` 把中间色并到某一类。
- `gold_rule` 用来补认偏暖的金色。
- 透明像素（alpha < 128）算 dark。
- `bare`（基材色）只在颜色离原型色足够近时才算（`bare_dist`，默认 RGB 距离 30）；整张图里这种像素少于 `bare_min_frac`（默认 0.2%）时整张都不算。金色和浅蓝交界处的抗锯齿像素会混出黄绿，靠这两条才不会被误认成基材色。
- 立绘分辨率低时细节会粗：正面最好每毫米 25 像素以上。

生图提示词里给的 hex 就是 `tones.prompt`，要和 `tones.rgb` 的原型色对应。

## 人物效果（网点、金属描边）

思路来自 [PCB_lightgraph](https://github.com/tomatorigid/PCB_lightgraph)（MIT）的"全局网点"和"金属描边"，代码在 `scripts/artpcb/effects.py`。
两种效果都在立绘描成矢量之前加到覆盖图上，之后照常走工艺规则和检查。
模板可以在 `sides.{side}.figure` 里默认打开（pass-blue 默认开网点），任务在 `artpcb.json` 的 `figure.{side}` 里覆盖。
写 `{}` 用默认值，写 `false` 关闭：

```json
"figure": {
 "front": {"edges": {"w": 0.15, "exclude": [[23.0, 31.0, 29.0, 37.5]]}},
 "back":  {"halftone": {"pitch": 0.5, "angle": 30}}
}
```

**网点 `halftone`**
- 颜色落在 深色→浅色→白色 这条线上、又确实是两色混合的像素，画成两色点阵，不再硬归到某一色。
- pass-blue 的生图提示词里专门留了两种过渡色：
  - 中蓝 #235B91：在深蓝和浅蓝之间，画成深浅蓝点阵。
  - 淡蓝 #A5C8EB：在浅蓝和白之间，画成浅蓝底上的白点。
  - 平涂的过渡色变成网点，等于在四种实际颜色之外多出两层明暗。关掉网点时，两种过渡色都并进浅蓝。
- 参数：
  - `pitch`：网点间距，mm，默认 0.5。
  - `angle`：网点角度，默认 30。
  - `lo` / `hi`：混合比例窗口，默认 0.12 / 0.88。
  - `bands`：在哪两色之间打点，默认 `["dark-light", "light-white"]`。
  - `dist`：颜色离那条线多远就不算，RGB 距离，默认 45。
  - `open`：窄于 `open` × `pitch` 的条带不打点，默认 0.5，这样抗锯齿边缘不会变成点。
  - `shape`：`round` 圆点、`square` 方点、`irregular` 边缘不规则的点（手工网印的感觉）。
  - `arrangement`：`grid` 方格排列、`staggered` 交错排列（六角）。
  - `variation`：0–1，点的大小随机起伏，默认 0。
  - `exclude`：不打网点的框，mm，本面视图坐标，例如眼睛这类要保持干净的地方。
  - `min_dot`：最小点径。默认白点用 `silk_min`，浅色点用 `cu_min`；更小的点直接去掉，更小的孔直接填上。
- 金色和基材色永远不打点。
- 立绘是纯平四色时，网点几乎不起作用。想要网点，生图提示词里就允许头发、阴影有柔和的明暗过渡。

**金属描边 `edges`**（可选风格，默认不开；先问用户，或出对比图让用户看了再定）
- 在每处明暗交界的暗侧画一条金线，宽 `w` mm，默认 0.15。
- 动漫线稿里的一条深色细线只出一条金线，白色描边保持白色，金线和白色之间留 0.02 mm。
- 参数：
  - `low` / `high`：明暗台阶阈值，0–255 亮度，默认 40 / 90。
  - `min_len`：更短的线去掉，mm，默认 2。
  - `on`：只描两侧色调都在这个列表里的边，如 `["dark", "white"]`。
  - `exclude`：不描边的框，mm，本面视图坐标。脸部要框掉，否则眼睛、嘴会变成金色。
  - `simplify`：金色的简化容差，mm，默认 0.004。
  - `method`：`canny` 是 PCB_lightgraph 原来的做法，一条细线两侧会各出一条线，叠成粗金带，一般不用。
- 金线一多，顶点数会涨：陈千羽正面开描边后铜层约 21 万、开窗层约 18 万。`build` 超过 25 万会报错，这时调高 `min_len` 或 `simplify`，或者加 `exclude`。
- `check.json` 的 `thin.gold_thinner_than_open_min` 会变大，因为线头是尖的。汇报时说明：这些地方实物上金线会变细或断开。

## 第五色：基材色（`bare`）

阻焊开窗、下面不放铜，露出的是板材本身的颜色：黄绿，预览里是 #99BB77。这一招来自 PCB_lightgraph 的"裸露基材"。
- **立绘里**：pass-blue 的 `tones.rgb` 里有 `bare` 原型色 #99BB77。生图提示词里加上这个颜色，画在想用的地方，例如云、雾、远处的光、龙眼周围。
- **装饰元素里**：`tone` 写 `bare`。
- 和蓝、白、金都不一样，适合当点缀或大块的柔和底色。成品上没有光泽，是哑光的板材质感。
- 规则：基材色开窗和所有铜保持 `cu_to_bare`（0.08 mm）的距离，和金色开窗之间留阻焊。网点和金属描边都不碰它。
- 实际颜色因板材批次略有差异，第一次用时提醒用户拿实物对照。

