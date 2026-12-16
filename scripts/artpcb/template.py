"""Templates: a reusable card (outline, frame, decoration) where only the figure changes.

  templates/<name>/template.json   process, tones, fields, figure windows, decoration elements per side
  templates/<name>/board/          board.json + outline.gko of the outline the template was drawn for
  templates/<name>/README.md       what the template looks like and how to brief the image model

A job selects a template with  "template": "<name>"  in artpcb.json and only supplies the figure pictures plus what
differs on this board:

  "fields":   {"name1": "CHEN", ...}                 text that goes into {placeholders} of text elements
  "figure":   {"front": {"scale": 1.1, "offset": [0, -3], "anchor": [0.5, 0.3]}}   placing the picture
  "elements": {"back": {"remove": ["circ-top-r"],    ids of template elements to drop
                        "set": {"title1": {"cap": 3.4}},    per-element overrides (merged into the element)
                        "add": [{"type": "bus", ...}]}}     extra elements (painted after the template's)

Element types (all mm in the view of the side, y down; "tone" is light | white | gold | bare | dark;
bare = mask opened with no copper: the laminate itself shows, a fifth colour):
  border inset (mm in from the real outline and cut-outs), w: a frame line that follows the board's shape
  rect   box [x0,y0,x1,y1], chamfer (mm or [tl,tr,br,bl]), w (outline width; omit for filled)
  poly   pts                     line   pts, w             xmark  c, size, w, gap
  hatch  box, pitch, w, slant (x shift per mm of height), orient "h" | "v"
  barcode box, seed, unit, orient "h" (bars stacked along y) | "v"
  text   text (may hold {field}), x, top, cap, stretch, max_w (shrink to fit), width (exact), font (file; e.g. msyhbd.ttc for Chinese),
         backing {"tone": "light", "pad": [x, y]}: a highlight box behind the text
         rot 0 | 90 | 270 (90: reads bottom->top, top = bottom end; 270: reads top->bottom, top = top end; x = left edge)
  target c, r, w, tick (length outside the ring), gap (ticks start this far inside), dot (centre dot diameter)
  circle c, d, w (omit w for a filled disc)
  wkb    file (relative to the template folder, or the job folder for elements a job adds; may hold {field}, an empty
         field draws nothing), fit [x0,y0,x1,y1] optional: scaled to fit the box, centred
         (align "bottom" | "top": sits on that edge of the box instead - keeps the gap to text below fixed) (logos)
  qr_frame  gap, w, corner_w, corner_len, chamfer      (frames the real protected QR fill)
  trace  pts, w, start / end: ring | pad | square | smd | via
  bus    start, path [[dir, len], ...] (dir E W N S NE NW SE SW), n, pitch, side left|right, w,
         start_cap, end_caps [cycled], end_stagger (odd lines longer by this, negative = shorter),
         start_stagger (line i starts i x this further along the first leg)
Common keys: id, under (true: background - the figure covers it instead of the other way round), clear (figure kept this far away, default 0.15; text 0.25), gap (earlier decoration kept this far away),
             plate (dark plate behind the element: a pad in mm around it, or a box) - use it when text sits on a busy figure.
Elements are painted in order: a later element covers earlier ones.
"""
import json, math, re, time, copy
from pathlib import Path
import numpy as np, shapely as sh
from shapely.affinity import affine_transform as T
from PIL import Image, ImageDraw
from scipy import ndimage as nd
import vtracer
from . import lettering, rules, effects
from .trace import Shaper, subpaths, PPM, PAINT

ROOT = Path(__file__).resolve().parents[2] / 'templates'
TONES = ('light', 'white', 'gold', 'bare')
CLASS_TONE = {1: 'light', 2: 'white', 3: 'gold', 4: 'bare'}   # class 0 = dark (nothing)
NCLS = 5
DIRS = dict(E=(1, 0), W=(-1, 0), N=(0, -1), S=(0, 1), NE=(1, -1), NW=(-1, -1), SE=(1, 1), SW=(-1, 1))


def tdir(name):
    p = Path(name)
    if not p.is_absolute():
        p = ROOT / name
    if not (p / 'template.json').exists():
        raise SystemExit(f'template not found: {p}  (available: {sorted(q.name for q in ROOT.iterdir() if (q / "template.json").exists())})')
    return p


class Template:
    def __init__(self, name, job=None):
        self.dir = tdir(name)
        self.c = json.loads((self.dir / 'template.json').read_text(encoding='utf8'))
        self.job = job
        jc = job.c if job else {}
        self.fields = dict(self.c.get('fields', {}), **jc.get('fields', {}))
        self.fig = {s: dict(self.c['sides'][s].get('figure', {}), **jc.get('figure', {}).get(s, {})) for s in ('front', 'back')}

    def elements(self, side):
        els = copy.deepcopy(self.c['sides'][side].get('elements', []))
        for e in els:
            e.setdefault('_base', str(self.dir))
        ov = (self.job.c.get('elements', {}) if self.job else {}).get(side, {})
        drop = set(ov.get('remove', []))
        out = []
        for e in els:
            if e.get('id') in drop:
                continue
            e.update(ov.get('set', {}).get(e.get('id'), {}))
            out.append(e)
        return out + copy.deepcopy(ov.get('add', []))

    def check_board(self, B):
        """the job's real board must be the outline the template was drawn for."""
        ref = json.loads((self.dir / 'board' / 'size.json').read_text())
        bad = []
        if abs(B.W - ref['W']) > 0.05 or abs(B.H - ref['H']) > 0.05:
            bad.append(f'board is {B.W:.2f} x {B.H:.2f} mm, template expects {ref["W"]} x {ref["H"]}')
        cuts = [[round(v, 2) for v in q.bounds] for q in sh.get_parts(B.cut_F)]
        if len(cuts) != len(ref['cuts']) or any(max(abs(a - b) for a, b in zip(c, r)) > 0.1 for c, r in zip(sorted(cuts), sorted(ref['cuts']))):
            bad.append(f'cut-outs {cuts} differ from the template {ref["cuts"]}')
        return bad


# ------------------------------------------------------------------ element geometry
def _box(b, chamfer=0):
    x0, y0, x1, y1 = b
    c = chamfer if isinstance(chamfer, (list, tuple)) else [chamfer] * 4
    if not any(c):
        return sh.box(x0, y0, x1, y1)
    tl, tr, br, bl = c
    return sh.Polygon([(x0 + tl, y0), (x1 - tr, y0), (x1, y0 + tr), (x1, y1 - br), (x1 - br, y1), (x0 + bl, y1), (x0, y1 - bl), (x0, y0 + tl)])


def _stroke(pts, w):
    return sh.LineString(pts).buffer(w / 2, cap_style='flat', join_style='mitre', mitre_limit=3)


