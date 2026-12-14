"""Vector text (mm, y down) for template text elements: glyph outlines from a TrueType font via matplotlib."""
from pathlib import Path
import shapely as sh
from shapely.affinity import affine_transform as T


def _font(job):
    from matplotlib.font_manager import FontProperties, findfont
    f = job.c.get('font')
    if f and Path(f).exists():
        return FontProperties(fname=f)
    return FontProperties(fname=findfont(FontProperties(family='DejaVu Sans', weight='bold')))


def text_geom(job, s, x0, base, cap, font=None):
    """text as polygons: left edge at x0, baseline at `base`, capital height `cap` (mm, y down).
    font: optional font file for this text only (e.g. a CJK font for Chinese)."""
    from matplotlib.textpath import TextPath
    from matplotlib.font_manager import FontProperties
    fp = FontProperties(fname=font) if font and Path(font).exists() else _font(job)
    polys = [sh.Polygon(p) for p in TextPath((0, 0), s, size=100, prop=fp).to_polygons() if len(p) >= 3]
    g = polys[0]
    for p in polys[1:]:
        g = g.symmetric_difference(p)
    k = cap / TextPath((0, 0), 'K', size=100, prop=fp).get_extents().height
    return T(g, [k, 0, 0, -k, x0 - g.bounds[0] * k, base])
