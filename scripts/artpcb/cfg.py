"""Job configuration.  A *job* is one folder for one board:

  artpcb.json      settings: template, fields, figure placement, element overrides, eda session (this file lists the keys)
  art/             the two figure pictures (front / back)
  state/           snapshot of the live board: board.json, outline.gko (written by `snapshot`)
  layers/          {TAG}-{side}-{cu|op|si}.wkb and {TAG}-{side}-check.json (written by `build`)
  gerber/          Gerber exported back from the editor for verification
  out/             previews, checks, online export, zip

Coordinates used everywhere in the config: millimetres in the VIEW of that side, origin at the top-left corner of
the board's bounding box, y pointing down.  "front" is the normal top view.  "back" is the board flipped
left-to-right, i.e. what you see when you hold the finished board and look at its back.
"""
import json, copy
from pathlib import Path

# process rules, mm.  The first block is hard clearances and never relaxed; the second block only matters
# in "production" mode (in "fine" mode strokes keep their drawn width, see references/process-rules.md).
RULES = dict(
    cu_edge=0.32,        # copper / mask opening to board outline and cut-outs
    silk_edge=0.20,      # silkscreen to board outline and cut-outs
    keepout=0.40,        # artwork to protected primitives (QR placeholder, ...) and config keep-outs
    cu_over_open=0.06,   # copper extends this far beyond every gold mask opening
    cu_to_bare=0.08,     # copper kept this far from a bare opening (no copper: the laminate shows) - mask registration
    silk_to_open=0.003,  # silk <-> opening gap.  0.003 = touching (series look); 0.08 = safe production value
    cu_min=0.10, cu_target=0.14,
    silk_min=0.15, silk_target=0.17,
    open_min=0.12, open_target=0.16,
    simplify=0.003,
    enig_warn_pct=20,    # gold area above this % of one side -> a note (PCB_lightgraph's rule of thumb for ENIG art boards; confirm with the fab)
)
# "pixel" mode (PCB_lightgraph's way): the picture's pixels go to the layers as they are.  Only the hard clearances
# above stay; the copper under a gold opening is the opening itself, silk may touch an opening.
PIXEL_RULES = dict(cu_over_open=0.0, cu_to_bare=0.0, silk_to_open=0.0, simplify=0.001)

# simulated finished-board colours.  A process name is "<mask>-<finish>-<silk>", e.g. blue-enig-white, red-osp-white.
#   mask:   (mask over bare laminate, mask over copper)     finish: plated opening     silk: ink
#   fr4:    a mask opening with no copper - the laminate itself shows (the "bare" tone)
# Red / purple masks, OSP and the laminate colour follow PCB_lightgraph's defaults (tomatorigid, MIT); the others were
# matched to finished boards.
MASKS = {
    'black': ((34, 34, 36), (42, 42, 44)),
    'yellow': ((200, 157, 30), (238, 198, 50)),
    'blue': ((14, 42, 120), (32, 78, 168)),
    'green': ((16, 78, 44), (34, 112, 62)),
    'white': ((232, 232, 226), (244, 244, 240)),
    'red': ((128, 14, 18), (170, 34, 34)),
    'purple': ((40, 12, 52), (70, 30, 90)),
}
FINISHES = {'enig': (218, 182, 98), 'hasl': (196, 198, 202), 'osp': (240, 170, 147)}
SILKS = {'white': (242, 242, 240), 'black': (28, 28, 30)}
FR4 = (153, 187, 119)
# finished boards whose colours were measured differ slightly from the generic table: keep them exact
PALETTES = {
    'black-enig-white': dict(mask_fr4=(34, 34, 36), mask_cu=(42, 42, 44), silk=(242, 241, 236), metal=(222, 186, 92)),
    'yellow-enig-white': dict(mask_fr4=(200, 157, 30), mask_cu=(238, 198, 50), silk=(244, 242, 234), metal=(216, 186, 112)),
    'black-hasl-white': dict(mask_fr4=(34, 34, 36), mask_cu=(42, 42, 44), silk=(242, 241, 236), metal=(196, 198, 202)),
}