def _hatch(box, pitch, w, slant, orient='h'):
    x0, y0, x1, y1 = box
    if orient == 'v':                                       # build in swapped axes, swap back
        x0, y0, x1, y1 = y0, x0, y1, x1
    h = y1 - y0
    n = int((x1 - x0) / pitch) + 4
    c0 = x0 - 2 * pitch + pitch / 2
    ps = [sh.Polygon([(c - w / 2 + slant * h / 2, y0), (c + w / 2 + slant * h / 2, y0), (c + w / 2 - slant * h / 2, y1), (c - w / 2 - slant * h / 2, y1)])
          for c in (c0 + i * pitch for i in range(n))]
    g = sh.union_all(ps).intersection(sh.box(x0, y0, x1, y1))
    g = sh.union_all([q for q in sh.get_parts(g) if q.area > 0.3 * w * h])
    return T(g, [0, 1, 1, 0, 0, 0]) if orient == 'v' else g


def _barcode(box, seed=1, unit=0.13, orient='h'):
    x0, y0, x1, y1 = box
    if orient == 'v':
        x0, y0, x1, y1 = y0, x0, y1, x1
    rng = np.random.default_rng(seed)
    bars, y = [], y0
    while True:
        b = unit * rng.choice([1, 1, 2, 2, 3, 4])
        if y + b > y1:
            break
        bars.append(sh.box(x0, y, x1, y + b))
        y += b + unit * rng.choice([1, 1, 2, 3])
    g = sh.union_all(bars)
    return T(g, [0, 1, 1, 0, 0, 0]) if orient == 'v' else g


def _xmark(c, size, w, gap):
    cx, cy = c
    s = size / 2
    arms = [((cx - s, cy - s), (cx - gap, cy - gap)), ((cx + s, cy - s), (cx + gap, cy - gap)),
            ((cx - s, cy + s), (cx - gap, cy + gap)), ((cx + s, cy + s), (cx + gap, cy + gap))]
    return sh.union_all([sh.LineString(a).buffer(w / 2, cap_style='round') for a in arms])


def _text(job, e, fields):
    s = e['text'].format_map(fields)
    if not s.strip():
        return sh.Polygon()
    cap = e['cap']
    g = lettering.text_geom(job, s, 0, 0, cap, e.get('font'))  # baseline y=0, glyphs above (y<0)
    gx0, gy0, gx1, gy1 = g.bounds
    sx = e.get('stretch', 1.0)
    if e.get('width'):
        sx = e['width'] / (gx1 - gx0)
    elif e.get('max_w') and (gx1 - gx0) * sx > e['max_w']:
        sx = e['max_w'] / (gx1 - gx0)
    g = T(g, [sx, 0, 0, 1, -gx0 * sx, 0])                     # left edge at x=0
    if e.get('rot', 0) == 90:                                  # reads bottom -> top; x = left edge of the glyph block, top = bottom end
        # (u, v) -> (v, -u): reading direction goes up, glyph tops point left; then shift into place
        return T(g, [0, 1, -1, 0, e['x'] + cap, e['top']])
    if e.get('rot', 0) == 270:                                 # reads top -> bottom; glyph tops point right
        return T(g, [0, -1, 1, 0, e['x'], e['top']])
    return T(g, [1, 0, 0, 1, e['x'], e['top'] + cap])


def _caps(p, q, kind, sizes):
    """end decoration at p (q = the previous point of the trace)."""
    p, q = np.asarray(p, 'f'), np.asarray(q, 'f')
    ring_d, ring_hole, pad_d, sq, smd_l, smd_w = sizes
    if kind == 'ring':
        return sh.Point(p).buffer(ring_d / 2, quad_segs=16), sh.Point(p).buffer(ring_hole / 2, quad_segs=12)
    if kind == 'via':
        return sh.Point(p).buffer(ring_d / 2 * 0.92, quad_segs=16), sh.Point(p).buffer(ring_hole / 2 * 0.85, quad_segs=12)
    if kind == 'pad':
        return sh.Point(p).buffer(pad_d / 2, quad_segs=16), None
    if kind == 'square':
        return sh.box(p[0] - sq / 2, p[1] - sq / 2, p[0] + sq / 2, p[1] + sq / 2), None
    if kind == 'smd':
        d = (p - q) / max(np.hypot(*(p - q)), 1e-9); n = np.array([-d[1], d[0]])
        a, b = p, p - d * smd_l
        return sh.Polygon([tuple(a + n * smd_w / 2), tuple(a - n * smd_w / 2), tuple(b - n * smd_w / 2), tuple(b + n * smd_w / 2)]), None
    return None, None


SIZES = (0.70, 0.34, 0.70, 0.55, 0.50, 0.32)


def _trace(pts, w, start=None, end=None):
    g, holes = [_stroke(pts, w)], []
    for kind, p, q in ((start, pts[0], pts[1]), (end, pts[-1], pts[-2])):
        a, h = _caps(p, q, kind, SIZES)
        if a is not None:
            g.append(a)
        if h is not None:
            holes.append(h)
    g = sh.union_all(g)
    return g.difference(sh.union_all(holes)) if holes else g


def _bus(e):
    """n parallel traces following one 45-degree path, spaced `pitch` apart (nested bends keep the spacing)."""
    P = [np.asarray(e['start'], 'f')]
    for d, L in e['path']:
        v = np.asarray(DIRS[d], 'f'); v /= np.hypot(*v)
        P.append(P[-1] + v * L)
    base = sh.LineString([tuple(p) for p in P])
    n, pitch = e.get('n', 1), e.get('pitch', 0.7)
    sgn = 1 if e.get('side', 'right') == 'right' else -1     # side as seen on the board (y down): shapely's positive offset
    caps = e.get('end_caps', ['ring'])
    out = []
    for i in range(n):
        ln = base if i == 0 else base.offset_curve(sgn * i * pitch, join_style='mitre', mitre_limit=5)
        c = np.asarray(ln.coords, 'f')
        ss = e.get('start_stagger', 0) * i                  # line i starts this much further along (rings step down)
        if ss:
            d0 = c[1] - c[0]; L0 = np.hypot(*d0)
            c[0] = c[0] + d0 / L0 * min(ss, L0 - 0.3)
        st = e.get('end_stagger', 0) * (i % 2)
        if st:
            d = c[-1] - c[-2]; d /= np.hypot(*d)
            c[-1] = c[-1] + d * st
        out.append(_trace([tuple(p) for p in c], e.get('w', 0.25), e.get('start_cap'), caps[i % len(caps)]))
    return sh.union_all(out)


def _qr_frame(B, side, e):
    qs = [p for p in B.protected if p['side'] == side]
    if not qs:
        return sh.Polygon()
    x0, y0, x1, y1 = sh.union_all([B.view(side, p['geom_F']) for p in qs]).bounds
    g, w, cw, cl, ch = e.get('gap', 0.45), e.get('w', 0.22), e.get('corner_w', 0.40), e.get('corner_len', 0.9), e.get('chamfer', 0.2)
    ring = sh.box(x0 - g - w, y0 - g - w, x1 + g + w, y1 + g + w).difference(sh.box(x0 - g, y0 - g, x1 + g, y1 + g))
    X0, Y0, X1, Y1 = x0 - g - cw, y0 - g - cw, x1 + g + cw, y1 + g + cw
    corners = [sh.Polygon([(cx + sx * ch, cy), (cx + sx * cl, cy), (cx + sx * cl, cy + sy * cw), (cx + sx * cw, cy + sy * cw),
                           (cx + sx * cw, cy + sy * cl), (cx, cy + sy * cl), (cx, cy + sy * ch)]).buffer(0)
               for cx, cy, sx, sy in ((X0, Y0, 1, 1), (X1, Y0, -1, 1), (X0, Y1, 1, -1), (X1, Y1, -1, -1))]
    return sh.union_all([ring] + corners).difference(sh.box(x0 - g, y0 - g, x1 + g, y1 + g))


