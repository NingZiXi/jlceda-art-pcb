"""Optional figure effects: halftone dots between tones, and metal (gold) edge lines.

Ported in idea from PCB_lightgraph (https://github.com/tomatorigid/PCB_lightgraph, MIT, tomatorigid): its "global mesh"
halftone and its Canny "metal edge" stroke.  Here both act on the figure's coverage grids (board view, PPM px per mm,
classes 1 light / 2 white / 3 gold, dark = none) before they are contoured, so the process rules that run afterwards
see them like any other artwork.  Both are off unless the side's "figure" settings name them:

  "halftone": {"pitch": 0.5, "angle": 30, "lo": 0.12, "hi": 0.88, "bands": ["dark-light", "light-white"],
               "dist": 45, "open": 0.5, "min_dot": null, "shape": "round"}
      Pixels whose colour lies between two tone colours (on the dark -> light -> white line of the template's prompt
      colours, within "dist" RGB units of it) and is a real mixture (fraction between lo and hi) are drawn as a dot
      screen of the two tones instead of being snapped to one.  Thin strips (anti-aliased edges) narrower than "open" x
      pitch are left alone, so sharp drawing stays sharp.  Gold is never screened.  Dots smaller than the process
      minimum (silk_min for white dots, cu_min for light dots) are dropped, holes smaller than it are filled.
  "edges":    {"w": 0.15, "low": 40, "high": 90, "sigma": 0.7, "min_len": 1.5, "on": null, "method": "dark-side"}
      Brightness steps of the picture drawn as gold lines w mm wide, grown into the darker side only (white is never covered).  "dark-side" marks one line on the darker side
      of each step, so a thin dark ink line becomes one gold line; "canny" is PCB_lightgraph's Canny (two lines
      around a thin ink line).  low / high: hysteresis thresholds on the step (0-255 brightness); min_len: shorter
      chains (mm) are dropped; "on": only where the tones on both sides are among these (e.g. ["dark", "white"]);
      "exclude": boxes [x0, y0, x1, y1] in mm (view of the side) left without lines, e.g. the face so the eyes stay
      dark; "simplify": tolerance (mm, default 0.004) for the gold of a figure with edges - keeps the vertex count
      under the editor's limit.
"""
import numpy as np
from scipy import ndimage as nd
from .trace import PPM

ORDER = ('dark', 'light', 'white')


def _lum(rgb):
    rgb = rgb.astype('f')
    return (rgb[..., 0] * 11 + rgb[..., 1] * 16 + rgb[..., 2] * 5) / 32


def _anchors(tones):
    """prompt colour of dark / light / white: the first prototype of each class."""
    return {k: np.array(tones['rgb'][k][0], 'f') for k in ORDER}


def _grid(F, M, shape_img):
    """board grid px centre -> picture px (x, y), and the bounding slice of the grid the picture covers."""
    H, W = F[1].shape
    left, top, right, bottom = M.extent
    c0, c1 = max(0, int(left * PPM) - 1), min(W, int(np.ceil(right * PPM)) + 1)
    r0, r1 = max(0, int(top * PPM) - 1), min(H, int(np.ceil(bottom * PPM)) + 1)
    xs = (np.arange(c0, c1) + .5) / PPM * M.ax + M.bx - .5
    ys = (np.arange(r0, r1) + .5) / PPM * M.ay + M.by - .5
    yy, xx = np.meshgrid(ys, xs, indexing='ij')
    inside = (xx > -.5) & (yy > -.5) & (xx < shape_img[1] - .5) & (yy < shape_img[0] - .5)
    return (slice(r0, r1), slice(c0, c1)), yy, xx, inside


def _sample(a, yy, xx, order=1):
    return nd.map_coordinates(a, [yy, xx], order=order, mode='nearest')


# ------------------------------------------------------------------ halftone
def _band_fraction(rgb, A, a, b):
    """fraction of tone b in a mix of a and b, and distance of the colour from the a-b segment."""
    d = A[b] - A[a]
    v = rgb - A[a]
    f = np.clip((v * d).sum(-1) / (d * d).sum(), 0, 1)
    r = v - f[..., None] * d
    return f, np.sqrt((r * r).sum(-1))


