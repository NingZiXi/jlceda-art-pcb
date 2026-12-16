"""`artpcb.py prompt`: the image-model prompt for a figure picture, with every number taken from the template.

Computed here (never typed by hand, so it follows the job's own texts and elements):
  - aspect ratio and pixel size of the figure window (25 px per board mm);
  - the areas to keep simple: where text, barcodes, plates and solid frame parts sit on top of the figure, plus
    the parts of the picture outside the board or under a plate - as percentages from the top and from the left;
  - the colour list from the template's prompt colours, each with its job (dark / shadow step / mid / light step /
    white / gold accent), the shadow and light steps only when the side uses halftone dots;
  - with --image: the picture's size and ratio against the target (upscale, extend the scene on which sides).
Left for whoever looks at the picture: the slots in 〈〉 (what to keep, which card decorations to remove, which
parts take the shadow / light steps and gold).  `--check FILE` lints a finished prompt for words that make the
image model draw extra things.
"""
import math, re
import numpy as np, shapely as sh
from PIL import Image
from . import template as T

PPM = 25                      # px per board mm for clear faces (check-art: GOOD_PPM)
DENSE = ('text', 'barcode', 'hatch', 'qr')
FRAME = ('rect', 'poly')      # solid frame parts count when they are solid (fill >= 0.6) and not tiny
MIN_MM2 = 4.0                 # smaller things do not get a zone of their own
MERGE_SLACK = 1.6             # merge two zones when their joint box is at most this much bigger than both
ROLE = dict(dark='底色和最暗处', mid='暗部过渡：阴影、〈龙身、远景〉等', light='中间调和亮部',
            pale='亮部过渡：〈衣服、云〉的亮面', white='皮肤、高光、线稿', gold='只用于〈眼睛、角、武器〉等少量点缀',
            bare='〈云、雾、远处的光〉')
BANNED = ['PCB', '印刷', '电路板', '线路板', '模板', '丝印', '沉金', '阻焊', '开窗', '放文字', '放条码', '放二维码',
          '留位', '留空给', '会被盖', '会被遮', '会被挡', '装饰会', '文字会']
NEGATIVE = '文字、字母、数字、logo、水印、条码、二维码、边框、UI 元素、电路纹样、渐变、柔光、发光、阴影过渡、噪点、模糊、半透明'
CN_NUM = '零一二三四五六七八九十'


