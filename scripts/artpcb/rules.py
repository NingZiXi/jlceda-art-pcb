"""Process rules: (light, white) artwork -> the three manufacturing layers of one side, plus the checks.

  cu  copper            (layer 1 / 2)   = gold + cu_over_open, kept cu_edge away from outline and cut-outs
  op  mask opening      (layer 5 / 6)   = gold; plated (ENIG) in production
  si  silkscreen        (layer 3 / 4)   = white

Hard clearances are applied in every mode.  Nothing here thickens or removes artwork for printability:
that is decided by the mode (Shaper in trace.py) and reported by thin_stats().
"""
import shapely as sh
from .trace import Shaper


def finish(job, B, side, light, white):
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
    si = S.clean(white.intersection(si_safe).difference(op.buffer(R['silk_to_open'], quad_segs=8)), 0.006)
    return dict(cu=cu, op=op, si=si)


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
    nocu = L['op'].difference(L['cu'].buffer(1e-4)).area
    over = L['si'].intersection(L['op']).area
    rep['open_without_copper_mm2'] = round(nocu, 5)
    rep['silk_over_open_mm2'] = round(over, 5)
    if not L['cu'].buffer(1e-4).covers(L['op'].buffer(R['cu_over_open'] - 0.003, quad_segs=8)):
        bad.append(f'{side}: an opening is not fully backed by copper (+{R["cu_over_open"]} mm)')
    if not L['op'].is_empty and not L['si'].is_empty and L['si'].distance(L['op']) < R['silk_to_open'] - 1e-3:
        bad.append(f'{side}: silk closer than {R["silk_to_open"]} mm to an opening')
    return rep, bad


def _thin(g, w):
    """area of the parts of g that are narrower than w."""
    return 0.0 if g.is_empty else round(g.area - g.buffer(-w / 2, quad_segs=6).buffer(w / 2, quad_segs=6).intersection(g).area, 2)


def thin_stats(job, B, side, L):
    """what is finer than the fab can promise (it will print fainter or vanish) - reported, never 'fixed' in fine mode."""
    R = job.rules
    black = B.board(side).difference(L['op']).difference(L['si'])
    return dict(gold_mm2=round(L['op'].area, 1), white_mm2=round(L['si'].area, 1),
                gold_thinner_than_open_min=_thin(L['op'], R['open_min']), open_min=R['open_min'],
                white_thinner_than_silk_min=_thin(L['si'], R['silk_min']), silk_min=R['silk_min'],
                mask_web_thinner_than_cu_min=_thin(black, R['cu_min']), cu_min=R['cu_min'])


def load(job, side, tag=None):
    return {k: sh.from_wkb(job.layer(side, k, tag).read_bytes()) for k in ('cu', 'op', 'si')}
