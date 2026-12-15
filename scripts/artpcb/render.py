"""Previews that simulate the finished board: mask over laminate, slightly lighter mask over copper, plated
openings, openings with no copper (the laminate itself), silk ink on top, protected primitives (QR placeholder) in
silk colour.  Copper is never painted as "black print": every colour comes from the layer stack of the chosen process.
flat=True: no anti-aliasing - every pixel is one of the finished colours, for checking the colour separation.
"""
import numpy as np, shapely as sh, fitz
from PIL import Image, ImageDraw, ImageFont

BG = (246, 246, 244)
FONTS = ['C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/arial.ttf', '/System/Library/Fonts/PingFang.ttc', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']


def font(size):
    for f in FONTS:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def svgpath(o):
    return ''.join('M' + ' '.join(f'{x:.4f},{y:.4f}' for x, y in r.coords[:-1]) + 'Z'
                   for p in sh.get_parts(o) if p.geom_type == 'Polygon' for r in [p.exterior, *p.interiors])


def mask(g, box, px):
    """anti-aliased coverage of geometry g inside box (mm) at px pixels per mm."""
    x0, y0, x1, y1 = box
    w, h = int(round((x1 - x0) * px)), int(round((y1 - y0) * px))
    if g.is_empty:
        return np.zeros((h, w), 'f')
    g = sh.clip_by_rect(g, x0 - .5, y0 - .5, x1 + .5, y1 + .5)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{x0} {y0} {x1 - x0} {y1 - y0}">'
           f'<rect x="{x0}" y="{y0}" width="100%" height="100%" fill="#000"/><path fill="#fff" fill-rule="evenodd" d="{svgpath(g)}"/></svg>')
    with fitz.open('svg', svg.encode()) as doc:
        pix = doc[0].get_pixmap(alpha=False, colorspace=fitz.csGRAY)
        a = np.frombuffer(pix.samples, 'u1').reshape(pix.height, pix.width).astype('f') / 255
    if a.shape != (h, w):
        a = np.asarray(Image.fromarray((a * 255).astype('u1')).resize((w, h)), dtype='f') / 255
    return a


def compose(job, B, side, L, box=None, px=40, flat=False):
    """simulated finished board (view of `side`), optionally only the mm box."""
    pal = job.palette
    box = box or (0, 0, B.W, B.H)
    m = (lambda g: (mask(g, box, px) >= .5).astype('f')[..., None]) if flat else (lambda g: mask(g, box, px)[..., None])
    b = m(B.board(side).difference(B.cuts(side)))
    c, o, s = (m(L[k]) for k in ('cu', 'op', 'si'))
    img = np.ones(b.shape[:2] + (3,)) * BG
    base = np.array(pal['mask_fr4']) * (1 - c) + np.array(pal['mask_cu']) * c
    img = img * (1 - b) + base * b
    opening = np.array(pal['metal']) * c + np.array(pal.get('fr4', (153, 187, 119))) * (1 - c)   # no copper: laminate
    img = img * (1 - o) + opening * o
    img = img * (1 - s) + np.array(pal['silk']) * s
    for p in B.protected:                           # existing fills are part of the finished look
        if p['side'] == side:
            layer_col = pal['silk'] if p['layer'] in (3, 4) else pal['metal'] if p['layer'] in (5, 6) else pal['mask_cu']
            q = m(B.view(side, p['geom_F']))
            img = img * (1 - q) + np.array(layer_col) * q
    return Image.fromarray(np.clip(img, 0, 255).astype('u1'))


def sheet(rows, out, title_size=30):
    """rows = [[(label, image), ...], ...] -> one PNG."""
    f = font(title_size)
    ims = []
    for tiles in rows:
        w = sum(t[1].width for t in tiles) + 16 * (len(tiles) - 1)
        h = max(t[1].height for t in tiles) + title_size + 14
        row = Image.new('RGB', (w, h), 'white'); x = 0
        for label, im in tiles:
            row.paste(im, (x, title_size + 14))
            ImageDraw.Draw(row).text((x + 6, 4), label, fill=(30, 30, 30), font=f)
            x += im.width + 16
        ims.append(row)
    sh_ = Image.new('RGB', (max(r.width for r in ims), sum(r.height + 14 for r in ims)), 'white'); y = 0
    for r in ims:
        sh_.paste(r, (0, y)); y += r.height + 14
    sh_.save(out)
    return sh_.size


MARK = dict(white=(255, 40, 40), gold=(255, 150, 0), bare=(255, 150, 0), web=(0, 230, 255), hidden=(255, 0, 220))


def marks(job, B, side, L, hidden, box=None, px=40):
    """the simulated board, dimmed, with marks: what is finer than the fab can promise (red = white/silk,
    orange = gold/bare openings, cyan = dark mask webs) and the figure hidden under each decoration element
    (magenta outline, labelled with the element id)."""
    from . import rules
    box = box or (0, 0, B.W, B.H)
    im = compose(job, B, side, L, box, px)
    a = np.asarray(im, 'f') * 0.6 + 50                                      # dim, so the marks stand out
    for k, g in rules.thin_layers(job, B, side, L).items():
        m = mask(g.buffer(0.03), box, px)[..., None]                       # grow a little: hairlines must be visible
        a = a * (1 - m) + np.array(MARK[k], 'f') * m
    lab = []
    for i, g in hidden.items():
        g = g if not isinstance(g, tuple) else g[0]
        m = 0.5 * mask(g, box, px)[..., None]
        a = a * (1 - m) + np.array(MARK['hidden'], 'f') * m
        if g.area >= 0.5:
            p = max(sh.get_parts(g), key=lambda q: q.area).representative_point()
            lab.append((i, (p.x - box[0]) * px, (p.y - box[1]) * px))
    im = Image.fromarray(np.clip(a, 0, 255).astype('u1'))
    d = ImageDraw.Draw(im)
    f = font(max(12, int(px * 0.4)))
    for i, x, y in lab:
        d.text((x, y), i, fill=(255, 255, 255), font=f, anchor='mm', stroke_width=2, stroke_fill=(120, 0, 100))
    return im