def geom(job, B, side, e, fields):
    t = e['type']
    if t == 'rect':
        g = _box(e['box'], e.get('chamfer', 0))
        if e.get('w'):
            g = g.difference(g.buffer(-e['w'], join_style='mitre'))
        return g
    if t == 'border':
        a = B.board(side)
        cut = B.cuts(side)
        inset, w = e.get('inset', 0.8), e.get('w', 0.3)
        o = a.buffer(-inset, join_style='mitre')
        i = a.buffer(-inset - w, join_style='mitre')
        if not cut.is_empty:
            o, i = o.difference(cut.buffer(inset, join_style='mitre')), i.difference(cut.buffer(inset + w, join_style='mitre'))
        return o.difference(i)
    if t == 'poly':
        return sh.Polygon(e['pts']).buffer(0)
    if t == 'line':
        return _stroke(e['pts'], e['w'])
    if t == 'hatch':
        return _hatch(e['box'], e['pitch'], e['w'], e.get('slant', 0.9), e.get('orient', 'h'))
    if t == 'barcode':
        return _barcode(e['box'], e.get('seed', 1), e.get('unit', 0.13), e.get('orient', 'h'))
    if t == 'xmark':
        return _xmark(e['c'], e.get('size', 1.3), e.get('w', 0.18), e.get('gap', 0.22))
    if t == 'text':
        return _text(job, e, fields)
    if t == 'qr_frame':
        return _qr_frame(B, side, e)
    if t == 'trace':
        return _trace(e['pts'], e.get('w', 0.25), e.get('start'), e.get('end'))
    if t == 'bus':
        return _bus(e)
    if t == 'target':
        (cx, cy), r, w = e['c'], e.get('r', 1.0), e.get('w', 0.2)
        ring = sh.Point(cx, cy).buffer(r + w / 2, quad_segs=24).difference(sh.Point(cx, cy).buffer(r - w / 2, quad_segs=24))
        a, b = r - e.get('gap', 0.35), r + e.get('tick', 0.45)
        ticks = [_stroke([(cx + dx * a, cy + dy * a), (cx + dx * b, cy + dy * b)], w) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        parts = [ring] + ticks
        if e.get('dot'):
            parts.append(sh.Point(cx, cy).buffer(e['dot'] / 2, quad_segs=16))
        return sh.union_all(parts)
    if t == 'circle':
        c = sh.Point(*e['c']).buffer(e['d'] / 2, quad_segs=24)
        return c.difference(c.buffer(-e['w'])) if e.get('w') else c
    if t == 'wkb':
        f = e.get('file') or ''
        if any(not fields.get(n) for n in re.findall(r'\{(\w+)\}', f)):   # "assets/logo-{logo}.wkb" with logo "" = none
            return sh.Polygon()
        f = f.format_map(fields)
        if not f:
            return sh.Polygon()
        q = Path(f); q = q if q.is_absolute() else Path(e.get('_base', job.dir)) / q
        if not q.exists():
            alt = sorted(x.name for x in q.parent.glob('*.wkb')) if q.parent.exists() else []
            raise SystemExit(f'{side} {e.get("id")}: {q.name} not found (fields: {e.get("file")}; available in {q.parent.name}: {alt})')
        g = sh.from_wkb(q.read_bytes())
        if e.get('fit') and not g.is_empty:
            x0, y0, x1, y1 = e['fit']; a0, b0, a1, b1 = g.bounds
            k = min((x1 - x0) / (a1 - a0), (y1 - y0) / (b1 - b0))
            dy = {'top': y0 - b0 * k, 'bottom': y1 - b1 * k}.get(e.get('align'), (y0 + y1) / 2 - (b0 + b1) / 2 * k)
            g = T(g, [k, 0, 0, k, (x0 + x1) / 2 - (a0 + a1) / 2 * k, dy])
        return g
    raise SystemExit(f'unknown template element type {t!r}')


DEFAULT_TONE = dict(text='white', barcode='white', xmark='white', trace='light', bus='light', target='gold')


def decoration(job, B, side, tpl, under=False):
    """-> (tone layers of the decoration, area the figure must stay out of, element info).
    under=True: only the background elements (no clearance - the figure covers them)."""
    lay = {k: sh.Polygon() for k in TONES}
    clear, info = [], []
    for e in tpl.elements(side):
        if bool(e.get('under')) != under:
            continue
        g = geom(job, B, side, e, tpl.fields)
        if g.is_empty:
            continue
        tone = e.get('tone', DEFAULT_TONE.get(e['type'], 'light'))
        bk = e.get('backing')
        if bk:
            px_, py_ = bk.get('pad', [0.25, 0.2]); x0, y0, x1, y1 = g.bounds
            hb = sh.box(x0 - px_, y0 - py_, x1 + px_, y1 + py_)
            for k in TONES:
                lay[k] = lay[k].difference(hb)
            lay[bk.get('tone', 'light')] = lay[bk.get('tone', 'light')].union(hb.difference(g.buffer(bk.get('gap', 0.12))))
        gap = e.get('gap', 0.0)
        cut = g.buffer(gap, join_style='mitre') if gap else g
        for k in TONES:
            lay[k] = lay[k].difference(cut)
        if tone in lay:
            lay[tone] = lay[tone].union(g)
        mine = []                                            # what this element keeps the figure out of
        if not under:
            mine.append(g.buffer(e.get('clear', 0.25 if e['type'] == 'text' else 0.15), quad_segs=4))
            if bk:
                mine.append(hb.buffer(0.15, join_style='mitre'))
        pl = e.get('plate')                                  # dark plate behind the element: pad (mm) or a box
        if pl is not None and pl is not False:
            x0, y0, x1, y1 = g.bounds
            mine.append(sh.box(x0 - pl, y0 - pl, x1 + pl, y1 + pl) if isinstance(pl, (int, float)) else sh.box(*pl))
        clear += mine
        info.append(dict(id=e.get('id'), type=e['type'], tone=tone, under=under, bounds=[round(v, 2) for v in g.bounds],
                         _clear=sh.union_all(mine) if mine else None))
    return lay, sh.union_all(clear) if clear else sh.Polygon(), info


def window(B, side, tpl):
    """board area where the figure may appear (template window minus plates)."""
    f = tpl.fig[side]
    w = f.get('window', 'board')
    W = B.board(side) if w == 'board' else (sh.box(*w) if len(w) == 4 and not isinstance(w[0], (list, tuple)) else sh.Polygon(w))
    W = W.intersection(B.board(side))
    for p in f.get('plates', []):
        W = W.difference(sh.box(*p) if not isinstance(p[0], (list, tuple)) else sh.Polygon(p))
    return W


# ------------------------------------------------------------------ figure: picture -> tone layers
class Place:
    """picture px <-> board mm for the figure placement (scale, anchor, offset, fit)."""

    def __init__(self, img_size, win_bounds, f):
        iw, ih = img_size
        x0, y0, x1, y1 = win_bounds
        W, H = x1 - x0, y1 - y0
        k = (min if f.get('fit', 'cover') == 'cover' else max)(iw / W, ih / H) / f.get('scale', 1.0)
        ew, eh = iw / k, ih / k
        ax, ay = f.get('anchor', [0.5, 0.5])
        dx, dy = f.get('offset', [0, 0])
        left, top = x0 + (W - ew) * ax + dx, y0 + (H - eh) * ay + dy
        self.ax = self.ay = k
        self.bx, self.by = -left * k, -top * k
        self.extent = (left, top, left + ew, top + eh)

    def m2i(self, x, y):
        return x * self.ax + self.bx, y * self.ay + self.by


def _classify(rgba, tones):
    a = rgba[..., :3].astype('f')
    protos, labs = [], []
    order = dict(dark=0, light=1, white=2, gold=3, bare=4)
    merge = tones.get('merge', {})
    for name, ps in tones['rgb'].items():
        k = order[merge.get(name, name)]
        for p in ps:
            protos.append(p); labs.append(k)
    P = np.array(protos, 'f')
    d = ((a[:, :, None, :] - P[None, None]) ** 2).sum(-1)
    isb = np.array(labs) == 4
    if isb.any():                       # bare (laminate colour) only when really that colour, and used on purpose
        near = d[..., isb].min(-1) < tones.get('bare_dist', 30) ** 2
        if near.mean() < tones.get('bare_min_frac', 0.002):
            near[:] = False
        d[..., isb] = np.where(near[..., None], d[..., isb], np.inf)
    cls = np.array(labs, 'u1')[d.argmin(-1)]
    if tones.get('gold_rule', True):
        R, G, Bc = a[..., 0], a[..., 1], a[..., 2]
        cls[(R - Bc > 45) & (R > 110) & (R >= G - 10)] = 3
    if rgba.shape[-1] == 4:
        cls[rgba[..., 3] < 128] = 0
    return cls


def _smooth_up(cls, U, sigma):
    oh = np.stack([nd.gaussian_filter((cls == k).astype('f'), sigma) for k in range(NCLS)])
    return np.stack([nd.zoom(o, U, order=1) for o in oh]).argmax(0).astype('u1')


def _islands(cls, amin_px):
    small = np.zeros(cls.shape, bool)
    for k in range(NCLS):
        lab, n = nd.label(cls == k)
        if n:
            cnt = np.bincount(lab.ravel()); bad = cnt < amin_px; bad[0] = False
            small |= bad[lab]
    if small.any():
        idx = nd.distance_transform_edt(small, return_distances=False, return_indices=True)
        cls = cls[idx[0], idx[1]]
    return cls


VPAL = np.array([[12, 30, 58], [79, 146, 215], [250, 252, 252], [200, 160, 70], [150, 190, 110]], 'u1')


def _vtrace(cls, speckle=4):
    h, w = cls.shape
    rgba = np.dstack([VPAL[cls], np.full((h, w), 255, 'u1')])
    cfg = vtracer.Config(clustering='color-cluster', hierarchical='stacked', mode='spline', filter_speckle=int(speckle),
                         color_precision=8, layer_difference=8, corner_threshold=60, length_threshold=3.0,
                         max_iterations=10, splice_threshold=45, path_precision=3)
    return cfg.convert_pixels(rgba.tobytes(), w, h)


def _paint(svg, B, M, U, ox, oy, present=None):
    """rasterise vtracer's SVG onto the paint grid.  vtracer averages colours inside a cluster (gold next to light
    blue can come out greenish), so a path colour maps to the nearest of the classes that are really `present`."""
    G = PPM * PAINT
    cand = np.array(sorted(set(range(NCLS)) if present is None else set(int(c) for c in present)))
    Hh, Ww = int(np.ceil(B.H * G)), int(np.ceil(B.W * G))
    lab = np.zeros((Hh, Ww), 'u1')
    k = lambda x, y: ((((x / U) + ox) - M.bx) / M.ax * G, (((y / U) + oy) - M.by) / M.ay * G)
    col2cls = {}
    for m in re.finditer(r'<path d="([^"]+)" fill="#([0-9A-Fa-f]{6})"(?: transform="translate\(([-\d.]+),([-\d.]+)\)")?', svg):
        d, col = m.group(1), m.group(2)
        tx, ty = float(m.group(3) or 0), float(m.group(4) or 0)
        rgb = np.array([int(col[i:i + 2], 16) for i in (0, 2, 4)])
        cc = col2cls.setdefault(col, int(cand[np.argmin(((VPAL[cand].astype(int) - rgb) ** 2).sum(1))]))
        sps = [np.asarray(sp) + [tx, ty] for sp in subpaths(d) if len(sp) >= 3]
        if not sps:
            continue
        P = [np.c_[k(sp[:, 0], sp[:, 1])] for sp in sps]
        allp = np.vstack(P)
        x0, y0 = np.floor(allp.min(0)).astype(int) - 1
        x1, y1 = np.ceil(allp.max(0)).astype(int) + 2
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, Ww), min(y1, Hh)
        if x1 <= x0 or y1 <= y0:
            continue
        mask = np.zeros((y1 - y0, x1 - x0), bool)
        for p in P:
            im = Image.new('1', (x1 - x0, y1 - y0), 0)
            ImageDraw.Draw(im).polygon([(a - x0, b - y0) for a, b in p], fill=1)
            mask ^= np.asarray(im)
        lab[y0:y1, x0:x1][mask] = cc
    Hc, Wc = (Hh // PAINT) * PAINT, (Ww // PAINT) * PAINT
    lab = lab[:Hc, :Wc]
    cov = lambda m: m.reshape(Hc // PAINT, PAINT, Wc // PAINT, PAINT).mean((1, 3))
    shape = (int(np.ceil(B.H * PPM)), int(np.ceil(B.W * PPM)))
    pad = lambda a: np.pad(a, ((0, shape[0] - a.shape[0]), (0, shape[1] - a.shape[1])))
    return {c: pad(cov((lab == c).astype('f'))) for c in (1, 2, 3, 4)}


def _pixel_paint(cls, B, M, ox, oy):
    """pixel mode: every board cell takes the class of the picture pixel under it (PCB_lightgraph's way: no
    smoothing, no tracing).  Painted on the fine grid and averaged, so the contour follows the pixel edges exactly."""
    G = PPM * PAINT
    Hh, Ww = int(np.ceil(B.H * G)), int(np.ceil(B.W * G))
    Hc, Wc = (Hh // PAINT) * PAINT, (Ww // PAINT) * PAINT
    xs = ((np.arange(Wc) + .5) / G) * M.ax + M.bx - ox            # picture pixel (in the crop) under each cell centre
    ys = ((np.arange(Hc) + .5) / G) * M.ay + M.by - oy
    ix, iy = np.floor(xs).astype(int), np.floor(ys).astype(int)
    okx, oky = (ix >= 0) & (ix < cls.shape[1]), (iy >= 0) & (iy < cls.shape[0])
    lab = cls[np.clip(iy, 0, cls.shape[0] - 1)][:, np.clip(ix, 0, cls.shape[1] - 1)]
    lab = np.where(oky[:, None] & okx[None, :], lab, 0)
    cov = lambda m: m.reshape(Hc // PAINT, PAINT, Wc // PAINT, PAINT).mean((1, 3))
    shape = (int(np.ceil(B.H * PPM)), int(np.ceil(B.W * PPM)))
    pad = lambda a: np.pad(a, ((0, shape[0] - a.shape[0]), (0, shape[1] - a.shape[1])))
    return {c: pad(cov((lab == c).astype('f'))) for c in (1, 2, 3, 4)}


def _pixel_smooth(cls, B, M, ox, oy, r):
    """pixel mode with curved edges (PCB_lightgraph's 曲线边缘, done on vectors).  Every class gets a signed distance
    field (picture pixels); each board cell takes the class whose field is highest there, sampled bilinearly, so the
    boundaries are curves instead of pixel steps.  The field is box-blurred over 2k+1 pixels, with k chosen per pixel
    from how thick the strokes around it are: k = min(r, half-width - 1).  A 1-2 px line keeps k = 0 (exact width,
    steps become diagonals), a 3-4 px line gets k = 1, broad areas get the full r - the blur never eats a stroke."""
    h, w = cls.shape
    hw = np.zeros((h, w), 'f')                                          # local half-width of the stroke under each pixel
    dins = []
    for c in range(NCLS):
        m = cls == c
        din = nd.distance_transform_edt(m) if m.any() else None
        dins.append(din)
        if din is not None:
            hw[m] = nd.maximum_filter(din, 3)[m]
    lvl = np.clip(np.floor(hw) - 1, 0, r).astype('i1')
    lvl = nd.minimum_filter(lvl, 2 * r + 1)                            # near a thin stroke everything stays sharp
    shape = (int(np.ceil(B.H * PPM)), int(np.ceil(B.W * PPM)))
    xs = ((np.arange(shape[1]) + .5) / PPM) * M.ax + M.bx - ox - .5      # field sample position (pixel centres at i + .5)
    ys = ((np.arange(shape[0]) + .5) / PPM) * M.ay + M.by - oy - .5
    inside = ((ys >= -.5) & (ys < h - .5))[:, None] & ((xs >= -.5) & (xs < w - .5))[None, :]
    iy, ix = np.clip(np.floor(ys + .5).astype(int), 0, h - 1), np.clip(np.floor(xs + .5).astype(int), 0, w - 1)
    L = lvl[iy][:, ix]
    yy, xx = np.clip(ys, 0, h - 1).astype('f'), np.clip(xs, 0, w - 1).astype('f')
    S = np.full((NCLS,) + shape, -1e9, 'f')
    for k in range(r + 1):
        sel = L == k
        if not sel.any():
            continue
        Y, X = np.nonzero(sel)
        coords = [yy[Y], xx[X]]
        for c in range(NCLS):
            if dins[c] is None:
                continue
            m = cls == c
            f = np.where(m, np.minimum(dins[c], 2 * k + 1), -np.minimum(nd.distance_transform_edt(~m), 2 * k + 1)).astype('f')
            if k:
                f = nd.uniform_filter(f, 2 * k + 1, mode='nearest')
            S[c][sel] = nd.map_coordinates(f, coords, order=1, mode='nearest')
    cell = M.ax / PPM                                                  # one contour cell in picture pixels
    out = {}
    for c in (1, 2, 3, 4):
        if dins[c] is None:
            out[c] = np.zeros(shape, 'f'); continue
        other = np.max(np.delete(S, c, axis=0), axis=0)
        F = np.clip(.5 + (S[c] - other) / (2 * cell), 0, 1)
        out[c] = np.where(inside, F, 0).astype('f')
    return out


def figure(job, B, side, tpl, W):
    """trace the figure picture of `side` into tone layers, placed in window W."""
    f = tpl.fig[side]
    src = job.c['sources'].get(side)
    if not src:
        return {k: sh.Polygon() for k in TONES}, None, sh.Polygon()
    img = Image.open(job.src(side))
    rgba = np.asarray(img.convert('RGBA'))
    M = Place((rgba.shape[1], rgba.shape[0]), W.bounds, f)
    xa, ya = M.m2i(W.bounds[0] - 0.5, W.bounds[1] - 0.5); xb, yb = M.m2i(W.bounds[2] + 0.5, W.bounds[3] + 0.5)
    x0, x1 = int(max(0, xa)), int(min(rgba.shape[1], xb) + 1)
    y0, y1 = int(max(0, ya)), int(min(rgba.shape[0], yb) + 1)
    U = f.get('upsample', 3)
    cls = _classify(rgba[y0:y1, x0:x1], tpl.c['tones'])
    if job.pixel:                                                 # pixels as they are; specks only if asked for
        sp = f.get('speck_px', 2)                                 # specks smaller than this many pixels (JPEG noise)
        if f.get('island'):
            sp = max(sp, int(f['island'] * M.ax ** 2))
        if sp > 1:
            cls = _islands(cls, sp)
        sm = int(f.get('smooth_px', 1))                           # curved edges, see _pixel_smooth (0: pixel steps)
        if sm > 0:
            F = _pixel_smooth(cls, B, M, x0, y0, sm)
        else:
            F = _pixel_paint(cls, B, M, x0, y0)
    else:
        up = _smooth_up(cls, U, f.get('sigma', 0.55))
        up = _islands(up, int(f.get('island', 0.0015) * (M.ax * U) ** 2))
        F = _paint(_vtrace(up), B, M, U, x0, y0, present=np.unique(up))
    fx = {}
    if any(f.get(k) not in (None, False) for k in ('halftone', 'edges')):                     # optional effects, see effects.py
        F, fx = effects.apply(F, rgba, _classify(rgba, tpl.c['tones']), M, tpl.c['tones'], f, job.rules)
    S = Shaper(job)
    tol = {c: (0.001 if job.pixel else 0.0015) for c in (1, 2, 3, 4)}
    if f.get('edges') not in (None, False):                       # gold lines are long: coarser tolerance
        tol[3] = (f['edges'] if isinstance(f['edges'], dict) else {}).get('simplify', 0.004)
    out = {CLASS_TONE[c]: S.clean(S.iso(F[c], tol=tol[c]), 0.003, hole_min=0.003) for c in (1, 2, 3, 4)}
    # snap once to a 0.1 um grid: later overlays with the decoration then rarely hit GEOS robustness errors
    out = {k: _float(sh.set_precision(g, 1e-4)) for k, g in out.items()}
    sil = _sil_raster(S, F, f.get('close', 0.6), 0.2).intersection(W)
    return out, dict(px_per_mm=round(M.ax, 2), picture_extent_mm=[round(v, 2) for v in M.extent],
                     covers_window=bool(sh.box(*M.extent).buffer(1e-6).covers(W)), **fx), sil


def _sil_raster(S, F, close, gap):
    """the figure's tones closed over dark gaps narrower than 2 x close (raster version of buffer(close).buffer(gap - close))."""
    m = sum(F[c] for c in (1, 2, 3, 4)) >= .5
    if not m.any():
        return sh.Polygon()
    dil = nd.distance_transform_edt(~m) <= close * PPM
    d_in = nd.distance_transform_edt(dil) / PPM
    cov = np.clip((d_in - (close - gap)) * PPM + .5, 0, 1)
    g = S.iso(cov)
    return sh.simplify(g, 0.005, preserve_topology=True)


def figure_cached(job, B, side, tpl, W):
    """figure() with a cache in the job folder: only the decoration or text changed -> the figure is not traced again."""
    import hashlib, pickle
    if not job.c['sources'].get(side):
        return {k: sh.Polygon() for k in TONES}, None, sh.Polygon()
    h = hashlib.sha1()
    h.update(job.src(side).read_bytes())
    h.update(json.dumps([tpl.fig[side], tpl.c['tones'], job.c['mode'], {k: job.rules[k] for k in sorted(job.rules)}],
                        sort_keys=True, default=str).encode())
    h.update(W.wkb)
    for mod in ('template.py', 'effects.py', 'trace.py'):
        h.update((Path(__file__).parent / mod).read_bytes())
    key = h.hexdigest()[:16]
    d = job.p('cache'); d.mkdir(exist_ok=True)
    f = d / f'figure-{side}-{key}.pkl'
    if f.exists() and not getattr(job, 'fresh', False):
        fig, info, sil = pickle.loads(f.read_bytes())
        return {k: sh.from_wkb(v) for k, v in fig.items()}, dict(info, cached=True), sh.from_wkb(sil)
    fig, info, sil = figure(job, B, side, tpl, W)
    for old in d.glob(f'figure-{side}-*.pkl'):
        old.unlink()
    f.write_bytes(pickle.dumps(({k: v.wkb for k, v in fig.items()}, info, sil.wkb)))
    return fig, info, sil


def silhouette(job, side, tpl, W, fig, gap=0.2, closed=None):
    """where the figure is: the picture's alpha if it has one, else its tones closed over small dark gaps
    (`closed`: that closing, already computed on the raster by figure())."""
    f = tpl.fig[side]
    img = Image.open(job.src(side)) if job.c['sources'].get(side) else None
    if img is not None and img.mode in ('RGBA', 'LA', 'P') and 'A' in img.convert('RGBA').getbands():
        a = np.asarray(img.convert('RGBA'))[..., 3]
        if (a < 128).mean() > 0.02:
            M = Place((a.shape[1], a.shape[0]), W.bounds, f)
            # vectorise the alpha mask coarsely: rows of runs
            polys = []
            step = max(1, int(a.shape[0] / 600))
            for y in range(0, a.shape[0], step):
                row = a[y] >= 128
                d = np.diff(np.r_[0, row.astype(int), 0]); st, en = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
                for s0, s1 in zip(st, en):
                    polys.append(sh.box(s0 / M.ax - M.bx / M.ax, y / M.ay - M.by / M.ay, s1 / M.ax - M.bx / M.ax, (y + step) / M.ay - M.by / M.ay))
            return sh.union_all(polys).buffer(gap).intersection(W) if polys else sh.Polygon()
    if closed is not None:
        return closed
    g = sh.union_all([fig[k] for k in TONES])
    return g.buffer(f.get('close', 0.6), quad_segs=4).buffer(-f.get('close', 0.6) + gap, quad_segs=4).intersection(W)


# ------------------------------------------------------------------ one side
RETRIES = [0]
GRID = 1e-4                                                  # 0.1 um: fixed-precision grid for the big overlays


def _float(g):
    """drop the fixed precision model again: GEOS then uses its fast floating overlays downstream
    (a geometry that keeps the grid makes every later overlay snap-round, several times slower)."""
    return sh.from_wkb(sh.to_wkb(g))


def _op(fn, *gs):
    """run a shapely overlay; on a GEOS robustness failure retry on a 0.1 um grid."""
    try:
        return fn(*gs)
    except sh.errors.GEOSException:
        RETRIES[0] += 1
        def poly(x):                                        # polygonal parts only, valid, on the grid
            x = sh.make_valid(sh.set_precision(sh.make_valid(x), 1e-4))
            ps = [q for q in sh.get_parts(x) if q.geom_type == 'Polygon' and not q.is_empty]
            for q in sh.get_parts(x):
                if q.geom_type in ('MultiPolygon', 'GeometryCollection'):
                    ps += [r for r in sh.get_parts(q) if r.geom_type == 'Polygon']
            return sh.union_all(ps).buffer(0) if ps else sh.Polygon()
        return fn(*[[poly(x) for x in g] if isinstance(g, list) else poly(g) for g in gs])


OCC_FLAG = dict(hidden_mm2=3.0, density=0.6)     # only text is flagged: fixed decoration is placed on purpose


def occlusion(fig, fall, info):
    """per decoration element on top of the figure: how much of the figure (area, and length of its tone borders =
    its lines and detail) the element hides.  flag = a text element (length and place change per board) that hides
    a sizeable, detailed piece of the figure.  The fixed decoration is listed too but never flagged."""
    if fall.is_empty:
        return []
    edges = [fig[k].boundary for k in TONES if not fig[k].is_empty]
    tot = sum(e.length for e in edges)
    avg = tot / max(fall.area, 1e-9)                         # mm of lines per mm2 of figure
    out = []
    for e in info:
        c = e.get('_clear')
        if c is None or c.is_empty or e.get('under'):
            continue
        b = c.bounds
        h = sh.clip_by_rect(fall, *b).intersection(c).area
        if h < 0.05:
            continue
        ln = sum(sh.clip_by_rect(x, *b).intersection(c).length for x in edges)
        dens = ln / max(h, 1e-9)
        p = c.representative_point()
        out.append(dict(id=e['id'], hidden_mm2=round(h, 2), lines_mm=round(ln, 1), density_vs_figure=round(dens / max(avg, 1e-9), 2),
                        at=[round(p.x, 1), round(p.y, 1)],
                        type=e['type'], flag=bool(e['type'] == 'text' and h >= OCC_FLAG['hidden_mm2'] and dens >= OCC_FLAG['density'] * avg),
                        _hidden=sh.clip_by_rect(fall, *b).intersection(c)))
    return sorted(out, key=lambda o: -o['lines_mm'])


def build_side(job, B, side, tpl, with_figure=True):
    t0 = time.time()
    RETRIES[0] = 0
    st, tl = {}, [time.time()]

    def lap(k):
        st[k] = round(time.time() - tl[0], 1); tl[0] = time.time()
    W = window(B, side, tpl)
    deco, clear, einfo = decoration(job, B, side, tpl)
    back, _, binfo = decoration(job, B, side, tpl, under=True)
    lap('decoration')
    fig, finfo, closed = figure_cached(job, B, side, tpl, W) if with_figure else ({k: sh.Polygon() for k in TONES}, None, None)
    sil = silhouette(job, side, tpl, W, fig, closed=closed) if with_figure else sh.Polygon()
    lap('figure')
    lay = {}
    # the shared masks are computed once; floating overlays, a GEOS robustness error retries on the 0.1 um grid
    dall = _op(sh.union_all, list(deco.values()))
    fall = _op(lambda gs, w: sh.union_all(gs).intersection(w), [fig[k] for k in TONES], W)
    gate = _op(lambda w, c, d: w.difference(c.union(d)), W, clear, dall)                 # where the figure shows
    hide = _op(sh.union_all, [sil, clear, dall, fall])                                 # where the background does not
    for k in TONES:
        g = _op(lambda a, m: a.intersection(m), fig[k], gate)
        # background shows only where the figure is not; decoration covers the figure and the background
        b = _op(lambda a, h: a.difference(h), back[k], hide) if not back[k].is_empty else sh.Polygon()
        lay[k] = _op(lambda gs: sh.union_all(gs), [g, b, deco[k]])
    occ = occlusion(fig, fall, einfo) if with_figure else []
    einfo = [{k: v for k, v in e.items() if k != '_clear'} for e in binfo + einfo]
    lap('compose')
    L = rules.finish(job, B, side, lay['gold'], lay['white'], lay['bare'])
    bare = L.pop('bare')
    lap('finish')
    R, S = job.rules, Shaper(job)
    safe = B.board(side).buffer(-R['cu_edge'], quad_segs=32)
    cut, keep = B.cuts(side), B.keep(side)
    if not cut.is_empty:
        safe = safe.difference(cut.buffer(R['cu_edge'], quad_segs=32))
    if not keep.is_empty:
        safe = safe.difference(keep.buffer(R['keepout'], join_style='mitre'))
    # (no clip to `safe` here: the copper is clipped once, after the opening backs are added)
    cu = _op(lambda c, l: sh.simplify(sh.union_all([c, l]), 0.003, preserve_topology=True), L['cu'], lay['light'])
    lap('cu_light')
    cu = _op(lambda c, o, s: sh.union_all([c, o]).intersection(s), cu, L['op'].buffer(R['cu_over_open'] + 0.0025, quad_segs=3), safe)
    if not bare.is_empty:                                         # bare openings: no copper anywhere near
        cu = _op(lambda c, b: c.difference(b), cu, bare.buffer(R['cu_to_bare'] + 0.006, quad_segs=8))   # margin: GEOS buffers simplify ~1%
        L['op'] = sh.union_all([L['op'], bare])
    lap('cu_open')
    L['cu'] = S.clean(cu, 0.003)
    lap('copper')
    rep, bad = rules.check(job, B, side, L)
    # an opening with no copper is only right where a bare (laminate) tone was asked for; anything else is a gold
    # opening that lost its copper and would show the laminate colour by mistake
    stray = rules._core(rules.split_openings(L)[1].difference(bare.buffer(0.002, quad_segs=4)))
    if not stray.is_empty:
        c = stray.representative_point()
        bad.append(f'{side}: {stray.area:.4f} mm2 of opening without copper that is not a bare tone (near {c.x:.2f}, {c.y:.2f} mm)')
    lap('check')
    nv = {k: int(sh.get_num_coordinates(o)) for k, o in L.items()}
    for k, n in nv.items():
        if n > 250000:
            bad.append(f'{side} {k}: {n} vertices - above ~250k the editor can run out of memory exporting Gerber; simplify first')
    thin = rules.thin_stats(job, B, side, L)
    lap('thin')
    notes = []
    if 'enig' in str(job.palette.get('finish', 'enig')) and thin['gold_pct'] > R['enig_warn_pct']:
        notes.append(f'{side}: gold (ENIG) covers {thin["gold_pct"]}% of the side, above {R["enig_warn_pct"]}% - '
                     'large ENIG areas on art boards may be refused or cost more; confirm with the fab')
    for o in occ:
        if o['flag']:
            notes.append(f'{side}: text "{o["id"]}" hides {o["hidden_mm2"]} mm2 of the figure ({o["lines_mm"]} mm of its lines, '
                         f'near {o["at"][0]}, {o["at"][1]} mm) - check `preview --marks`; if it covers a face or hand, move it (elements.set)')
    hidden = [(o['id'], o.pop('_hidden')) for o in occ]
    out = dict(tag=job.tag, side=side, template=str(tpl.dir.name), fields=tpl.fields, figure=finfo, elements=einfo, occlusion=occ,
               hidden={i: sh.simplify(g, 0.005).wkb_hex for i, g in hidden if g.area >= 0.05},
               vertices=nv, layers=rep, thin=thin, notes=notes, failures=bad, seconds=round(time.time() - t0, 1), stage_seconds=st,
               geos_retries=RETRIES[0])
    return L, out, W


def preview_tiles(job, B, side, L, W, px, label_window=True):
    """simulated finished board; the figure window is marked when the side has no figure."""
    from . import render
    im = render.compose(job, B, side, L, None, px)
    if not label_window:
        return im
    deco = sh.union_all([L['cu'], L['op'], L['si']]).buffer(0.12)
    m = render.mask(W.difference(deco), (0, 0, B.W, B.H), px)
    a = np.asarray(im, 'f')
    hatch = ((np.add.outer(np.arange(a.shape[0]), np.arange(a.shape[1])) // max(2, px // 3)) % 6 == 0).astype('f')
    tint = m[..., None] * (0.18 + 0.22 * hatch[..., None])
    a = a * (1 - tint) + 255 * tint
    im = Image.fromarray(np.clip(a, 0, 255).astype('u1'))
    c = W.representative_point()
    d = ImageDraw.Draw(im)
    f = render.font(max(14, px))
    d.text((c.x * px, c.y * px), '立绘区', fill=(255, 255, 255), font=f, anchor='mm')
    return im


def board_for(job):
    """the job's snapshot board; before a snapshot exists, the template's outline (local previews only)."""
    from .board import Board
    tpl = Template(job.c['template'], job)
    if job.p('state', 'board.json').exists():
        B = Board(job)
        bad = tpl.check_board(B)
        if bad:
            raise SystemExit('this board does not match template ' + tpl.dir.name + ':\n  ' + '\n  '.join(bad))
    else:
        B = Board(job, tpl.dir / 'board')
    return B, tpl


def build(job, sides, with_figure=True):
    B, tpl = board_for(job)
    from .lint import lint
    for w in lint(job, tpl):
        print('WARN config', w, flush=True)
    fails, outs = [], {}
    for s in sides:
        L, out, W = build_side(job, B, s, tpl, with_figure)
        for k, o in L.items():
            job.layer(s, k).write_bytes(o.wkb)
        job.p('layers', f'{job.tag}-{s}-hidden.json').write_text(json.dumps(out.pop('hidden')), encoding='utf8')   # for preview --marks
        job.p('layers', f'{job.tag}-{s}-check.json').write_text(json.dumps(out, indent=1, default=str, ensure_ascii=False), encoding='utf8')
        print(s, 'vertices', out['vertices'], 'figure', out['figure'], f'{out["seconds"]}s', flush=True)
        print(s, 'gaps', {k: {g: out['layers'][k][g] for g in ('edge_gap_mm', 'cutout_gap_mm', 'keepout_gap_mm')} for k in ('cu', 'op', 'si')})
        print(s, 'gold', f'{out["thin"]["gold_pct"]}%', 'bare', f'{out["thin"]["bare_mm2"]} mm2', flush=True)
        for n in out['notes']:
            print('NOTE', n)
        fails += out['failures']
        outs[s] = (L, W)
    return B, tpl, outs, fails


# ------------------------------------------------------------------ new templates
SKELETON = '''"""Source of templates/{name}/template.json.  Edit the element lists and run  python make_template.py  to regenerate,
then  python <skill>/scripts/artpcb.py template --name {name}  to look at it.  Coordinates: mm in the view of each side
(origin top-left of the board, y down).  Board: {W} x {H} mm, cut-outs {cuts}.
Element types and parameters: references/templates.md.  Layers: under=True lies below the figure, the rest on top.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from artpcb.tplkit import trace, bus, write, TONES_BLUE

T = Path(__file__).resolve().parents[1]
W, H = {W}, {H}

front = [
    # background circuits (below the figure)
    bus('circ-1', [W * 0.3, H * 0.3], [['S', 8], ['SE', 3], ['S', 6]], n=3, pitch=0.7, side='right'),
    # frame and text (on top of the figure)
    dict(id='frame', type='border', inset=0.8, w=0.3, tone='gold'),
    dict(id='title1', type='text', text='{{name1}}', x=W * 0.15, top=H * 0.06, cap=2.6, max_w=W * 0.6),
]
back = [
    dict(id='frame', type='border', inset=0.8, w=0.3, tone='gold'),
    dict(id='title1', type='text', text='{{brand1}}', x=W * 0.15, top=H * 0.06, cap=2.6, max_w=W * 0.7),
]

write(T, name='{name}', title='{name}', process='blue-enig-white', tones=TONES_BLUE,
      note='',
      fields=dict(name1='NAME', brand1='BRAND'),
      front=dict(figure=dict(window='board', plates=[], fit='cover', anchor=[0.5, 0.5]), elements=front),
      back=dict(figure=dict(window='board', plates=[], fit='cover', anchor=[0.5, 0.5]), elements=back))
'''

README = '''# {name}

![空模板](preview.png)

（一句话：这套模板是什么版式、照哪块成品画的。颜色和图层以实物成品为准。）

- 板框：{W} × {H} mm（挖槽 {cuts}）。真实任务用自己 `snapshot` 的板，`build` 会核对是否和模板一致。
- 工艺默认 `blue-enig-white`。四种色调：dark（底色）、light（阻焊盖铜）、white（丝印）、gold（沉金）。
- 图层：哪些装饰在人物下面（`under`），哪些压在人物上面。

## 可改的文字（`fields`）

| 键 | 默认 | 位置 |
|---|---|---|

## 元素 id

| 面 | 组 | id |
|---|---|---|

## 给生图模型的立绘要求

- 去掉所有卡片装饰，保留完整环境背景，只按配色重新平涂。
- 配色、比例、哪些区域保持简单（不要放脸和手）。
- 提示词里不要出现 PCB、印刷、电路板、模板，也不要写"这里会放文字"。
- 正反面各一段可直接复制的提示词模板。
'''


def scaffold(name, job_dir=None, like=None):
    """create templates/<name>: copy of template `like` (renamed), and/or the outline of a job's snapshot."""
    import shutil, subprocess, sys
    d = ROOT / name
    if d.exists():
        raise SystemExit(f'{d} exists already')
    if like:
        src = tdir(like)
        shutil.copytree(src, d, ignore=shutil.ignore_patterns('__pycache__', 'preview.png'))
        mk = d / 'src' / 'make_template.py'
        if mk.exists():
            s = mk.read_text(encoding='utf8')
            s = s.replace(f"name='{src.name}'", f"name='{name}'").replace(f'templates/{src.name}/', f'templates/{name}/')
            mk.write_text(s, encoding='utf8')
        rd = d / 'README.md'
        if rd.exists():
            rd.write_text(f'# {name}（从 {src.name} 复制，改完后重写这份说明）' + chr(10) * 2 + rd.read_text(encoding='utf8'), encoding='utf8')
    else:
        (d / 'board').mkdir(parents=True); (d / 'src').mkdir(); (d / 'assets').mkdir()
    if job_dir:
        from .cfg import Job
        from .board import Board
        job = Job(job_dir)
        if not job.p('state', 'outline.gko').exists():
            shutil.rmtree(d)
            raise SystemExit(f'{job.p("state")} has no snapshot - run `artpcb.py snapshot` on the real board first')
        B = Board(job)
        (d / 'board').mkdir(exist_ok=True)
        shutil.copy(job.p('state', 'outline.gko'), d / 'board' / 'outline.gko')
        fills = [f for f in B.state['fills'] if f['layer'] in (1, 2, 3, 4, 5, 6)]
        (d / 'board' / 'board.json').write_text(json.dumps(dict(note=f'template outline only (from the snapshot of {job.dir.name}); '
                                                                     'a real job always uses its own snapshot', fills=fills), indent=1, ensure_ascii=False), encoding='utf8')
        (d / 'board' / 'size.json').write_text(json.dumps(dict(W=round(B.W, 3), H=round(B.H, 3),
                                                               cuts=[[round(v, 2) for v in q.bounds] for q in sh.get_parts(B.cut_F)])), encoding='utf8')
    z = json.loads((d / 'board' / 'size.json').read_text())
    if not like:
        (d / 'src' / 'make_template.py').write_text(SKELETON.format(name=name, **z), encoding='utf8')
        (d / 'README.md').write_text(README.format(name=name, **z), encoding='utf8')
    r = subprocess.run([sys.executable, '-X', 'utf8', str(d / 'src' / 'make_template.py')], capture_output=True, text=True, encoding='utf8')
    print(r.stdout.strip(), r.stderr.strip()[-800:])
    if r.returncode:
        raise SystemExit('make_template.py failed - fix it in ' + str(d / 'src'))
    print('created', d)
    print('next: edit', d / 'src' / 'make_template.py', ', run it, then `artpcb.py template --name', name + '`; write', d / 'README.md')
