# jlceda-art-pcb

Claude Code 技能：把角色立绘做成嘉立创EDA专业版（JLCEDA Pro / EasyEDA Pro）里的艺术 PCB。

做法是"立绘 + 代码模板"：用户只给正反面立绘，外框、条码、文字、二维码框、电路走线、地形线由模板用代码画；立绘默认按像素直接分色并做曲线边缘（思路同 PCB_lightgraph），只保留板边等硬间距，出模拟成品颜色的预览，再通过 `lceda-pro` 命令行在一个可回滚的命令组里只替换 6 个图像图元，最后导出 Gerber 核对、跑 DRC、打包。

- 使用说明：[SKILL.md](SKILL.md)
- 生图提示词：`artpcb.py prompt` 按模板算比例、尺寸、配色和要保持简单的区域
- 人物可选效果：网点过渡、金属描边，像素直出和曲线边缘，思路来自 [PCB_lightgraph](https://github.com/tomatorigid/PCB_lightgraph)（MIT，tomatorigid），见 [references/templates.md](references/templates.md)
- 模板：[templates/](templates/)（现有 `pass-blue`），新增模板见 [references/templates.md](references/templates.md)

## 安装

```bash
git clone https://github.com/NingZiXi/jlceda-art-pcb.git ~/.claude/skills/jlceda-art-pcb
pip install vtracer shapely numpy scipy pillow contourpy pymupdf matplotlib
```

需要嘉立创EDA专业版桌面客户端 4.1.70 以上（带 `lceda-pro` 命令行）。

## 自测

```bash
python scripts/artpcb.py selftest     # 合成测试图跑全流程，对比 tests/golden.json
```
