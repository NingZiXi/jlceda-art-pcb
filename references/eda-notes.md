# 编辑器接口实测笔记

在嘉立创EDA专业版 **4.1.128**（在线模式，`lceda-pro` CLI）上实测。换版本后先用 `lceda-pro doc api --class-name <类>` 复核，接口以安装版本的输出为准。

## 会话

- 用用户已经打开的会话（`session list` 里 `origin: user`、`status: alive`）。不要关闭它，不要另开窗口，不要新建工程。
- `invoke` 的代码上限约 1 MiB，单次返回上限约 8 MiB。大数据分块写进 `globalThis.__artpcb`，读的时候每次切 300 万字符（`eda.py` 的 `stage` / `fetch`）。
- `ok: true` 只表示代码跑了。脚本里每一步检查不通过都 `throw`。
- 长代码走 `--code-file -`（标准输入），参数走 `--args`，代码里用 `__CLI__.args` 读。

## 标签页

- PCB 的各个类（`pcb_PrimitiveImage` 等）只在 PCB 标签页是当前文档时可用。当前是 2D / 3D 预览页（`tabId` 形如 `2d-<pcb>@<project>`，`documentType` 15）时，`getAll()` 直接抛 `Cannot read properties of null`。
- `dmt_EditorControl.activateDocument(tabId)` 切换标签页，**并把输入焦点放进去**；切换不是瞬时的，刚切完的几百毫秒里接口仍可能抛错。`eda.py` 的 `pcb_tab()` 会等到图元数量能读且连续两次一致才继续，结束后切回用户原来的标签页。
- `getDocumentReadyState` 说的是文档数据是否加载，和"是不是当前标签页"无关，不能用它判断接口可用。
- 因为切换会带走键盘焦点，脚本运行期间如果用户正在编辑器里点击或按键，按键可能落到画布上。**动编辑器前告诉用户先别碰它**，并尽量减少切换次数。
- 每次连接编辑器的命令都会先核对图像图元 ID、板框、填充图元与快照一致，不一致就停下——发现不一致时不要自己"修"，先告诉用户。

## 图像图元

- `eda.pcb_PrimitiveImage.create(x, y, complexPolygon, layer, width, height, rotation, horizonMirror, lock)`。
  - `x, y` 是外接框**左上角**，单位 mil，y 轴向上（所以 y 取外接框的最大 y）。
  - 多边形用 `eda.pcb_MathPolygon.createComplexPolygon(rings)`，每个环是 `[x0, y0, 'L', x1, y1, ...]`，坐标相对外接框左上角。
- **底层镜像规则**：给顶视几何 + `horizonMirror = true`，导出的底层 Gerber 就等于这份顶视几何。不要先自己镜像一遍。已用 Gerber 验证。
- 一层的数据常有上百万个顶点。`live.plan()` 的编码：0.01 mil 整数，每个环首点绝对、其后差分，int32 小端，zlib，base64；编辑器里用 `DecompressionStream('deflate')` 解。
- 图像的 DRC 是按**外接框**算的，所以艺术板一定会有"图像离板框太近"之类的提示，这是装饰板的常态。
- 备份：`install` 会把现有图像的完整多边形存到 `state/backup-images-before-<TAG>.json`。还原脚本没有写；需要还原时用这份数据重新 `create`，或者直接重装上一版的图层文件（上一版的 `layers/*.wkb` 还在的话这样最简单）。

## 命令组

`pcb_Document.beginCommandGroup(name)` → `{groupId}`，`commitCommandGroup(groupId)`，`rollbackCommandGroup(groupId)`，之后 `pcb_Document.save()`。一次安装是一个命令组，用户在编辑器里按一次撤销就能整体退回。

## Gerber

`eda.pcb_ManufactureData.getGerberFile(name, false, 'mm', {integerNumber:4, decimalNumber:6}, {...全部 false}, [{layerId, isMirror:false}])` 返回 zip 文件对象。一层一层导，六层一起导会超过返回上限。

