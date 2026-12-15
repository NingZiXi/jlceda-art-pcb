"""Process rules: (light, white) artwork -> the three manufacturing layers of one side, plus the checks.

  cu  copper            (layer 1 / 2)   = gold + cu_over_open, kept cu_edge away from outline and cut-outs
  op  mask opening      (layer 5 / 6)   = gold (plated, over copper) + bare (no copper: the laminate shows)
  si  silkscreen        (layer 3 / 4)   = white

An opening is either fully backed by copper (gold) or kept cu_to_bare clear of all copper (bare, the fifth colour).

Hard clearances are applied in every mode.  Nothing here thickens or removes artwork for printability:
that is decided by the mode (Shaper in trace.py) and reported by thin_stats().
"""
import shapely as sh
from .trace import Shaper


def finish(job, B, side, light, white, bare=None):
    """-> dict(cu, op, si, bare).  op holds the gold openings only; build_side adds 'bare' to op after the copper is
    final (bare openings must stay clear of every copper, including the light tone)."""
    S, R = Shaper(job), job.rules
    board, cut, keep = B.board(side), B.cuts(side), B.keep(side)
    gold = light.difference(white.buffer(R['silk_to_open'] + 0.005, quad_segs=6))
    gold = S.clean(S.open_(gold, R['open_min'] / 2), 0.008)
    cu = gold.buffer(R['cu_over_open'], quad_segs=8)
    cu_safe = board.buffer(-R['cu_edge'], quad_segs=32)
    si_safe = board.buffer(-R['silk_edge'], quad_segs=32)
    if not cut.is_empty:
        cu_safe = cu_safe.difference(cut.buffer(R['cu_edge'], quad_segs=32))
        si_safe = si_safe.difference(cut.buffer(R['silk_edge'], quad_segs=32))
    if not keep.is_empty:
        k = keep.buffer(R['keepout'], join_style='mitre')
        cu_safe, si_safe = cu_safe.difference(k), si_safe.difference(k)
    cu = S.clean(cu.intersection(cu_safe), 0.004)
    op = S.clean(gold.intersection(cu.buffer(-R['cu_over_open'], quad_segs=8)), 0.006)
    bo = sh.Polygon()
    if bare is not None and not bare.is_empty:
        sep = R['cu_over_open'] + R['cu_to_bare'] + 0.012         # mask web between a gold and a bare opening (+ margin)
        bo = bare.difference(white.buffer(R['silk_to_open'] + 0.005, quad_segs=6)).difference(op.buffer(sep, quad_segs=8))
        bo = S.clean(S.open_(bo, R['open_min'] / 2).intersection(cu_safe), 0.006)
    si = S.clean(white.intersection(si_safe).difference(op.union(bo).buffer(R['silk_to_open'], quad_segs=8)), 0.006)
    return dict(cu=cu, op=op, si=si, bare=bo)


def _dist(a, b):
    return None if a.is_empty or b.is_empty else round(float(a.distance(b)), 4)


def check(job, B, side, L):
    """measure every hard rule; returns (report, list of failures)."""
    R = job.rules
    board, cut, keep = B.board(side), B.cuts(side), B.keep(side)
    rep, bad = {}, []
    for k, o in L.items():
        lim = R['silk_edge'] if k == 'si' else R['cu_edge']
        q = dict(area_mm2=round(o.area, 2), area_pct=round(100 * o.area / board.area, 2),
                 edge_gap_mm=_dist(o, board.exterior), cutout_gap_mm=_dist(o, cut), keepout_gap_mm=_dist(o, keep),
                 parts=len(sh.get_parts(o)), vertices=int(sh.get_num_coordinates(o)), valid=bool(o.is_valid))
        if not q['valid']:
            bad.append(f'{side} {k}: invalid geometry')
        if not o.is_empty and not board.contains(o):
            bad.append(f'{side} {k}: reaches outside the board')
        for name, v, need in (('outline', q['edge_gap_mm'], lim), ('cut-out', q['cutout_gap_mm'], lim), ('keep-out', q['keepout_gap_mm'], R['keepout'])):
            if v is not None and v < need - 1e-3:
                bad.append(f'{side} {k}: {v} mm from {name}, needs {need}')
        rep[k] = q
    gold, bare = split_openings(L)
    over = L['si'].intersection(L['op']).area
    rep['bare_mm2'] = round(bare.area, 3)                         # intended: openings with no copper (laminate colour)
    rep['open_without_copper_mm2'] = round(gold.difference(L['cu'].buffer(1e-4)).area, 5)
    rep['silk_over_open_mm2'] = round(over, 5)
    if not L['cu'].buffer(1e-4).covers(gold.buffer(R['cu_over_open'] - 0.003, quad_segs=8)):
        bad.append(f'{side}: a gold opening is not fully backed by copper (+{R["cu_over_open"]} mm)')
    if not bare.is_empty and not L['cu'].is_empty and bare.distance(L['cu']) < R['cu_to_bare'] - 1e-3:
        bad.append(f'{side}: copper closer than {R["cu_to_bare"]} mm to a bare opening (it would show as a metal rim)')
    if not L['op'].is_empty and not L['si'].is_empty and L['si'].distance(L['op']) < R['silk_to_open'] - 1e-3:
        bad.append(f'{side}: silk closer than {R["silk_to_open"]} mm to an opening')
    return rep, bad


def split_openings(L):
    """op -> (gold: parts that touch copper, bare: parts with no copper at all)."""
    parts = [p for p in sh.get_parts(L['op']) if not p.is_empty]
    cu = L['cu']
    touch = [p for p in parts if p.intersects(cu)]
    free = [p for p in parts if not p.intersects(cu)]
    return (sh.union_all(touch) if touch else sh.Polygon()), (sh.union_all(free) if free else sh.Polygon())


def _thin(g, w):
    """area of the parts of g that are narrower than w."""
    return 0.0 if g.is_empty else round(g.area - g.buffer(-w / 2, quad_segs=6).buffer(w / 2, quad_segs=6).intersection(g).area, 2)


def thin_stats(job, B, side, L):
    """what is finer than the fab can promise (it will print fainter or vanish) - reported, never 'fixed' in fine mode."""
    R = job.rules
    black = B.board(side).difference(L['op']).difference(L['si'])
    gold, bare = split_openings(L)
    return dict(gold_mm2=round(gold.area, 1), gold_pct=round(100 * gold.area / B.board(side).area, 1),
                bare_mm2=round(bare.area, 1), white_mm2=round(L['si'].area, 1),
                gold_thinner_than_open_min=_thin(gold, R['open_min']), open_min=R['open_min'],
                bare_thinner_than_open_min=_thin(bare, R['open_min']),
                white_thinner_than_silk_min=_thin(L['si'], R['silk_min']), silk_min=R['silk_min'],
                mask_web_thinner_than_cu_min=_thin(black, R['cu_min']), cu_min=R['cu_min'])


def load(job, side, tag=None):
    return {k: sh.from_wkb(job.layer(side, k, tag).read_bytes()) for k in ('cu', 'op', 'si')}
