"""Faction logos for the pass card (logo element, field `logo`): trace each source picture in assets/src once with
vtracer (binary, spline) and store the ink as assets/logo-<name>.wkb (picture pixels, y down; the wkb element scales
it into its fit box).  Run  python make_logos.py  after adding or changing a source picture.

Sources: name -> (file, how to find the ink).  'dark' = dark opaque pixels on a transparent / light ground,
'light' = light pixels on a black ground (grey counts as ink), 'alpha' = whatever is opaque (a white logo on a
transparent ground).
"""
import sys, re
from pathlib import Path
import numpy as np, shapely as sh, vtracer
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from artpcb.trace import subpaths

T = Path(__file__).resolve().parents[1]
SOURCES = {'endfield': ('logo-endfield.png', 'dark'), 'rhodes': ('logo-rhodes.png', 'light'),
           'hongshan': ('logo-hongshan.png', 'alpha', 'polygon')}   # straight strokes: keep corners sharp
UP = 4                                   # trace on a 4x bicubic upscale: smoother curves, same shapes
THR = {'dark': 128, 'light': 190, 'alpha': 128}  # 'light': grey (the bars under RHODES ISLAND) counts as ink


def ink(path, kind):
    im = Image.open(path).convert('RGBA'); a = np.asarray(im).astype(float)
    L = a[..., :3].mean(2); A = a[..., 3] / 255
    lum = L * A + 255 * (1 - A)          # composite on white
    if kind == 'light':
        lum = 255 - (L * A)              # composite on black, inverted: ink dark
    if kind == 'alpha':
        lum = 255 * (1 - A)              # opaque = ink
    m = lum < THR[kind]
    ys, xs = np.nonzero(m); pad = 4
    y0, y1, x0, x1 = max(ys.min() - pad, 0), ys.max() + pad + 1, max(xs.min() - pad, 0), xs.max() + pad + 1
    g = Image.fromarray(lum[y0:y1, x0:x1].clip(0, 255).astype('u1'))
    rs = Image.NEAREST if kind == 'alpha' else Image.BICUBIC   # small pixel-drawn logo: keep its corners square
    g = np.asarray(g.resize((g.width * UP, g.height * UP), rs)) < THR[kind]
    return g, m[y0:y1, x0:x1]


def trace(mask, mode='spline'):
    h, w = mask.shape
    rgba = np.dstack([np.where(mask, 0, 255).astype('u1')] * 3 + [np.full((h, w), 255, 'u1')])
    cfg = vtracer.Config(clustering='binary', mode=mode, filter_speckle=UP, corner_threshold=60,
                         length_threshold=4.0, splice_threshold=45, path_precision=3)
    svg = cfg.convert_pixels(rgba.tobytes(), w, h)
    shapes = []
    for m in re.finditer(r'<path d="([^"]+)"[^>]*?(?:transform="translate\(([-\d.]+),([-\d.]+)\)")?\s*/>', svg):
        tx, ty = float(m.group(2) or 0), float(m.group(3) or 0)
        g = sh.Polygon()
        for sp in subpaths(m.group(1)):
            if len(sp) >= 3:
                p = sh.Polygon(np.asarray(sp) + [tx, ty]).buffer(0)
                g = g.symmetric_difference(p)             # even-odd: inner rings are holes
        shapes.append(g)
    return sh.union_all(shapes)


def check(g, m):
    """traced shape back to the original pixel grid: share of pixels that disagree."""
    h, w = m.shape
    yy, xx = np.mgrid[0:h, 0:w] + 0.5
    inside = sh.contains_xy(g, (xx * UP).ravel(), (yy * UP).ravel()).reshape(h, w)
    return (inside != m).sum() / max(m.sum(), 1)


if __name__ == '__main__':
    for name, (f, kind, *mode) in SOURCES.items():
        up, m = ink(T / 'assets' / 'src' / f, kind)
        g = trace(up, *mode)
        g = sh.affinity.scale(g, 1 / UP, 1 / UP, origin=(0, 0)).simplify(0.05)
        print(name, 'pixels', m.shape, 'polygons', len(getattr(g, 'geoms', [g])), 'vertices', sh.get_num_coordinates(g),
              'mismatch %.2f%% of ink' % (100 * check(sh.affinity.scale(g, UP, UP, origin=(0, 0)), m)))
        (T / 'assets' / f'logo-{name}.wkb').write_bytes(g.wkb)
