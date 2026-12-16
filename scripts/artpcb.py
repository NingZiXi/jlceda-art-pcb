"""Art PCB pipeline for JLCEDA / EasyEDA Pro (template mode).   python artpcb.py <command> --job <folder>

  templates                         list the templates in templates/
  new-template --name NEW (--job J | --like NAME)
                                     scaffold templates/NEW: board outline from J's snapshot (or from template NAME),
                                     src/make_template.py skeleton, README; then edit the skeleton and re-run it
  template  [--name NAME] [--job J]  preview a template with no figure (job fields are used when --job is given)
  init      --template NAME          new job folder for one board; then put the two figure pictures in art/
  snapshot  --cli EXE --session ID   read the live board (read-only): ids, outline, cut-outs, fills, images
  check-art [front back]            look at the figure pictures before building: resolution, off-palette colours,
                                     noise, laminate colour, what the decoration will cover (seconds, no tracing)
  prompt    [front back] [--image RAW ...] [--out FILE] (--job J | --template NAME)
                                     image-model prompt for the figure pictures: ratio, pixel size, colours and the
                                     areas to keep simple come from the template (and the job's texts); the content
                                     slots in 〈〉 are filled after looking at the picture.  --check FILE: lint a prompt
  build     [front back] [--tag T] [--fresh]   figure -> tones -> vtracer; decoration drawn by the template; process
                                     rules.  The traced figure is cached in cache/ (--fresh: trace again)
  preview   [--tags A,B] [--crop side:name:x0,y0,x1,y1 ...] [--px N] [--out FILE] [--flat]   simulated finished colours
                                     (--flat: no anti-aliasing, only the finished colours - for checking the separation;
                                      --marks: red/orange/cyan = finer than the fab can promise, magenta = figure hidden
                                      under a decoration element, labelled with its id)
  install   --dry-run | --apply      replace the 6 artwork image primitives (one command group, rollback on failure)
  verify    [--no-export]            export Gerber from the live board and compare with the local layers
  drc                                ask the editor for a DRC verdict (often inconclusive - report honestly)
  package   [--name NAME]            export the live project and zip previews + checks + Gerber + sources
  selftest  [--update] [--keep]      build synthetic pictures and compare with tests/golden.json (run after every change)

Every command that reads or writes the board works on the PCB of the snapshot only and never creates a
project, board or PCB.  `install --apply` is the only command that changes the board.
"""
import sys, json, argparse, shutil, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from artpcb.cfg import Job, ART_LAYERS


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['templates', 'new-template', 'init', 'template', 'snapshot', 'check-art', 'build', 'preview', 'install', 'verify', 'drc', 'package',
                                    'selftest', 'prompt'])
    ap.add_argument('sides', nargs='*')
    ap.add_argument('--job', default='.')
    ap.add_argument('--cli'); ap.add_argument('--session')
    ap.add_argument('--tag'); ap.add_argument('--tags')
    ap.add_argument('--crop', action='append', default=[])
    ap.add_argument('--px', type=int); ap.add_argument('--out'); ap.add_argument('--name')
    ap.add_argument('--flat', action='store_true'); ap.add_argument('--marks', action='store_true')
    ap.add_argument('--fresh', action='store_true')
    ap.add_argument('--dry-run', action='store_true'); ap.add_argument('--apply', action='store_true')
    ap.add_argument('--no-export', action='store_true')
    ap.add_argument('--template'); ap.add_argument('--like')
    ap.add_argument('--update', action='store_true'); ap.add_argument('--keep', action='store_true')
    ap.add_argument('--image', action='append', default=[]); ap.add_argument('--check')
    a = ap.parse_intermixed_args()
    if a.cmd == 'selftest':
        from artpcb import selftest
        sys.exit(selftest.run(update=a.update, keep=a.keep))
    if a.cmd == 'prompt' and a.check:
        from artpcb import prompt
        sys.exit(prompt.check(a.check))
    sides = [s for s in a.sides if s in ('front', 'back')] or ['front', 'back']
    if a.cmd == 'templates':
        from artpcb import template
        for d in sorted(q for q in template.ROOT.iterdir() if (q / 'template.json').exists()):
            c = json.loads((d / 'template.json').read_text(encoding='utf8'))
            z = json.loads((d / 'board' / 'size.json').read_text()) if (d / 'board' / 'size.json').exists() else {}
            n = {s: len(c['sides'][s].get('elements', [])) for s in ('front', 'back')}
            print(f"{d.name:16s} {c.get('title', '')}  |  {z.get('W', '?')} x {z.get('H', '?')} mm, process {c.get('process')}, "
                  f"elements front {n['front']} / back {n['back']}, fields {len(c.get('fields', {}))}")
        return
    if a.cmd == 'new-template':
        from artpcb import template
        if not a.name or not (a.job != '.' or a.like):
            sys.exit('new-template needs --name NEW and either --job J (a job with a snapshot of the real board) or --like NAME')
        template.scaffold(a.name, job_dir=a.job if a.job != '.' else None, like=a.like)
        return
    if a.cmd == 'init':
        from artpcb import template
        if not a.template:
            sys.exit('init needs --template NAME')
        t = template.Template(a.template)
        d = Path(a.job); d.mkdir(parents=True, exist_ok=True)
        f = d / 'artpcb.json'
        if f.exists():
            sys.exit(f'{f} exists already')
        (d / 'art').mkdir(exist_ok=True)
        f.write_text(json.dumps(dict(template=t.dir.name, tag='A', mode='pixel', sources=dict(front='art/front.png', back='art/back.png'),
                                     fields=t.c.get('fields', {}), figure=dict(front={}, back={}),
                                     elements=dict(front=dict(remove=[], set={}, add=[]), back=dict(remove=[], set={}, add=[]))),
                                indent=1, ensure_ascii=False), encoding='utf8')
        print('created', f, '| put the figure pictures in', d / 'art', '| prompt colours:', json.dumps(t.c['tones'].get('prompt', {}), ensure_ascii=False))
        return
    if a.cmd == 'prompt' and not (Path(a.job) / 'artpcb.json').exists():       # no job yet: the template's own texts
        import tempfile
        if not a.template:
            sys.exit('prompt needs --job J or --template NAME')
        a.job = str(Path(tempfile.gettempdir()) / f'artpcb-prompt-{a.template}')
        Path(a.job).mkdir(parents=True, exist_ok=True)
        (Path(a.job) / 'artpcb.json').write_text(json.dumps(dict(template=a.template, tag='TPL')), encoding='utf8')
    if a.cmd == 'template':
        import tempfile
        from artpcb import template, render
        name = a.name or a.template
        jd = Path(a.job) if a.job != '.' or (Path(a.job) / 'artpcb.json').exists() else Path(tempfile.gettempdir()) / f'artpcb-template-{name}'
        jd.mkdir(parents=True, exist_ok=True)
        if not (jd / 'artpcb.json').exists():
            (jd / 'artpcb.json').write_text(json.dumps(dict(template=name, tag='TPL')), encoding='utf8')
    job = Job(a.job if a.cmd != 'template' else jd)
    if job.c.get('template') and 'process' not in job.raw:
        from artpcb import template as _t
        job.c['process'] = _t.Template(job.c['template']).c.get('process', job.c['process'])
    if a.cmd == 'template':
        if a.name:
            job.c['template'] = a.name
        job.tag = job.c['tag'] = 'TPL'
        B, tpl, outs, fails = template.build(job, sides, with_figure=False)
        px = a.px or 16
        rows = [[(('正面' if s == 'front' else '背面') + ' · 空模板', template.preview_tiles(job, B, s, L, W, px)) for s, (L, W) in outs.items()]]
        out = Path(a.out) if a.out else job.p('out', f'template-{tpl.dir.name}.png')
        print(out, render.sheet(rows, out))
        if fails:
            print('HARD RULE FAILURES:\n  ' + '\n  '.join(fails)); sys.exit(2)
        return
    if a.tag:
        job.tag = job.c['tag'] = a.tag

    if a.cmd == 'snapshot':
        if a.cli or a.session:
            job.save(eda={k: v for k, v in dict(cli=a.cli, session=a.session).items() if v})
            job = Job(a.job)
        from artpcb.eda import Eda
        from artpcb import live
        from artpcb.board import Board
        st = live.snapshot(job, Eda(job))
        job = Job(a.job)
        B = Board(job)
        art = [i for i in st['images'] if i['layer'] in ART_LAYERS]
        print(json.dumps(dict(editor=st['version'], online=st['online'], project=st['projectName'], tree=st['tree'], pcbs=st['pcbs'],
                              board=B.summary(), outline_primitives=len(st['lines']), fills=len(st['fills']),
                              artwork_images={i['layer']: i['id'] for i in art}, other_images=len(st['images']) - len(art),
                              other_primitives=st['others'], drc_rule=st['rule']), indent=1, ensure_ascii=False))
        busy = {k: v for k, v in st['others'].items() if v}
        if busy:
            print('NOTE: the board also holds', busy, '- artwork does not avoid these automatically; add keepouts to artpcb.json.')
        return

    if not job.c.get('template'):
        sys.exit('artpcb.json has no "template": create the job with `init --template NAME`')
    from artpcb import template
    B, tpl = template.board_for(job)
    if B.from_template and a.cmd in ('install', 'verify', 'drc', 'package'):
        sys.exit('no snapshot of a real board yet - run `snapshot` on the target PCB first')

    if a.cmd == 'prompt':
        from artpcb import prompt
        if a.image and len(a.image) != len(sides):
            sys.exit('give one --image per side, in the order of the sides (e.g. `prompt front --image raw.png`)')
        sys.exit(prompt.run(job, B, tpl, sides, a.image, a.out))
    if a.cmd == 'check-art':
        from artpcb import artcheck
        sys.exit(artcheck.run(job, B, tpl, sides))
    if a.cmd == 'build':
        job.fresh = a.fresh
        B, tpl, outs, fails = template.build(job, sides)
        if fails:
            print('HARD RULE FAILURES:\n  ' + '\n  '.join(fails)); sys.exit(2)
        print('hard rules OK ->', job.p('layers'))

    elif a.cmd == 'preview':
        from artpcb import render, rules
        tags = (a.tags.split(',') if a.tags else [job.tag])
        rows = []
        px = a.px or (110 if a.crop else 40)
        for c in (a.crop or [f'{sd}:{sd}:0,0,{B.W},{B.H}' for sd in sides]):
            side, name, box = c.split(':'); box = tuple(float(v) for v in box.split(','))
            if a.marks:
                import shapely as _sh

                def hid(t):
                    hp = job.p('layers', f'{t}-{side}-hidden.json')
                    return {i: _sh.from_wkb(bytes.fromhex(v)) for i, v in json.loads(hp.read_text()).items()} if hp.exists() else {}
                rows.append([(f'{t} · {name} · 标记', render.marks(job, B, side, rules.load(job, side, t), hid(t), box, px)) for t in tags])
                continue
            rows.append([(f'{t} · {name} · 模拟成品', render.compose(job, B, side, rules.load(job, side, t), box, px, a.flat)) for t in tags])
        if not a.crop:
            rows = [sum(rows, [])]
        out = Path(a.out) if a.out else job.p('out', f'preview-{"-".join(tags)}{"-detail" if a.crop else ""}{"-flat" if a.flat else ""}{"-marks" if a.marks else ""}.png')
        print(out, render.sheet(rows, out))
        if a.marks:
            print('marks: red = white (silk) thinner than silk_min, orange = gold/bare opening thinner than open_min, '
                  'cyan = dark mask web narrower than cu_min, magenta = figure hidden under a decoration element (labelled)')

    elif a.cmd in ('install', 'verify', 'drc', 'package'):
        from artpcb.eda import Eda
        from artpcb import live
        E = Eda(job)
        if a.cmd == 'install' and a.apply == a.dry_run:
            sys.exit('install needs exactly one of --dry-run / --apply')
        with E.pcb_tab():
            if a.cmd == 'install':
                res = live.install(job, E, B, apply=a.apply)
                if res:
                    print(json.dumps(dict(saved=res['saved'], outlines=res['outlines'], fills=res['fills'],
                                          images=[(i['layer'], i['id'], i['mirror']) for i in res['images']])))
                    print('Installed and saved.  Next: verify, drc, then take a new snapshot before any further install.')
            elif a.cmd == 'verify':
                out = live.verify(job, E, B, export=not a.no_export)
                print('outline identical to snapshot:', out['outline_identical_to_snapshot'], '| all layers match:', out['ok'])
            elif a.cmd == 'drc':
                r = live.drc(job, E)
                print(json.dumps({k: r[k] for k in ('verdict', 'check', 'rule', 'err')}, ensure_ascii=False), '| detailed:', json.dumps(r['detailed'], ensure_ascii=False)[:600])
                if r['verdict'] == 'inconclusive':
                    print('INCONCLUSIVE: the API returned no usable verdict. Say so, and ask the user to run 设计 > 检查DRC in the editor.')
            else:
                res = live.export_online(job, E, B)
                print(json.dumps(res, ensure_ascii=False))
                O = job.p('out')
                G = O / 'gerber'; G.mkdir(exist_ok=True)
                for f in job.p('gerber').glob('Gerber_*'):
                    shutil.copy(f, G / f.name)
                C = O / 'checks'; C.mkdir(exist_ok=True)
                for f in list(job.p('layers').glob(f'{job.tag}-*-check.json')) + [job.p('state', 'install-result.json'), job.p('state', 'board.json')]:
                    if f.exists():
                        shutil.copy(f, C / f.name)
                for f in list(O.glob('gerber-verify-*.json')) + list(O.glob('drc-result-*.json')):
                    shutil.copy(f, C / f.name)
                S = O / 'source-art'; S.mkdir(exist_ok=True)
                for s in ('front', 'back'):
                    shutil.copy(job.src(s), S / job.src(s).name)
                zp = O / f'{a.name or (job.c["eda"].get("projectName") or "artpcb")}-{job.tag}.zip'
                zp.unlink(missing_ok=True)
                with zipfile.ZipFile(zp, 'w', zipfile.ZIP_DEFLATED) as z:
                    for p in sorted(O.rglob('*')):
                        if p.is_file() and p.suffix != '.zip':
                            z.write(p, p.relative_to(O).as_posix())
                print(zp, zp.stat().st_size // 1024, 'KB', len(zipfile.ZipFile(zp).namelist()), 'files')


if __name__ == '__main__':
    main()
