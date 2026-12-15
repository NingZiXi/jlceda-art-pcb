"""Synthetic figure pictures for `artpcb.py selftest` (no third-party art).

They use every prompt colour of pass-blue: dark ground, mid / pale transition colours (become halftone), light,
white strokes from 0.08 to 0.4 mm wide (some below the silk minimum on purpose), small gold accents, a laminate-colour
("bare") cloud, and a soft dark -> light gradient.  A light blur makes the edges anti-aliased like a real picture
(gold next to light blue then mixes to a greenish colour that must NOT be read as bare).
"""
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

C = dict(dark=(10, 29, 55), mid=(35, 91, 145), light=(79, 146, 215), pale=(165, 200, 235), white=(250, 253, 253),
         gold=(200, 160, 70), bare=(153, 187, 119))


def _scene(w, h, seed):
    rng = np.random.default_rng(seed)
    im = Image.new('RGB', (w, h), C['dark'])
    d = ImageDraw.Draw(im)
    # gradient band (dark -> light), lower third
    g = np.zeros((h // 6, w, 3), 'f')
    t = np.linspace(0, 1, w)[None, :, None]
    g[:] = np.array(C['dark']) * (1 - t) + np.array(C['light']) * t
    im.paste(Image.fromarray(g.astype('u1')), (0, int(h * 0.62)))
    # mountains: light with mid shadows
    for k in range(4):
        x0 = int(w * (k / 4 - 0.1)); x1 = int(w * (k / 4 + 0.45)); top = int(h * (0.36 + 0.04 * (k % 2)))
        d.polygon([(x0, int(h * 0.6)), ((x0 + x1) // 2, top), (x1, int(h * 0.6))], fill=C['light'])
        d.polygon([((x0 + x1) // 2, top), (x1, int(h * 0.6)), ((x0 + x1) // 2 + w // 20, int(h * 0.6))], fill=C['mid'])
    # pale cloud highlights and a bare (laminate) cloud
    for k in range(5):
        cx, cy, r = int(w * (0.15 + 0.18 * k)), int(h * 0.3), int(w * 0.07)
        d.ellipse([cx - r, cy - r // 2, cx + r, cy + r // 2], fill=C['pale'])
    for k in range(4):
        cx, cy, r = int(w * (0.25 + 0.15 * k)), int(h * 0.2), int(w * 0.09)
        d.ellipse([cx - r, cy - r // 2, cx + r, cy + r // 2], fill=C['bare'])
    # a "figure": white body with dark ink strokes, gold accents
    cx = w // 2
    d.ellipse([cx - w * 0.12, h * 0.42, cx + w * 0.12, h * 0.52], fill=C['white'])            # head
    d.polygon([(cx - w * 0.18, h * 0.53), (cx + w * 0.18, h * 0.53), (cx + w * 0.24, h * 0.9), (cx - w * 0.24, h * 0.9)], fill=C['white'])
    for k in range(12):                                                                       # ink strokes of growing width
        y = h * (0.56 + 0.026 * k); lw = 1 + k // 2
        d.line([(cx - w * 0.17, y), (cx + w * 0.17, y + 6)], fill=C['dark'], width=lw)
    for k in range(8):                                                                        # white strokes on dark
        x = w * (0.06 + 0.012 * k * k); lw = 1 + k
        d.line([(x, h * 0.05), (x + w * 0.05, h * 0.3)], fill=C['white'], width=lw)
    d.ellipse([cx - w * 0.05, h * 0.46, cx - w * 0.02, h * 0.475], fill=C['gold'])           # eyes
    d.ellipse([cx + w * 0.02, h * 0.46, cx + w * 0.05, h * 0.475], fill=C['gold'])
    d.line([(cx + w * 0.2, h * 0.55), (cx + w * 0.45, h * 0.35)], fill=C['gold'], width=max(4, w // 90))   # a sword
    for _ in range(40):                                                                       # scattered small marks
        x, y = rng.uniform(0.05, 0.95) * w, rng.uniform(0.62, 0.95) * h
        d.ellipse([x - 3, y - 2, x + 3, y + 2], fill=C['white'])
    return im.filter(ImageFilter.GaussianBlur(0.8))


def make(dst):
    _scene(1030, 2400, 1).save(dst / 'front.png')
    _scene(1000, 2000, 2).save(dst / 'back.png')
