"""Spelling and sanity check of a job's artpcb.json against what the pipeline reads.  A misspelt key is otherwise
ignored without a word (`pich` instead of `pitch` -> default halftone).  Returns warnings, never stops the build.
"""
import difflib
from .cfg import DEFAULT, RULES, palette
from . import effects

FIGURE = {'window', 'plates', 'fit', 'scale', 'anchor', 'offset', 'upsample', 'sigma', 'island', 'speck_px', 'smooth_px', 'close', 'halftone', 'edges'}
SIDES = ('front', 'back')


def _unknown(where, got, known, out):
    for k in got:
        if str(k).startswith('_') or k in known:
            continue
        near = difflib.get_close_matches(str(k), [str(x) for x in known], n=1, cutoff=0.6)
        out.append(f'{where}: unknown key "{k}"' + (f' - did you mean "{near[0]}"?' if near else f' (known: {", ".join(sorted(map(str, known)))})'))


def lint(job, tpl=None):
    raw, out = job.raw, []
    _unknown('artpcb.json', raw, set(DEFAULT) | {'note', 'comment'}, out)
    for k in ('sources', 'figure', 'elements', 'keepouts'):
        if isinstance(raw.get(k), dict):
            _unknown(k, raw[k], SIDES, out)
    _unknown('rules', raw.get('rules', {}), RULES, out)
    if raw.get('mode', 'fine') not in ('fine', 'production', 'pixel'):
        out.append(f'mode: "{raw["mode"]}" - use fine, pixel or production')
    if isinstance(raw.get('process'), str):
        try:
            palette(raw['process'])
        except SystemExit as e:
            out.append(f'process: {e}')
    for s, f in (raw.get('figure') or {}).items():
        if not isinstance(f, dict):
            continue
        _unknown(f'figure.{s}', f, FIGURE, out)
        if f.get('fit', 'cover') not in ('cover', 'contain'):
            out.append(f'figure.{s}.fit: "{f["fit"]}" - use cover or contain')
        for eff, known in (('halftone', effects.HALFTONE), ('edges', effects.EDGES)):
            if isinstance(f.get(eff), dict):
                _unknown(f'figure.{s}.{eff}', f[eff], known, out)
        h = f.get('halftone')
        if isinstance(h, dict):
            if h.get('shape', 'round') not in ('round', 'square', 'irregular'):
                out.append(f'figure.{s}.halftone.shape: "{h["shape"]}" - use round, square or irregular')
            if h.get('arrangement', 'grid') not in effects.LATTICE:
                out.append(f'figure.{s}.halftone.arrangement: "{h["arrangement"]}" - use {" or ".join(sorted(effects.LATTICE))}')
    if tpl is not None:
        _unknown('fields', raw.get('fields', {}), set(tpl.c.get('fields', {})), out)
        for s, ov in (raw.get('elements') or {}).items():
            if s not in SIDES or not isinstance(ov, dict):
                continue
            _unknown(f'elements.{s}', ov, {'remove', 'set', 'add'}, out)
            ids = {e.get('id') for e in tpl.c['sides'][s].get('elements', [])} | {e.get('id') for e in ov.get('add', [])}
            for i in list(ov.get('remove', [])) + list(ov.get('set', {})):
                if i not in ids:
                    near = difflib.get_close_matches(str(i), [str(x) for x in ids if x], n=1, cutoff=0.6)
                    out.append(f'elements.{s}: no element "{i}" on this side' + (f' - did you mean "{near[0]}"?' if near else ''))
    return out
