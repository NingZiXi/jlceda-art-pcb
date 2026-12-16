"""`artpcb.py selftest [--update]`: build a throw-away pass-blue job from synthetic pictures (tests/make_art.py) and
compare the result with tests/golden.json.  Run it after every change to the skill; --update records a new golden
after a change that is meant to alter the output (say why in the commit).
"""
import json, sys, time, shutil, tempfile, importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / 'tests' / 'golden.json'
TOL = dict(area=0.01, area_abs=0.5, vertices=0.15, effect=0.03)


def _make_job(d):
    spec = importlib.util.spec_from_file_location('make_art', ROOT / 'tests' / 'make_art.py')
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    (d / 'art').mkdir(parents=True)
    m.make(d / 'art')
    (d / 'artpcb.json').write_text(json.dumps(dict(template='pass-blue', tag='T', sources=dict(front='art/front.png', back='art/back.png'),
                                                   fields=dict(name1='TEST', name2='CARD'))), encoding='utf8')


def measure(job, outs):
    res = {}
    for s, (L, W) in outs.items():
        c = json.loads(job.p('layers', f'{job.tag}-{s}-check.json').read_text(encoding='utf8'))
        fig = c.get('figure') or {}
        res[s] = dict(area={k: round(L[k].area, 2) for k in ('cu', 'op', 'si')}, vertices=c['vertices'],
                      gold_pct=c['thin']['gold_pct'], bare_mm2=c['thin']['bare_mm2'],
                      halftone_mm2=fig.get('halftone_mm2', {}), failures=c['failures'], seconds=c['seconds'])
    return res


def _rel(a, b):
    return abs(a - b) / max(abs(b), 1e-9)


def compare(got, ref):
    bad = []
    for s, g in got.items():
        r = ref.get(s)
        if r is None:
            bad.append(f'{s}: no golden'); continue
        if g['failures']:
            bad.append(f'{s}: hard rule failures {g["failures"]}')
        for k, v in g['area'].items():
            if _rel(v, r['area'][k]) > TOL['area'] and abs(v - r['area'][k]) > TOL['area_abs']:
                bad.append(f'{s} {k} area {v} vs golden {r["area"][k]}')
        for k, v in g['vertices'].items():
            if _rel(v, r['vertices'][k]) > TOL['vertices']:
                bad.append(f'{s} {k} vertices {v} vs golden {r["vertices"][k]}')
        if abs(g['bare_mm2'] - r['bare_mm2']) > max(TOL['effect'] * r['bare_mm2'], 0.5):
            bad.append(f'{s} bare {g["bare_mm2"]} vs golden {r["bare_mm2"]}')
        for band, v in r['halftone_mm2'].items():
            gv = g['halftone_mm2'].get(band, 0)
            if abs(gv - v) > max(TOL['effect'] * v, 0.5):
                bad.append(f'{s} halftone {band} {gv} vs golden {v}')
    return bad


def run(update=False, keep=False):
    sys.path.insert(0, str(ROOT / 'scripts'))
    from artpcb.cfg import Job
    from artpcb import template, render
    d = Path(tempfile.mkdtemp(prefix='artpcb-selftest-'))
    t0 = time.time()
    try:
        _make_job(d)
        job = Job(d)
        job.c['process'] = template.Template('pass-blue').c['process']
        from artpcb import artcheck, lint
        extra = []
        if lint.lint(job, template.Template('pass-blue', job)):
            extra.append(f'config lint complains about the test job: {lint.lint(job, template.Template("pass-blue", job))}')
        t1 = time.time()
        B, tpl, outs, fails = template.build(job, ['front', 'back'])
        t_build = time.time() - t1
        for s, (L, W) in outs.items():                     # the previews must render too
            render.compose(job, B, s, L, None, 8); render.compose(job, B, s, L, None, 8, flat=True)
            hid = {i: __import__('shapely').from_wkb(bytes.fromhex(v))
                   for i, v in json.loads(job.p('layers', f'{job.tag}-{s}-hidden.json').read_text()).items()}
            render.marks(job, B, s, L, hid, None, 8)
            r = artcheck.side_report(job, B, s, tpl)        # check-art must run and see the laminate colour
            if not any('laminate colour (bare) used' in i for i in r['info']):
                extra.append(f'{s}: check-art did not see the laminate colour')
            from artpcb import prompt                       # the prompt skeleton: zones found, no banned words
            pf = prompt.facts(job, B, s, tpl, job.src(s))
            bad, _ = prompt.check_wording(prompt.skeleton(pf))
            if bad or not pf['zones']:
                extra.append(f'{s}: prompt skeleton has banned words {bad} or no zones')
        t1 = time.time()
        template.build(job, ['front'])                     # second build: the figure must come from the cache
        c = json.loads(job.p('layers', f'{job.tag}-front-check.json').read_text(encoding='utf8'))
        if not (c.get('figure') or {}).get('cached'):
            extra.append('second build did not use the figure cache')
        print(f'build {t_build:.0f}s, cached rebuild of the front {time.time() - t1:.0f}s')
        got = measure(job, outs)
        cfg = json.loads((d / 'artpcb.json').read_text(encoding='utf8'))   # pixel mode (default for new jobs) must build too
        (d / 'artpcb.json').write_text(json.dumps(dict(cfg, mode='pixel', tag='PX')), encoding='utf8')
        pj = Job(d); pj.c['process'] = job.c['process']
        _, _, _, pf = template.build(pj, ['front'])
        if pf:
            extra.append(f'pixel mode: {pf}')
        print(json.dumps({s: {k: v for k, v in g.items() if k != 'failures'} for s, g in got.items()}, ensure_ascii=False))
        if update:
            if extra:
                print('not updating the golden:', extra); return 1
            GOLDEN.write_text(json.dumps(got, indent=1), encoding='utf8')
            print('golden updated:', GOLDEN); return 0
        if not GOLDEN.exists():
            print('no golden yet - run `selftest --update` once'); return 1
        bad = extra + compare(got, json.loads(GOLDEN.read_text(encoding='utf8')))
        print(f'selftest {"FAIL" if bad else "PASS"} in {time.time() - t0:.0f}s')
        for b in bad:
            print('  ', b)
        return 1 if bad else 0
    finally:
        if keep:
            print('job kept in', d)
        else:
            shutil.rmtree(d, ignore_errors=True)
