"""`artpcb.py check-art`: look at the figure pictures before tracing them (a few seconds a side).

Per side it reports
  - resolution: picture pixels per board mm in the figure window (fine strokes of 0.15 mm need >= 25 px/mm), and
    whether the picture covers the whole window;
  - colours: share of each tone, and how much of the flat area is far from every prompt colour (gradients,
    textures, colours the image model added) - those areas get split into noisy blobs;
  - noise: specks smaller than the fab can show, per 100 mm2;
  - laminate colour (bare): used on purpose, or a few stray pixels that are ignored;
  - what the decoration will cover: the picture content under each element on top of the figure, flagged for
    text as in `build` (then look at the preview and move the text if it covers a face or hand).
A WARN line says what to ask the image model for.  Nothing is traced or written; exit code 0 always.
"""
import numpy as np, shapely as sh
from PIL import Image
from scipy import ndimage as nd
from . import template as T, render

GOOD_PPM, LOW_PPM = 25, 18          # px per mm: fine / acceptable / too low
OFF_DIST = 40                       # RGB distance from every prompt colour that counts as "off-palette"
OFF_WARN = 3.0                      # % of the flat area
SPECK_MM2 = 0.01                    # specks smaller than this vanish or blur on the board
SPECK_WARN = 600                    # specks per 100 mm2 (a busy, finely hatched figure that traced well had ~380)


def _dmin(rgb, tones):
    """distance of every pixel to the nearest prompt colour (all prototypes, before merging)."""
    P = np.array([p for ps in tones['rgb'].values() for p in ps], 'f')
    out = np.empty(rgb.shape[:2], 'f')
    for y in range(0, rgb.shape[0], 256):                   # in bands: the full (h, w, n) array is large
        a = rgb[y:y + 256].astype('f')
        out[y:y + 256] = np.sqrt(((a[:, :, None, :] - P[None, None]) ** 2).sum(-1).min(-1))
    return out


def _edges(cls):
    e = np.zeros(cls.shape, bool)
    e[:, 1:] |= cls[:, 1:] != cls[:, :-1]; e[:, :-1] |= cls[:, 1:] != cls[:, :-1]
    e[1:] |= cls[1:] != cls[:-1]; e[:-1] |= cls[1:] != cls[:-1]
    return e


