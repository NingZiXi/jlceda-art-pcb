"""Real board geometry, taken from the live board (never estimated from the picture).

  state/board.json   snapshot written by `artpcb.py snapshot`
  state/outline.gko  outline layer exported by the editor (arcs already resolved by EDA)

Frames, all mm with y pointing down:
  top   the editor's top view in Gerber coordinates (x, -y)
  front = top shifted so the board bounding box starts at (0, 0)
  back  = front mirrored left-right: x_back = W - x_front
"""
import json, re, math
from pathlib import Path
import numpy as np, shapely as sh
from shapely.affinity import affine_transform as T
from shapely.ops import polygonize

MIL = 0.0254


def gko_paths(path):
    """stroked paths of an outline Gerber as point arrays in top-view mm (y down); G02/G03 arcs are sampled."""
    txt = open(path, encoding='utf8', errors='ignore').read()
    m = re.search(r'%FSLAX(\d)(\d)Y', txt)
    div = 10 ** int(m.group(2)) if m else 1e6
    if '%MOIN' in txt:
        div /= 25.4
    paths, cur, pos, mode = [], None, (0.0, 0.0), 1
    for line in txt.replace('\r', '').split('\n'):
        line = line.strip().rstrip('*')
        if not line or line.startswith(('%', 'G04')):
            continue
        g = re.match(r'G0?([123])(?!\d)', line)
        if g:
            mode = int(g.group(1)); line = line[g.end():]
        q = re.match(r'(?:X(-?\d+))?(?:Y(-?\d+))?(?:I(-?\d+))?(?:J(-?\d+))?D0?([123])$', line)
        if not q:
            continue
        x = int(q.group(1)) / div if q.group(1) else pos[0]
        y = int(q.group(2)) / div if q.group(2) else pos[1]
        op = q.group(5)
        if op == '2':
            if cur and len(cur) > 1:
                paths.append(np.array(cur))
            cur = [(x, -y)]
        elif op == '1':
            if cur is None:
                cur = [(pos[0], -pos[1])]
            if mode == 1:
                cur.append((x, -y))
            else:
                i = int(q.group(3) or 0) / div; j = int(q.group(4) or 0) / div
                cx, cy = pos[0] + i, pos[1] + j
                r = math.hypot(i, j)
                a0, a1 = math.atan2(pos[1] - cy, pos[0] - cx), math.atan2(y - cy, x - cx)
                if mode == 2 and a1 >= a0:      # clockwise (in Gerber's y-up frame)
                    a1 -= 2 * math.pi
                if mode == 3 and a1 <= a0:
                    a1 += 2 * math.pi
                n = max(2, int(abs(a1 - a0) / (math.pi / 64)) + 1)
                cur += [(cx + r * math.cos(a), -(cy + r * math.sin(a))) for a in np.linspace(a0, a1, n + 1)[1:]]
        pos = (x, y)
    if cur and len(cur) > 1:
        paths.append(np.array(cur))
    return paths


def outline_polys(path):
    """(board polygon without holes, [cut-out polygons]) in top-view mm."""
    paths = gko_paths(path)
    closed = [sh.Polygon(p) for p in paths if len(p) >= 4 and np.hypot(*(p[0] - p[-1])) < 1e-3]
    closed = [q if q.is_valid else q.buffer(0) for q in closed]
    if not closed:      # outline drawn as separate segments
        closed = list(polygonize(sh.unary_union([sh.LineString(p) for p in paths])))
    if not closed:
        raise SystemExit('no closed board outline found in ' + str(path))
    closed.sort(key=lambda q: -q.area)
    board = sh.Polygon(closed[0].exterior)
    cuts = [sh.Polygon(q.exterior) for q in closed[1:] if board.contains(sh.Polygon(q.exterior).representative_point())]
    return board, cuts