def palette(name):
    """process name -> colour dict (mask_fr4, mask_cu, silk, metal, fr4, finish)."""
    try:
        mk, fi, si = name.split('-')
        base = dict(mask_fr4=MASKS[mk][0], mask_cu=MASKS[mk][1], silk=SILKS[si], metal=FINISHES[fi])
    except (ValueError, KeyError):
        raise SystemExit(f'unknown process {name!r}: use <mask>-<finish>-<silk> with mask {sorted(MASKS)}, '
                         f'finish {sorted(FINISHES)}, silk {sorted(SILKS)}, or give a colour dict')
    return dict(base, **PALETTES.get(name, {}), fr4=FR4, finish=fi)


DEFAULT = dict(
    eda=dict(cli='', session='', project='', pcb='', projectName=''),
    template='',            # name of a folder in templates/ (decoration, outline, tones, default process and fields)
    process='black-enig-white',   # finished colours; a template job takes the template's process unless set here
    mode='fine',            # "fine": design first, nothing thickened or dropped.  "production": widen / drop to process minimum
                            # "pixel": the figure's pixels as they are (no smoothing, no tracing), only the hard clearances
    tag='A',                # version label of the generated layers
    sources=dict(front='', back=''),   # figure pictures
    fields={},              # text that goes into the template's {placeholders}
    figure=dict(front={}, back={}),    # placing the picture: scale, anchor, offset, fit (see references/templates.md)
    elements=dict(front={}, back={}),  # per-board element overrides: remove / set / add
    rules={}, keepouts=dict(front=[], back=[]),
    font='C:/Windows/Fonts/arialbd.ttf',
)
ART_LAYERS = {1: ('front', 'cu'), 2: ('back', 'cu'), 3: ('front', 'si'), 4: ('back', 'si'), 5: ('front', 'op'), 6: ('back', 'op')}
OUTLINE_LAYER = 11


class Job:
    def __init__(self, path='.'):
        p = Path(path).resolve()
        self.dir = p if p.is_dir() else p.parent
        self.file = self.dir / 'artpcb.json'
        raw = json.loads(self.file.read_text(encoding='utf8')) if self.file.exists() else {}
        c = copy.deepcopy(DEFAULT)
        for k, v in raw.items():
            if isinstance(v, dict) and isinstance(c.get(k), dict) and k not in ('fields',):
                c[k].update(v)
            else:
                c[k] = v
        self.c, self.raw = c, raw
        self.rules = {**RULES, **(PIXEL_RULES if c['mode'] == 'pixel' else {}), **c['rules']}
        self.tag = c['tag']
        for d in ('state', 'layers', 'gerber', 'out'):
            (self.dir / d).mkdir(parents=True, exist_ok=True)

    # --- paths
    def p(self, *a):
        return self.dir.joinpath(*a)

    def src(self, side):
        s = self.c['sources'].get(side)
        if not s:
            raise SystemExit(f'artpcb.json: sources.{side} is not set')
        q = Path(s) if Path(s).is_absolute() else self.dir / s
        if not q.exists():
            raise SystemExit(f'source image not found: {q}')
        return q

    def layer(self, side, key, tag=None):
        return self.p('layers', f'{tag or self.tag}-{side}-{key}.wkb')

    # --- settings
    @property
    def fine(self):
        return self.c['mode'] in ('fine', 'pixel')

    @property
    def pixel(self):
        return self.c['mode'] == 'pixel'

    @property
    def palette(self):
        pr = self.c['process']
        if isinstance(pr, dict):
            return dict(dict(fr4=FR4, finish='enig'), **pr)
        return palette(pr)

    def save(self, **updates):
        """write changed top-level keys back to artpcb.json (keeps everything the user wrote)."""
        for k, v in updates.items():
            if isinstance(v, dict) and isinstance(self.raw.get(k), dict):
                self.raw[k].update(v)
            else:
                self.raw[k] = v
        self.file.write_text(json.dumps(self.raw, indent=1, ensure_ascii=False), encoding='utf8')