def side_report(job, B, side, tpl):
    tones = tpl.c['tones']
    img = Image.open(job.src(side))
    rgba = np.asarray(img.convert('RGBA'))
    f = tpl.fig[side]
    W = T.window(B, side, tpl)
    M = T.Place((rgba.shape[1], rgba.shape[0]), W.bounds, f)
    ppm = M.ax
    warn, info = [], []
    # ---- resolution and placement
    need = (int(np.ceil((W.bounds[2] - W.bounds[0]) * GOOD_PPM)), int(np.ceil((W.bounds[3] - W.bounds[1]) * GOOD_PPM)))
    covers = sh.box(*M.extent).buffer(1e-6).covers(W)
    info.append(f'picture {rgba.shape[1]} x {rgba.shape[0]} px -> {ppm:.1f} px/mm in the figure window '
                f'({W.bounds[2] - W.bounds[0]:.1f} x {W.bounds[3] - W.bounds[1]:.1f} mm)')
    if ppm < LOW_PPM:
        warn.append(f'resolution too low ({ppm:.1f} px/mm): thin strokes and faces will be coarse; ask for at least {need[0]} x {need[1]} px')
    elif ppm < GOOD_PPM:
        warn.append(f'resolution is low ({ppm:.1f} px/mm, {GOOD_PPM} recommended): ask for {need[0]} x {need[1]} px or more if faces look coarse')
    if not covers:
        warn.append('the picture does not cover the whole figure window (check fit / scale / offset in figure settings)')
    # ---- colours (inside the window only)
    xa, ya = M.m2i(W.bounds[0], W.bounds[1]); xb, yb = M.m2i(W.bounds[2], W.bounds[3])
    x0, x1 = int(max(0, xa)), int(min(rgba.shape[1], xb)); y0, y1 = int(max(0, ya)), int(min(rgba.shape[0], yb))
    crop = rgba[y0:y1, x0:x1]
    cls = T._classify(crop, tones)
    win = render.mask(W, (x0 / ppm - M.bx / ppm, y0 / ppm - M.by / ppm, x1 / ppm - M.bx / ppm, y1 / ppm - M.by / ppm), ppm)
    win = np.asarray(Image.fromarray((win * 255).astype('u1')).resize((cls.shape[1], cls.shape[0]))) > 127
    opaque = crop[..., 3] >= 128
    area = win.sum() / ppm ** 2
    share = {n: round(100 * ((cls == c) & win).sum() / max(win.sum(), 1), 1) for n, c in (('dark', 0), *((v, k) for k, v in T.CLASS_TONE.items()))}
    info.append('tones % of the window: ' + ', '.join(f'{k} {v}' for k, v in share.items()))
    if (~opaque & win).mean() > 0.02:
        info.append(f'{100 * (~opaque & win).sum() / win.sum():.0f}% of the window is transparent (shows the template background)')
    dmin = _dmin(crop[..., :3], tones)
    flat = win & opaque & ~nd.binary_dilation(_edges(cls), iterations=2)        # away from anti-aliased borders
    off = 100 * ((dmin > OFF_DIST) & flat).sum() / max(flat.sum(), 1)
    info.append(f'off-palette (flat areas further than {OFF_DIST} from every prompt colour): {off:.1f}%')
    if off > OFF_WARN:
        warn.append(f'{off:.1f}% of the flat areas are not prompt colours (gradients, textures or extra colours): '
                    'ask the image model for flat areas in the prompt colours only')
    # ---- noise: specks too small to show
    sp_px = max(SPECK_MM2 * ppm ** 2, 2.5)                  # at low resolution single pixels are specks too
    n = 0
    for c in range(T.NCLS):
        lab, k = nd.label((cls == c) & win)
        if k:
            sz = np.bincount(lab.ravel())[1:]
            n += int((sz < sp_px).sum())
    dens = 100 * n / max(area, 1e-9)
    info.append(f'specks under {SPECK_MM2} mm2: {n} ({dens:.0f} per 100 mm2)')
    if dens > SPECK_WARN:
        warn.append(f'many tiny specks ({dens:.0f} per 100 mm2, noise or dithering): they vanish on the board or turn into dots; '
                    'ask for clean flat shapes')
    # ---- laminate colour
    if 'bare' in tones['rgb']:
        bp = np.array(tones['rgb']['bare'], 'f')
        near = (np.sqrt(((crop[..., None, :3].astype('f') - bp[None, None]) ** 2).sum(-1)).min(-1) < tones.get('bare_dist', 30)) & win
        if (cls == 4).any():
            info.append(f'laminate colour (bare) used: {(cls == 4).sum() / ppm ** 2:.1f} mm2')
        elif near.any():
            info.append(f'{near.sum()} px close to the laminate colour, too few to count (ignored, they take the nearest other tone)')
    # ---- what the decoration covers (picture content under each element on top of the figure)
    _, _, einfo = T.decoration(job, B, side, tpl)
    full = T._classify(rgba, tones)
    content = full > 0
    edge = _edges(full) & content
    box = (-M.bx / ppm, -M.by / ppm, (rgba.shape[1] - M.bx) / ppm, (rgba.shape[0] - M.by) / ppm)
    avg = (edge & content).sum() / max(content.sum(), 1) * ppm                  # mm of borders per mm2 of content
    occ = []
    for e in einfo:
        c = e.get('_clear')
        if c is None or c.is_empty:
            continue
        c = c.intersection(W)
        if c.is_empty:
            continue
        m = render.mask(c, box, ppm)
        m = np.asarray(Image.fromarray((m * 255).astype('u1')).resize((rgba.shape[1], rgba.shape[0]))) > 127
        h = (m & content).sum() / ppm ** 2
        if h < 0.05:
            continue
        ln = (m & edge).sum() / ppm
        occ.append(dict(id=e['id'], type=e['type'], hidden_mm2=round(h, 2), lines_mm=round(ln, 1),
                        flag=bool(e['type'] == 'text' and h >= T.OCC_FLAG['hidden_mm2'] and ln / h >= T.OCC_FLAG['density'] * avg)))
    occ.sort(key=lambda o: -o['lines_mm'])
    fl = [o for o in occ if o['flag']]
    if fl:
        warn.append('text will cover picture detail: ' + ', '.join(f'{o["id"]} {o["hidden_mm2"]} mm2' for o in fl) +
                    ' - if any of it is a face or hand, keep that place simple in the picture or move the text (elements.set)')
    return dict(side=side, px_per_mm=round(ppm, 1), info=info, warn=warn, occlusion=occ[:8])


def run(job, B, tpl, sides):
    from .lint import lint
    for w in lint(job, tpl):
        print('WARN config', w)
    for s in sides:
        if not job.c.get('sources', {}).get(s):
            print(f'== {s}: no picture'); continue
        r = side_report(job, B, s, tpl)
        print(f'== {s}')
        for line in r['info']:
            print('  ', line)
        if r['occlusion']:
            print('   decoration over the picture (most detail first): ' +
                  ', '.join(f'{o["id"]} {o["hidden_mm2"]} mm2' for o in r['occlusion'][:6]))
        for w in r['warn']:
            print('   WARN', w)
        if not r['warn']:
            print('   OK')
    return 0
