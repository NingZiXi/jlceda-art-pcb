<div align="center">

# jlceda-art-pcb

**把一张角色立绘，变成能直接下单的艺术 PCB**

一个 [Claude Code](https://claude.com/claude-code) 技能：立绘 + 代码模板 → 嘉立创EDA专业版里的通行证 / 角色卡 / 挂件板

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)
![JLCEDA Pro](https://img.shields.io/badge/JLCEDA%20Pro-4.1.70%2B-1E5BB8.svg)
![Claude Code Skill](https://img.shields.io/badge/Claude%20Code-skill-D97757.svg)

<img src="examples/chen-qianyu/preview.jpg" width="720" alt="陈千语通行证：正反面模拟成品">

<sub>示例：《明日方舟：终末地》陈千语通行证，蓝色阻焊 + 白色字符 + 沉金，模拟成品颜色（不是渲染图，是按真实图层上色）</sub>

</div>

---

## 它做什么

你只需要准备**正反面两张立绘**（人物加完整的环境背景）。剩下的交给技能：

<p align="center"><img src="docs/pipeline.jpg" width="820" alt="立绘 → 代码模板 → 模拟成品"></p>

1. **写生图提示词**：按模板的比例、配色和"要保持简单的区域"自动生成，你拿去让生图模型改图。
2. **分色**：立绘按像素分成铜（沉金）、阻焊开窗、白色丝印、阻焊底色和过渡网点，细节上限就是原图分辨率。
3. **套模板**：外框、条码、标题文字、二维码框、电路走线、地形线、阵营图都由代码画成矢量，线条笔直、宽度一致；文字每块板可改。
4. **出预览**：按成品真实颜色上色，正反面并排，支持局部放大对比、核色和细线标记。
5. **写入嘉立创EDA**：通过 `lceda-pro` 命令行，在一个可回滚的命令组里**只替换 6 个图像图元**，板框、挖槽、二维码留位一个都不动。
6. **核对交付**：从板上导出 Gerber 逐层对比（吻合度 > 99.9%），跑 DRC，打包。

## 亮点

| | |
|---|---|
| **像素级精度** | 默认"像素直出 + 曲线边缘"：每个像素按原样分色，大色块和描边做曲线平滑，1–2 像素的细线保持原宽 |
| **只守硬规则** | 板边、挖槽、保护区的间距一定满足；图案本身不为工艺加粗、不磨圆，细于下限的地方如实报告 |
| **网点过渡** | 立绘里的中间色调自动变成网点，阻焊色上也能有层次 |
| **安全写入** | 写入前读板、试运行、备份；失败自动回滚；写入后导出 Gerber 几何核对，背面镜像方向自动验证 |
| **模板可复用** | 一张卡片的装饰做成模板，下一块板只换立绘和文字；阵营图（罗德岛 / 终末地 / 宏山科学院）一个字段切换 |
| **快** | 只改文字时人物缓存复用，一面十几秒出图；合成图回归测试保证改代码不走样 |

## 快速开始

### 安装

```bash
git clone https://github.com/NingZiXi/jlceda-art-pcb.git ~/.claude/skills/jlceda-art-pcb
pip install vtracer shapely numpy scipy pillow contourpy pymupdf matplotlib
```

- 需要 **嘉立创EDA专业版桌面客户端 4.1.70 以上**（自带 `lceda-pro` 命令行；国际版 EasyEDA Pro 的 `easyeda-pro` 接口相同，但没有实测过）。
- 只做预览不写板的话，不装客户端也能跑。

### 在 Claude Code 里用

直接说人话就行，例如：

> 把这两张立绘做成蓝色通行证，正面名字写 CHEN QIANYU，阵营用终末地，然后写进我打开的那块板子

Claude 会按 [SKILL.md](SKILL.md) 的流程走：出提示词 → 体检立绘 → 构建预览 → 给你看 → 你同意后才写板。

### 命令行

```bash
cd ~/.claude/skills/jlceda-art-pcb/scripts

python artpcb.py prompt   --template pass-blue front --image 原图.png   # 生图提示词
python artpcb.py init     --job J --template pass-blue                  # 新任务
python artpcb.py check-art --job J                                      # 立绘体检
python artpcb.py build    --job J --tag A                               # 构建图层
python artpcb.py preview  --job J --tags A                              # 模拟成品
python artpcb.py snapshot --job J --session <id>                        # 读板（只读）
python artpcb.py install  --job J --tag A --dry-run                     # 试运行
python artpcb.py install  --job J --tag A --apply                       # 写入
python artpcb.py verify   --job J --tag A                               # Gerber 核对
```

### 试试示例

仓库自带陈千语这块板的完整任务（立绘 + 配置），不需要嘉立创客户端：

```bash
python scripts/artpcb.py build   --job examples/chen-qianyu
python scripts/artpcb.py preview --job examples/chen-qianyu --tags A
```

详见 [examples/chen-qianyu](examples/chen-qianyu/)。

## 模板

### `pass-blue`：终末地风格蓝色通行证

<img src="templates/pass-blue/preview.png" width="420" align="right" alt="pass-blue 空模板">

- 42 × 99.5 mm，带挂绳槽和背面二维码留位
- 正面：大标题、条码、斜纹、引言、阵营图、竖排金字、地形线、电路走线
- 背面：品牌标题、档案名、准星、二维码框、芯片走线
- 文字全部可改（`fields`），元素可删、可改参数、可加
- 阵营图：`fields.logo` = `rhodes` / `endfield` / `hongshan` / 空
- 下单参数：**蓝色阻焊 + 白色字符 + 沉金**

字段表和立绘要求见 [templates/pass-blue/README.md](templates/pass-blue/README.md)；做新模板见 [references/templates.md](references/templates.md)。

<br clear="right">

## 仓库结构

```
SKILL.md                 技能说明（Claude 读这个）
scripts/artpcb.py        命令行入口
scripts/artpcb/          分色、描图、模板、工艺规则、预览、编辑器读写、核对
templates/pass-blue/     模板：装饰定义、板框、阵营图、生成脚本
examples/chen-qianyu/    完整示例任务
references/              工艺规则、编辑器接口实测、模板制作
tests/                   合成测试图 + 回归基准（python scripts/artpcb.py selftest）
```

## 自测

```bash
python scripts/artpcb.py selftest     # 合成测试图跑全流程，对比 tests/golden.json，约 2 分钟
```

## 致谢

- [PCB_lightgraph](https://github.com/tomatorigid/PCB_lightgraph)（MIT，tomatorigid）：像素直出、曲线边缘、网点过渡、金属描边的思路来自这个项目。
- [vtracer](https://github.com/visioncortex/vtracer)：位图描成矢量。
- [Shapely](https://github.com/shapely/shapely)、[contourpy](https://github.com/contourpy/contourpy)：几何运算。

## 声明

- 本项目是粉丝自制的工具，与鹰角网络（Hypergryph）及《明日方舟》《明日方舟：终末地》官方**无关**。
- `templates/pass-blue/assets/src/` 里的阵营标志、`examples/chen-qianyu/` 里的角色形象及相关名称，版权和商标归鹰角网络所有，**不受本项目许可证约束**，仅供个人非商业的同人创作参考。如需商用，请自行替换为你有权使用的素材。
- 艺术板的工艺能力（最细线宽、沉金面积）以板厂实际要求为准。

## 许可证

代码和文档以 [Apache License 2.0](LICENSE) 发布，第三方素材除外（见上方声明和 [NOTICE](NOTICE)）。