def _screen(fa, yy_mm, xx_mm, pitch, angle, rmin_on, rmin_off, shape='round'):
    """coverage (0..1, anti-aliased) of the upper tone for a dot screen of local fraction fa."""
    t = np.deg2rad(angle)
    u = (xx_mm * np.cos(t) + yy_mm * np.sin(t)) / pitch
    v = (-xx_mm * np.sin(t) + yy_mm * np.cos(t)) / pitch
    du, dv = u - np.round(u), v - np.round(v)                    # to the cell centre (cell units)
    eu, ev = u - np.floor(u) - .5, v - np.floor(v) - .5           # to the cell corner
    if shape == 'square':
        dc = np.maximum(abs(du), abs(dv)); dk = np.maximum(abs(eu), abs(ev))
        k_on = np.sqrt(fa) / 2; k_off = np.sqrt(1 - fa) / 2
    else:
        dc = np.hypot(du, dv); dk = np.hypot(eu, ev)
        k_on = np.sqrt(fa / np.pi); k_off = np.sqrt((1 - fa) / np.pi)
    px = pitch * PPM                                              # cell size in grid px
    small = fa <= .5
    r_on = np.where(k_on * pitch < rmin_on, -1.0, k_on)           # dot too small: no dot
    on = np.clip((r_on - dc) * px + .5, 0, 1)                     # upper-tone dot at the centre
    r_off = np.where(k_off * pitch < rmin_off, -1.0, k_off)       # hole too small: filled
    off = 1 - np.clip((r_off - dk) * px + .5, 0, 1)               # lower-tone hole at the corner
    return np.where(small, on, off)


def halftone(F, rgba, cls_src, M, tones, cfg, rules):
    hp = {**dict(pitch=0.5, angle=30, lo=0.12, hi=0.88, bands=['dark-light', 'light-white'], dist=45, open=0.5,
                 min_dot=None, shape='round'), **cfg}
    A = _anchors(tones)
    rgb = nd.gaussian_filter(rgba[..., :3].astype('f'), (0.6, 0.6, 0))
    solid = rgba[..., 3] >= 128 if rgba.shape[-1] == 4 else np.ones(rgb.shape[:2], bool)
    win, yy, xx, inside = _grid(F, M, rgb.shape)
    ymm = (np.arange(win[0].start, win[0].stop) + .5)[:, None] / PPM + 0 * xx
    xmm = (np.arange(win[1].start, win[1].stop) + .5)[None, :] / PPM + 0 * yy
    taken = np.zeros(yy.shape, bool)
    info = {}
    for band in hp['bands']:
        a, b = band.split('-')
        f, dist = _band_fraction(rgb, A, a, b)
        R = (f > hp['lo']) & (f < hp['hi']) & (dist < hp['dist']) & (cls_src != 3) & solid
        rad = max(1, int(round(hp['open'] * hp['pitch'] * M.ax / 2)))
        st = np.hypot(*np.mgrid[-rad:rad + 1, -rad:rad + 1]) <= rad
        R = nd.binary_opening(R, st)
        if not R.any():
            info[band] = 0.0
            continue
        s = hp['pitch'] * M.ax * 0.5                              # cell-average the fraction inside the region
        num, den = nd.gaussian_filter(f * R, s), nd.gaussian_filter(R.astype('f'), s)
        fa_src = np.where(den > 1e-3, num / np.maximum(den, 1e-3), 0)
        Rg = (_sample(R.astype('f'), yy, xx, 0) > .5) & inside & ~taken
        fa = np.clip(_sample(fa_src, yy, xx, 1), 0, 1)
        upper_is_white = b == 'white'
        rmin_on = (hp['min_dot'] or (rules['silk_min'] if upper_is_white else rules['cu_min'])) / 2
        rmin_off = (hp['min_dot'] or (rules['silk_min'] if upper_is_white else rules['cu_min'])) / 2
        cov = _screen(fa, ymm, xmm, hp['pitch'], hp['angle'], rmin_on, rmin_off, hp['shape'])
        lower = {'dark': None, 'light': 1, 'white': 2}
        for k in (1, 2, 3):
            blk = F[k][win]
            val = np.zeros_like(blk)
            if lower[b] == k:
                val = cov
            elif lower[a] == k:
                val = 1 - cov
            blk[Rg] = val[Rg]
        taken |= Rg
        info[band] = round(float(Rg.sum()) / PPM ** 2, 1)
    return F, {'halftone_mm2': info}


