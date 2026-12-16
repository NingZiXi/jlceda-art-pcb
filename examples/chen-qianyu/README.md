# 示例：陈千语通行证

《明日方舟：终末地》陈千语的蓝色通行证，模板 `pass-blue`，像素直出模式，阵营图用终末地。

![正反面模拟成品](preview.jpg)

| 文件 | 内容 |
|---|---|
| `art/front.jpg`、`art/back.jpg` | 改好的立绘（按 `prompt` 出的提示词让生图模型改过：去掉卡片装饰、只用模板配色平涂） |
| `artpcb.json` | 任务配置：模板、立绘、文字字段、阵营图、模式 |
| `preview.jpg` | 模拟成品（蓝色阻焊 + 白色字符 + 沉金） |

## 文字

| 位置 | 内容 | 来源 |
|---|---|---|
| 正面大标题 | CHEN / QIANYU | 角色英文名 |
| 正面引言 | BREAK WHAT MUST BE BROKEN / 当破即破，当断即断 | 角色终结技语音（英文为意译） |
| 背面标题下 | CRISIS RESPONSE TEAM / CONFIDENTIAL ARCHIVE | 官方档案：危机处理小组核心成员 |
| 背面档案名 | CHIXIAO SWORDPLAY / ARCHIVE | 她自创的"赤霄剑法" |
| 背面金字 | HONGSHAN CRATER // TANJIAN HALL | 出身宏山环形山，师从谈剑堂 |

## 自己跑一遍

```bash
python scripts/artpcb.py build   --job examples/chen-qianyu
python scripts/artpcb.py preview --job examples/chen-qianyu --tags A
```

输出在 `examples/chen-qianyu/out/`（已在 .gitignore 里）。要写进你自己的板子，先在嘉立创EDA里打开一块同尺寸的板（板框见 `templates/pass-blue/board/`），再走 `snapshot` → `install --dry-run` → `install --apply` → `verify`。

## 版权

角色形象及相关名称版权归鹰角网络（Hypergryph）所有，不受本仓库许可证约束，仅供个人非商业同人创作参考。见仓库根目录的 [NOTICE](../../NOTICE)。