def _ratio(w, h):
    """small integer ratio within 1.5 %, e.g. 9:20."""
    best = None
    for q in range(1, 31):
        p = round(w / h * q)
        if p and abs(p / q - w / h) / (w / h) < 0.015:
            g = math.gcd(p, q); best = (p // g, q // g); break
    return best or (round(w / h * 100), 100)


def _zones(job, B, side, tpl):
    W = T.window(B, side, tpl)
    x0, y0, x1, y1 = W.bounds
    frame = sh.box(*W.bounds)
    parts = []
    for g in sh.get_parts(frame.difference(W)):                       # outside the board, plates
        if g.area >= MIN_MM2:
            parts.append(('cut', g, False))
    _, _, info = T.decoration(job, B, side, tpl)
    for e in info:
        c = e.get('_clear')
        if c is None or c.is_empty:
            continue
        c = c.intersection(W)
        if c.area < (2.0 if e['type'] == 'text' else MIN_MM2):
            continue
        bx = c.bounds; fill = c.area / max((bx[2] - bx[0]) * (bx[3] - bx[1]), 1e-9)
        if e['type'] in DENSE or (e['type'] in FRAME and fill >= 0.6):
            parts.append((e['id'], c, e['type'] == 'text'))
    boxes = [[list(g.bounds), [i], t] for i, g, t in parts]
    merged = True
    while merged:                                                     # greedy: join boxes that nearly fill their joint box
        merged = False
        for a in range(len(boxes)):
            for b in range(a + 1, len(boxes)):
                A, Bb = boxes[a][0], boxes[b][0]
                J = [min(A[0], Bb[0]), min(A[1], Bb[1]), max(A[2], Bb[2]), max(A[3], Bb[3])]
                ar = lambda r: max(r[2] - r[0], 0) * max(r[3] - r[1], 0)
                gap = max(Bb[0] - A[2], A[0] - Bb[2], Bb[1] - A[3], A[1] - Bb[3])      # mm between the boxes (< 0: overlap)
                lines = boxes[a][2] and boxes[b][2]                       # lines of one text block: always one zone
                if gap <= 1.0 and (lines or ar(J) <= MERGE_SLACK * (ar(A) + ar(Bb))):
                    boxes[a] = [J, boxes[a][1] + boxes[b][1], lines]; del boxes[b]; merged = True; break
            if merged:
                break
    out = []
    for (bx0, by0, bx1, by1), ids, _ in boxes:
        z = dict(top=max(0, math.floor(100 * (by0 - y0) / (y1 - y0))), bottom=min(100, math.ceil(100 * (by1 - y0) / (y1 - y0))),
                 left=max(0, math.floor(100 * (bx0 - x0) / (x1 - x0))), right=min(100, math.ceil(100 * (bx1 - x0) / (x1 - x0))),
                 ids=ids)
        if z['bottom'] - z['top'] < 2 or z['right'] - z['left'] < 2:     # a sliver at the window edge
            continue
        z['where'] = _where(z)
        out.append(z)
    out.sort(key=lambda z: (z['top'], z['left']))
    return W, out


def _where(z):
    """a plain name for the zone: 左上角, 右边竖条, 底部整条, 左侧中部 ..."""
    cy, cx = (z['top'] + z['bottom']) / 2, (z['left'] + z['right']) / 2
    w, h = z['right'] - z['left'], z['bottom'] - z['top']
    v = '上' if cy < 30 else '下' if cy > 70 else '中'
    hz = '左' if cx < 40 else '右' if cx > 60 else '中间'
    if w >= 85:
        return {'上': '顶部', '下': '底部', '中': '中部'}[v] + '整条'
    if h >= 50:
        return {'左': '左边', '右': '右边', '中间': '中间'}[hz] + '竖条'
    if v == '中':
        return '画面中部' if hz == '中间' else hz + '侧中部'
    edge = z['top'] <= 3 if v == '上' else z['bottom'] >= 97
    if hz == '中间':
        return ('顶部' if v == '上' else '底部') + '中间' if edge else ('上部' if v == '上' else '下部') + '中间'
    return hz + v + ('角' if edge or (z['left'] <= 5 or z['right'] >= 95) else '')


def _colours(tpl, side):
    tones = tpl.c['tones']
    halftone = tpl.fig[side].get('halftone') not in (None, False)
    out = []
    for name, hexv in tones.get('prompt', {}).items():
        rgb = np.array([int(hexv[i:i + 2], 16) for i in (1, 3, 5)], 'f')
        cls = min(((k, min(float(((np.array(p, 'f') - rgb) ** 2).sum()) for p in ps)) for k, ps in tones['rgb'].items()), key=lambda t: t[1])[0]
        if cls in ('mid', 'pale') and not halftone:
            continue
        label = re.sub(r'[（(].*?[)）]', '', name).strip()
        out.append(dict(name=label, hex=hexv.upper(), tone=cls, optional='可选' in name or cls == 'bare'))
    return out, halftone


def _image(path, ratio_wh, need):
    im = Image.open(path)
    w, h = im.size
    r = w / h
    out = dict(path=str(path), size=[w, h])
    if im.mode in ('RGBA', 'LA', 'PA') or 'transparency' in im.info:
        a = np.asarray(im.convert('RGBA'))[..., 3]
        out['transparent_pct'] = round(100 * float((a < 128).mean()), 1)
    tgt = f'{need[0]}:{need[1]}'
    if r > ratio_wh * 1.5:                                    # landscape picture for a tall window
        out['extend'] = '原图是横版，要改成竖版：以人物为中心，左右只保留人物和紧挨着的背景，向上补出天空或远景、向下补出地面，补出的部分顺着原有背景自然延续'
    elif r < ratio_wh / 1.5:
        out['extend'] = '原图太窄，要改宽：以人物为中心，上下只保留人物和紧挨着的背景，向左右补出背景，补出的部分顺着原有背景自然延续'
    elif r < ratio_wh * 0.97:
        out['extend'] = f'把画面向左右两边扩展到 {tgt} 的比例，扩展出的部分顺着原有背景自然延续'
    elif r > ratio_wh * 1.03:
        out['extend'] = f'把画面向上下扩展到 {tgt} 的比例，扩展出的部分顺着原有背景自然延续'
    return out


def facts(job, B, side, tpl, image=None):
    W, zones = _zones(job, B, side, tpl)
    x0, y0, x1, y1 = W.bounds
    wmm, hmm = x1 - x0, y1 - y0
    rat = _ratio(wmm, hmm)
    px = (int(math.ceil(wmm * PPM / 50) * 50), int(math.ceil(hmm * PPM / 50) * 50))
    cols, halftone = _colours(tpl, side)
    f = dict(side=side, window_mm=[round(wmm, 2), round(hmm, 2)], ratio=rat, px=px, zones=zones, colours=cols, halftone=halftone)
    if image:
        f['image'] = _image(image, wmm / hmm, rat)
    return f


def skeleton(f):
    cols = [c for c in f['colours'] if not c['optional']]
    n = len(cols)
    nn = CN_NUM[n] if n <= 10 else str(n)
    pal = '，'.join(f"{c['name']} {c['hex']}（{ROLE.get(c['tone'], '')}）" for c in cols)
    opt = [c for c in f['colours'] if c['optional']]
    front = f['side'] == 'front'
    lines = []
    lines.append('基于这张图修改。' + ('人物的造型、姿势、脸、发型、服装、武器保持不变' if front else '构图和〈人物、龙、云、山谷〉的造型保持不变') + '，只改下面这些：')
    k = 1
    lines.append(f'{k}. 〈原图有卡片装饰时才写这一条，否则删掉：〉去掉所有卡片装饰：〈外框、竖条、条码、斜纹、标题文字（图上的文字）、方框图标、x 标记、金色走线、地形线、底部白条〉，'
                 '全部去掉，原位置用周围的画面自然补全，不留残影。'); k += 1
    if f.get('image', {}).get('transparent_pct', 0) > 20:           # cut-out figure: the scene has to be painted
        lines.append(f'{k}. 背景：原图背景是空的，补一个完整的环境背景：〈和人物相关的场景，如龙、山体、建筑、云〉，铺满整个画面，'
                     '原图里人物身后已有的〈龙、建筑〉保留并接进新背景，人物在前景、背景在后面。')
    else:
        lines.append(f'{k}. 背景：原图的〈龙、山体、建筑、地面、云〉等环境全部保留，造型和位置不变，只按下面的配色重新平涂。')
    k += 1
    steps = '明暗过渡用' + '、'.join(c['name'] for c in cols if c['tone'] in ('mid', 'pale')) + '这两个平涂色块分层表现，' if f['halftone'] else ''
    lines.append(f'{k}. 配色只用{nn}个纯色平涂：{pal}。{steps}不要渐变、柔和阴影、发光、描边光晕、噪点和半透明。'); k += 1
    for c in opt:
        lines.append(f'   〈可选，需要时才写：〉{ROLE.get(c["tone"], "")}用{c["name"]} {c["hex"]} 平涂（这时负面提示里的颜色数加一）。')
    comp = f"{k}. 构图：竖版 {f['ratio'][0]}:{f['ratio'][1]}，至少 {f['px'][0]}×{f['px'][1]}。"
    if f.get('image', {}).get('extend'):
        comp += f['image']['extend'] + '。'
    if f['zones']:
        comp += '以下区域保持画面简单，只放背景、头发或衣摆，不要放脸、手和重要细节：'
        lines.append(comp)
        for z in f['zones']:
            lines.append(f"   - {z['where']}：从上往下 {z['top']}–{z['bottom']}%，从左往右 {z['left']}–{z['right']}%")
        lines.append('   ' + ('人物主体放在其余区域，脸放在没有列出的位置。' if front else '四边各留一点余量，主体不要贴边。'))
    else:
        lines.append(comp)
    k += 1
    lines.append(f'{k}. 线条清晰，色块边缘锐利，细节（眼睛、发丝、服装纹样）保持清楚。')
    lines.append(f'不要出现：{NEGATIVE}、上面{nn}种以外的颜色。')
    return '\n'.join(lines)


def check_wording(text):
    """words that make the image model draw card parts or circuits; slots left unfilled."""
    bad = [w for w in BANNED if w.lower() in text.lower()]
    slots = re.findall(r'〈[^〉]*〉', text)
    return bad, slots


def run(job, B, tpl, sides, images=(), out=None):
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    imgs = dict(zip(sides, images)) if images else {}
    blocks = []
    for s in sides:
        f = facts(job, B, s, tpl, imgs.get(s))
        head = f"## {'正面' if s == 'front' else '背面'}"
        meta = [f"窗口 {f['window_mm'][0]} × {f['window_mm'][1]} mm -> {f['ratio'][0]}:{f['ratio'][1]}, 目标 {f['px'][0]} x {f['px'][1]} px ({PPM} px/mm)",
                'zones: ' + '; '.join(f"{z['where']} {z['top']}-{z['bottom']}% / {z['left']}-{z['right']}% <- {','.join(map(str, z['ids']))}" for z in f['zones'])]
        if 'image' in f:
            im = f['image']
            pm = min(im['size'][0] / f['window_mm'][0], im['size'][1] / f['window_mm'][1])
            meta.append(f"image {im['size'][0]} x {im['size'][1]} px ({pm:.1f} px/mm after cover fit)"
                        + (f", {im['transparent_pct']}% transparent" if im.get('transparent_pct') else '') + (f" | {im['extend']}" if 'extend' in im else ''))
        blocks.append(head + '\n\n<!-- ' + ' | '.join(meta) + ' -->\n\n```\n' + skeleton(f) + '\n```\n')
    text = '\n'.join(blocks)
    if out:
        from pathlib import Path
        Path(out).write_text(text, encoding='utf8')
    print(text)
    print('Fill every 〈〉 slot after looking at the picture (delete the decoration line if it has none), then '
          '`prompt --check FILE`.  Never add PCB / printing / template words, nor say what goes in the simple areas.')
    return 0


def check(path):
    import sys
    from pathlib import Path
    sys.stdout.reconfigure(encoding='utf-8')
    text = Path(path).read_text(encoding='utf8')
    body = '\n'.join(re.findall(r'```\n(.*?)```', text, re.S)) or text
    bad, slots = check_wording(body)
    for w in bad:
        print('WARN wording:', w, '- the image model may draw it; describe only the picture')
    for s in slots:
        print('WARN slot not filled:', s)
    if not bad and not slots:
        print('OK')
    return 1 if bad or slots else 0