# ------------------------------------------------------------------ metal edges
def canny(L, low, high, sigma):
    g = nd.gaussian_filter(L, sigma) if sigma else L
    gx, gy = nd.sobel(g, 1) / 4, nd.sobel(g, 0) / 4
    mag = np.hypot(gx, gy)
    ang = (np.rad2deg(np.arctan2(gy, gx)) + 180) % 180
    q = ((ang + 22.5) // 45).astype(int) % 4                       # 0: E-W gradient, 1: diag, 2: N-S, 3: anti-diag
    nb = {0: ((0, 1), (0, -1)), 1: ((1, 1), (-1, -1)), 2: ((1, 0), (-1, 0)), 3: ((1, -1), (-1, 1))}
    P = np.pad(mag, 1)
    keep = np.zeros(mag.shape, bool)
    h, w = mag.shape
    for k, ((ay, ax), (by, bx)) in nb.items():
        m = q == k
        n1 = P[1 + ay:1 + ay + h, 1 + ax:1 + ax + w]
        n2 = P[1 + by:1 + by + h, 1 + bx:1 + bx + w]
        keep |= m & (mag >= n1) & (mag >= n2)
    weak = keep & (mag >= low)
    lab, n = nd.label(weak, np.ones((3, 3)))
    if not n:
        return weak
    strong = np.zeros(n + 1, bool)
    strong[np.unique(lab[keep & (mag >= high)])] = True
    strong[0] = False
    return strong[lab]


def dark_side(L, low, high, sigma):
    """1 px wide boundaries on the darker side of each brightness step (a thin dark ink line gives one line, not two)."""
    g = nd.gaussian_filter(L, sigma) if sigma else L
    step = nd.grey_dilation(g, footprint=np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], bool)) - g
    weak = step >= low
    lab, n = nd.label(weak, np.ones((3, 3)))
    if not n:
        return weak
    strong = np.zeros(n + 1, bool)
    strong[np.unique(lab[step >= high])] = True
    strong[0] = False
    return strong[lab]


def edges(F, rgba, cls_src, M, tones, cfg, rules):
    ep = {**dict(w=0.15, low=40, high=90, sigma=0.7, min_len=2.0, on=None, method='dark-side', exclude=[]), **cfg}
    L = _lum(rgba[..., :3])
    E = (canny if ep['method'] == 'canny' else dark_side)(L, ep['low'], ep['high'], ep['sigma'])
    if rgba.shape[-1] == 4:
        E &= rgba[..., 3] >= 128
    E &= cls_src != 3
    if ep['on']:
        ok = [ORDER.index(t) for t in ep['on']]
        c = cls_src.astype(int)
        lo_ = nd.minimum_filter(np.where(c == 3, 9, c), 5)
        hi_ = nd.maximum_filter(np.where(c == 3, -1, c), 5)
        E &= np.isin(lo_, ok) & np.isin(hi_, ok)
    lab, n = nd.label(E, np.ones((3, 3)))
    if n:
        cnt = np.bincount(lab.ravel())
        good = cnt >= ep['min_len'] * M.ax; good[0] = False
        E = good[lab]
    # grow the line w mm into the darker side only (never onto the brighter tone it outlines)
    k = max(1, int(round(ep['w'] * M.ax)))
    disk = np.hypot(*np.mgrid[-k:k + 1, -k:k + 1]) <= k
    dark = nd.grey_dilation(L, footprint=disk) - L >= ep['low']      # within w of a brighter pixel
    Ew = nd.binary_dilation(E, disk, iterations=1) & dark & (cls_src != 3)
    Ew = nd.gaussian_filter(Ew.astype('f'), 0.7)                     # smoother outline, fewer vertices later
    win, yy, xx, inside = _grid(F, M, E.shape)
    cov = np.clip((_sample(Ew, yy, xx, 1) - .5) * 3 + .5, 0, 1) * inside
    for x0, y0, x1, y1 in ep['exclude']:                              # boxes (mm, view of the side) kept free of lines
        r0, r1 = int(y0 * PPM) - win[0].start, int(np.ceil(y1 * PPM)) - win[0].start
        c0, c1 = int(x0 * PPM) - win[1].start, int(np.ceil(x1 * PPM)) - win[1].start
        cov[max(r0, 0):max(r1, 0), max(c0, 0):max(c1, 0)] = 0
    if not cov.any():
        return F, {'edge_mm': 0.0}
    cov = np.minimum(cov, 1 - nd.maximum_filter(F[2][win], 3))    # white stays white, 0.02 mm apart (fewer vertices later)
    F[3][win] = np.maximum(F[3][win], cov)
    for k_ in (1, 2):
        F[k_][win] = F[k_][win] * (1 - cov)
    return F, {'edge_mm': round(float(E.sum()) / M.ax, 1)}


def apply(F, rgba, cls_src, M, tones, f, rules):
    info = {}
    on = lambda k: f.get(k) not in (None, False)
    if on('halftone'):
        F, i = halftone(F, rgba, cls_src, M, tones, f['halftone'] if isinstance(f['halftone'], dict) else {}, rules)
        info.update(i)
    if on('edges'):
        F, i = edges(F, rgba, cls_src, M, tones, f['edges'] if isinstance(f['edges'], dict) else {}, rules)
        info.update(i)
    return F, info
