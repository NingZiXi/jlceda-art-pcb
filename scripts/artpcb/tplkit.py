"""Helpers for writing a template's src/make_template.py (each template folder generates its own template.json).

    import sys; from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
    from artpcb.tplkit import trace, bus, write
    T = Path(__file__).resolve().parents[1]
    front = [trace('circ-1', [[5, 5], [9, 9]], 'ring'), dict(id='title1', type='text', text='{name1}', x=6, top=6, cap=3)]
    write(T, name='my-card', title='...', process='blue-enig-white', tones=TONES_BLUE, fields=dict(name1='NAME'),
          front=dict(figure=dict(window='board', plates=[]), elements=front),
          back=dict(figure=dict(window='board', plates=[]), elements=[]))

write() checks the template before saving it: unique element ids per side, known element types, every {field} used by a
text element has a default in `fields`, wkb files exist, the board/ folder is complete.
"""
import json, re
from pathlib import Path

ELEMENT_TYPES = {'border', 'rect', 'poly', 'line', 'xmark', 'hatch', 'barcode', 'text', 'target', 'circle', 'wkb', 'qr_frame', 'trace', 'bus'}
TONES = {'light', 'white', 'gold', 'bare', 'dark'}

# colour prototypes for the figure classification (four tones).  "mid" (dark/light) and "pale" (light/white) are the two
# transition colours of the prompt: drawn as halftone dots when the figure has "halftone", else merged into light.
# "bare" is the laminate colour (mask opened, no copper) - optional in the prompt, a fifth finished colour.
# Copy one into a new template and adjust it to the prompt colours of that template.
TONES_BLUE = {
    "prompt": {"深蓝(底色)": "#0A1D37", "中蓝(过渡)": "#235B91", "浅蓝": "#4F92D7", "淡蓝(过渡)": "#A5C8EB",
               "白": "#FAFDFD", "金": "#C8A046", "基材黄绿(可选)": "#99BB77"},
    "rgb": {"dark": [[10, 29, 55], [5, 37, 79], [35, 64, 97], [20, 45, 80], [14, 42, 120]],
            "mid": [[35, 91, 145], [33, 91, 146], [45, 100, 160]],
            "light": [[79, 146, 215], [77, 144, 214], [100, 160, 225]],
            "pale": [[165, 200, 235]],
            "white": [[250, 253, 253], [235, 240, 242]],
            "bare": [[153, 187, 119]],
            "gold": [[200, 160, 70], [218, 182, 98]]},
    "merge": {"mid": "light", "pale": "light"},
    "gold_rule": True,
}


def trace(i, pts, start=None, end=None, w=0.22, under=True, **k):
    """a decorative circuit trace (background by default)."""
    e = dict(id=i, type='trace', pts=pts, under=under, w=w, **k)
    if start:
        e['start'] = start
    if end:
        e['end'] = end
    if not under:
        e.pop('under')
    return e


def bus(i, start, path, n, pitch=0.62, side='left', sc=None, ec=('ring',), w=0.22, under=True, **k):
    """n parallel traces along one 45-degree path (background by default)."""
    e = dict(id=i, type='bus', start=start, path=path, n=n, pitch=pitch, side=side, w=w, under=under, end_caps=list(ec), **k)
    if sc:
        e['start_cap'] = sc
    if not under:
        e.pop('under')
    return e


def check(tdir, c):
    """-> list of problems (empty = fine)."""
    tdir = Path(tdir)
    bad = []
    for f in ('board.json', 'outline.gko', 'size.json'):
        if not (tdir / 'board' / f).exists():
            bad.append(f'board/{f} missing (copy it from a snapshot: artpcb.py new-template --job ...)')
    for k in ('name', 'title', 'process', 'tones', 'fields', 'sides'):
        if k not in c:
            bad.append(f'template.json: "{k}" missing')
    for side in ('front', 'back'):
        s = c.get('sides', {}).get(side)
        if s is None:
            bad.append(f'sides.{side} missing'); continue
        seen = set()
        for e in s.get('elements', []):
            i = e.get('id')
            if not i:
                bad.append(f'{side}: element without id: {e}')
            elif i in seen:
                bad.append(f'{side}: duplicate id {i!r}')
            seen.add(i)
            if e.get('type') not in ELEMENT_TYPES:
                bad.append(f'{side} {i}: unknown type {e.get("type")!r}')
            if e.get('tone') and e['tone'] not in TONES:
                bad.append(f'{side} {i}: unknown tone {e["tone"]!r}')
            if e.get('type') in ('text', 'wkb'):
                for fld in re.findall(r'{(\w+)}', e.get('text', '') + e.get('file', '')):
                    if fld not in c.get('fields', {}):
                        bad.append(f'{side} {i}: field {{{fld}}} has no default in "fields"')
            if e.get('type') == 'wkb' and e.get('file'):
                fl = c.get('fields', {}); names = re.findall(r'{(\w+)}', e['file'])
                if all(fl.get(n) for n in names):           # an empty field means "no logo"
                    f = e['file'].format_map(fl)
                    if not (tdir / f).exists():
                        bad.append(f'{side} {i}: {f} not found')
    return bad


def write(tdir, name, title, process, tones, fields, front, back, note=''):
    """validate and write <tdir>/template.json."""
    tdir = Path(tdir)
    c = dict(name=name, title=title, process=process, note=note, tones=tones, fields=fields, sides=dict(front=front, back=back))
    bad = check(tdir, c)
    if bad:
        raise SystemExit('template problems:\n  ' + '\n  '.join(bad))
    (tdir / 'template.json').write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding='utf8')
    print(tdir / 'template.json', len(front['elements']), 'front +', len(back['elements']), 'back elements')
    return c