- 文件名：`Gerber_TopLayer.GTL`、`Gerber_BottomLayer.GBL`、`Gerber_TopSilkscreenLayer.GTO`、`Gerber_BottomSilkscreenLayer.GBO`、`Gerber_TopSolderMaskLayer.GTS`、`Gerber_BottomSolderMaskLayer.GBS`、`Gerber_BoardOutlineLayer.GKO`。
- 图像导出为 G36/G37 区域，一个区域内多个轮廓按奇偶规则。
- 板框层是描线（含 G02/G03 圆弧），`board.gko_paths()` 负责解析。不同次导出的板框光圈直径（`%ADD11C,`）会变，坐标不变，比较时忽略光圈。
- 同一层上的受保护填充（如底层丝印上的二维码留位）也会导出，对比前要扣掉。
- 对比必须几何对几何。导出会把坐标取整到 0.01 mil，正常吻合度 99.97% 左右，极小的针孔可能被填掉，个别边会挪 0.002 mm 量级。

## DRC

- `eda.pcb_Drc.check(...)` 在早期的小刻板上返回 `undefined`。
- `eda.pcb_Drc.checkDetailed({includeGroups: true})` 返回 `{state: 'failed', totalCount: 0, failedItems: 0, violations: []}`——状态"失败"但违规 0 条，没有可用结论。
- 编辑器重启后会话 ID 会变（旧 ID 报 SESSION_NOT_FOUND），窗口里也没有打开的工程：`session list` 取新 ID 写进任务的 `eda.session`，`eda.dmt_Project.openProject(工程uuid)` + `waitForReady()` 打开工程，再 `openDocument(pcbUuid)`。重开后图元 ID 会变，必须重新 `snapshot`。
- 用户关掉 PCB 标签页后 `pcb_tab()` 会超时：先 `eda.dmt_EditorControl.openDocument(pcbUuid)` 再 `waitForDocumentReady`。
- 刚切完标签页立即调用会抛"指定的主题消息在对应的画布内没有相关订阅"。
- 2026-12-15 在模板板子上 `drc` 能拿到结论：4 条 Board Outline to Image（编辑器按图像外接矩形算，实际铜距板边 0.32 mm）。拿不到时 `drc` 输出 `inconclusive`。照实汇报，请用户在编辑器里运行 设计 → 检查 DRC 并把结果告诉你。

## 导出工程

`eda.sys_FileManager.getDocumentSource()`（当前文档源码，.epcb2）和 `getProjectFile(工程名, undefined, 'epro2')`（工程文件）。在导出的内容里查新图元 ID 在、旧图元 ID 不在、板框和填充的 ID 在。

## 命令验证状态

| 命令 | 状态 |
|---|---|
| `check-art`、`selftest`、`preview --marks`、`build` 的人物缓存 | 本地实测（2026-12-15：合成测试图、陈千羽立绘、故意做坏的图和配置）|
| `prompt`（提示词骨架、区域计算、`--check`） | 本地实测（2026-12-15：陈千羽任务、pass-blue 默认文字、横版透明背景原图）；生图模型的出图效果还没验证 |
| `template`、`init`、`build`、`preview` | 模板任务已在本地实测（pass-blue；合成测试图和用户改好的立绘都跑过，硬规则通过）|
| `snapshot` | 已在线实测（板框、挖槽、留位读取正确，预览页在前台时能自动切换）|
| `install --dry-run` | 预检部分已实测（能发现图元与快照不一致并停止）|
| `install --apply`、`verify`、`drc` | 模板流程已在线实测（2026-12-15，终末地陈千羽工程复制出的 Board1_1：先写 D 版、再写像素直出 P1 版；6 层吻合 99.9%+，板框不变；DRC 报 4 条板框到图像的外接矩形提示）。复制板子用 `eda.dmt_Board.copyBoard`，写入前要对新 PCB 重新 `snapshot` |
| `package` | 整理成模板流程后还没有在线跑过 |

用过之后把这张表更新掉。