def _src_poly(src, bb):
    """EDA polygon source (mil, y up) -> shapely in top-view mm.  Handles rectangles and straight polygons;
    anything else falls back to the primitive's bounding box (always on the safe side for a keep-out)."""
    try:
        if src and src[0] == 'R':
            x, y, w, h, rot, r = [float(v) for v in src[1:7]]
            if not rot:
                g = sh.box(x + r, -y + r, x + w - r, -y + h - r).buffer(r, quad_segs=32) if r else sh.box(x, -y, x + w, -y + h)
                return T(g, [MIL, 0, 0, MIL, 0, 0])
        elif src and all(isinstance(v, (int, float)) or v == 'L' for v in src):
            n = [float(v) for v in src if v != 'L']
            g = sh.Polygon([(n[i] * MIL, -n[i + 1] * MIL) for i in range(0, len(n) - 1, 2)])
            if g.is_valid and g.area > 0:
                return g
    except Exception:
        pass
    return sh.box(bb['minX'] * MIL, -bb['maxY'] * MIL, bb['maxX'] * MIL, -bb['minY'] * MIL)


class Board:
    def __init__(self, job, state_dir=None):
        """state_dir: read board.json / outline.gko from there instead of the job's snapshot (template previews only;
        such a board has no live ids, so install refuses it)."""
        sd = Path(state_dir) if state_dir else job.p('state')
        f = sd / 'board.json'
        if not f.exists():
            raise SystemExit('state/board.json missing - run `artpcb.py snapshot` first')
        self.state = json.loads(f.read_text(encoding='utf8'))
        self.from_template = bool(state_dir)
        board, cuts = outline_polys(sd / 'outline.gko')
        self.X0, self.Y0 = board.bounds[0], board.bounds[1]
        self.TOP2F = [1, 0, 0, 1, -self.X0, -self.Y0]
        self.board_F = T(board, self.TOP2F)
        self.W, self.H = self.board_F.bounds[2], self.board_F.bounds[3]
        self.MIRROR = [-1, 0, 0, 1, self.W, 0]            # front view <-> back view (its own inverse)
        self.cut_F = T(sh.union_all(cuts), self.TOP2F) if cuts else sh.Polygon()
        self.rules = job.rules
        # protected primitives: every fill that sits on an artwork layer keeps the artwork of that side away
        keep = {'front': [], 'back': []}
        self.protected = []
        for fl in self.state['fills']:
            if fl['layer'] in (1, 3, 5, 2, 4, 6):
                side = 'back' if fl['layer'] % 2 == 0 else 'front'
                g = T(_src_poly(fl['src'], fl['bb']), self.TOP2F)
                keep[side].append(g)
                self.protected.append(dict(id=fl['id'], layer=fl['layer'], side=side, geom_F=g))
        for side in ('front', 'back'):                     # config keep-outs are given in the view of their side
            for b in job.c['keepouts'].get(side, []):
                g = sh.box(*b) if len(b) == 4 and not isinstance(b[0], (list, tuple)) else sh.Polygon(b)
                keep[side].append(g if side == 'front' else T(g, self.MIRROR))
        self.keep_F = {s: sh.union_all(v) if v else sh.Polygon() for s, v in keep.items()}

    def view(self, side, g_front):
        return T(g_front, self.MIRROR) if side == 'back' and not g_front.is_empty else g_front

    def board(self, side):
        return self.view(side, self.board_F)

    def cuts(self, side):
        return self.view(side, self.cut_F)

    def keep(self, side):
        return self.view(side, self.keep_F[side])

    def to_top(self, side, g):
        """artwork in the view of its side -> editor top view (what goes into the image primitive / Gerber)."""
        g = self.view(side, g)
        return T(g, [1, 0, 0, 1, self.X0, self.Y0])

    def summary(self):
        b = self.board_F
        return dict(width_mm=round(self.W, 4), height_mm=round(self.H, 4), area_mm2=round(b.area, 2),
                    origin_top_mm=[round(self.X0, 4), round(self.Y0, 4)],
                    cutouts=[[round(v, 3) for v in q.bounds] for q in sh.get_parts(self.cut_F)],
                    protected=[dict(id=p['id'], layer=p['layer'], side=p['side'], box_front_view=[round(v, 3) for v in p['geom_F'].bounds])
                               for p in self.protected])
