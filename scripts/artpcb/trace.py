"""Vectorising helpers shared by the template pipeline: geometry clean-up (Shaper), sub-pixel contours of a
coverage grid, and parsing of the SVG paths vtracer writes.  The tracing itself is vtracer (template.figure).
"""
import re
import numpy as np, shapely as sh, contourpy

PPM = 50          # contour grid: 0.02 mm
PAINT = 2         # paint grid = PPM * PAINT (0.01 mm), coverage-averaged back to PPM
TOK = re.compile(r'[MmLlCcZzHhVv]|-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?')


class Shaper:
    """geometry clean-up that depends on the mode: "fine" keeps everything except pixel noise."""

    def __init__(self, job):
        self.fine = job.fine
        self.R = dict(job.rules)
        if self.fine:
            self.R['simplify'] = min(self.R['simplify'], 0.0012)

    def clean(self, g, amin, hole_min=0.0):
        if self.fine:
            amin, hole_min = min(amin, 0.002), min(hole_min, 0.002)
        if not g.is_valid:
            g = sh.make_valid(g)
        out, filled = [], False
        for q in sh.get_parts(g):
            if q.geom_type != 'Polygon' or q.area <= amin:
                continue
            if hole_min and len(q.interiors):
                keep = [r for r in q.interiors if sh.Polygon(r).area > hole_min]
                if len(keep) < len(q.interiors):
                    q, filled = sh.Polygon(q.exterior, keep), True
            out.append(q)
        # parts of a valid geometry are disjoint: no union needed unless a filled hole may now cover an island
        if not out:
            return sh.Polygon()
        if filled or g.geom_type not in ('Polygon', 'MultiPolygon'):
            return sh.union_all(out)
        return out[0] if len(out) == 1 else sh.MultiPolygon(out)

    def open_(self, g, r):
        """remove parts narrower than 2r (production only; in fine mode thin strokes stay)."""
        return g if self.fine else g.buffer(-r, quad_segs=6).buffer(r, quad_segs=6)

    def iso(self, F, level=0.5, tol=None):
        """filled contour of a coverage grid, simplified once with max(rules simplify, tol)."""
        gen = contourpy.contour_generator(z=F, fill_type=contourpy.FillType.OuterOffset)
        pts, offs = gen.filled(level, 10.0)
        polys = []
        for p, o in zip(pts, offs):
            rings = [(p[o[i]:o[i + 1]] + .5) / PPM for i in range(len(o) - 1)]
            rings = [r for r in rings if len(r) >= 4]
            if rings:
                q = sh.Polygon(rings[0], rings[1:])
                polys.append(q if q.is_valid else sh.make_valid(q))
        # filled contour polygons do not overlap: assemble them, union only if that is not valid
        g = sh.MultiPolygon([q for p in polys for q in sh.get_parts(p) if q.geom_type == 'Polygon']) if polys else sh.Polygon()
        if not g.is_valid:
            g = sh.union_all(polys)
        t = self.R['simplify'] if tol is None else max(tol, self.R['simplify'])
        return self.clean(g.simplify(t, preserve_topology=True), 0.002)


def subpaths(d):
    """SVG path data (M/L/C/Z as vtracer writes it) -> list of point lists; curves sampled with 8 segments."""
    t = TOK.findall(d); i = 0; cur = np.zeros(2); start = None; out = []; pts = []; cmd = None

    def num():
        nonlocal i
        v = float(t[i]); i += 1
        return v
    while i < len(t):
        if t[i].isalpha():
            cmd = t[i]; i += 1
        if cmd in 'Mm':
            p = np.array([num(), num()]); cur = p + (cur if cmd == 'm' else 0)
            if pts:
                out.append(pts)
            pts = [cur.copy()]; start = cur.copy(); cmd = 'l' if cmd == 'm' else 'L'
        elif cmd in 'Ll':
            p = np.array([num(), num()]); cur = p + (cur if cmd == 'l' else 0); pts.append(cur.copy())
        elif cmd in 'Cc':
            cc = [np.array([num(), num()]) for _ in range(3)]
            if cmd == 'c':
                cc = [cur + v for v in cc]
            p0 = cur
            for s in np.linspace(0, 1, 9)[1:]:
                pts.append((1 - s) ** 3 * p0 + 3 * (1 - s) ** 2 * s * cc[0] + 3 * (1 - s) * s * s * cc[1] + s ** 3 * cc[2])
            cur = cc[2]
        elif cmd in 'Zz':
            cur = start.copy(); out.append(pts); pts = []
            if i < len(t) and not t[i].isalpha():
                cmd = 'L'
        else:
            raise ValueError(cmd)
    if pts:
        out.append(pts)
    return out
