"""Source of templates/pass-blue/template.json: the Endfield pass, drawn in code after the Warfarin decoration
(the first board of the series).  Edit the element lists here and run  python make_template.py  to regenerate.

Layers: elements with under=True (circuits, chip bars) lie below the figure; everything else (contours, frame, text,
barcodes, QR frame) is on top of it.  The contours are a fixed vector asset (assets/*-contours.wkb), traced once from the
Warfarin decoration image; per board, extra contours that follow the figure's own scenery are added with elements.add.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from artpcb.tplkit import trace as tr, bus, write, TONES_BLUE

T = Path(__file__).resolve().parents[1]
CJK = 'C:/Windows/Fonts/msyhbd.ttc'

front = [
  # ---------- background: circuits (light); the figure covers them. contours (gold) sit on top
  tr('circ-tl-1', [[9.25, 1.55], [9.25, 2.9], [13.0, 6.65]], 'ring'),
  tr('circ-tl-2', [[7.15, 2.9], [10.4, 6.15]], 'ring'),
  tr('circ-top-diag', [[11.2, 10.0], [19.8, 18.6]], end='ring'),
  tr('circ-top-a', [[16.4, 10.8], [24.2, 10.8], [28.6, 6.4]], 'ring', 'ring'),
  tr('circ-top-b', [[16.4, 12.2], [25.4, 12.2], [28.6, 9.0]], 'ring', 'ring'),
  tr('circ-top-c', [[19.6, 13.6], [26.6, 13.6], [28.6, 11.6]], 'ring', 'ring'),
  tr('circ-top-d', [[22.8, 25.3], [25.0, 25.3], [27.2, 27.5]], 'ring'),
  bus('circ-main', [6.95, 15.4], [['S', 10.6], ['SE', 3.4], ['E', 21.5], ['SE', 3.0], ['S', 36.0]], 4, 0.62, 'left', 'ring', ('ring', 'pad'), end_stagger=1.6, start_stagger=1.5),
  bus('circ-left', [7.15, 31.0], [['S', 13.5]], 2, 0.8, 'left', 'ring', ('ring', 'pad'), end_stagger=1.0),
  bus('circ-mid-l', [12.2, 33.8], [['S', 4.0], ['SW', 1.4], ['S', 8.0]], 2, 0.7, 'left', 'ring', ('ring',)),
  bus('circ-mid', [17.9, 35.6], [['W', 2.2], ['SW', 1.5], ['S', 14.0], ['SE', 1.2], ['S', 4.0]], 3, 0.62, 'left', 'ring', ('ring', 'pad')),
  bus('circ-left2', [9.6, 19.0], [['S', 8.0], ['SE', 2.0], ['S', 14.0]], 2, 0.7, 'left', 'ring', ('ring',), start_stagger=1.2),
  bus('circ-right', [34.6, 36.0], [['S', 9.0], ['SW', 2.5], ['S', 4.0]], 2, 0.7, 'right', 'ring', ('ring',), start_stagger=1.0),
  tr('circ-right-2', [[28.4, 16.0], [26.6, 17.8], [26.6, 22.6]], 'ring', 'ring'),
  dict(id='chip-h', type='hatch', box=[19.2, 30.7, 24.4, 31.9], pitch=0.95, w=0.4, slant=0, tone='light', under=True),
  dict(id='chip-v', type='hatch', box=[35.2, 45.0, 36.1, 48.6], pitch=0.7, w=0.35, slant=0, orient='v', tone='light', under=True),
  bus('circ-br', [31.8, 76.1], [['S', 1.6], ['SE', 1.8], ['E', 7.4]], 3, 0.75, 'left', 'ring', ('none',)),
  tr('circ-br-2', [[30.6, 80.9], [31.2, 81.5], [41.3, 81.5]], 'ring'),
  dict(id='contours', type='wkb', file='assets/front-contours.wkb', tone='gold'),  # traced from the Warfarin decoration; on top of the figure (as on the finished board)
  # ---------- frame (over the figure)
  dict(id='rail-out', type='rect', box=[2.95, 0.9, 3.75, 52.6], tone='gold'),
  dict(id='rail-band', type='rect', box=[3.8, 0.45, 5.28, 52.4], tone='light'),
  dict(id='rail-in', type='poly', pts=[[5.5, 0.45], [5.87, 0.45], [5.87, 99.15], [5.42, 99.15], [5.42, 58.8], [5.28, 58.5], [5.28, 18.2], [5.5, 17.9]], tone='gold'),
  dict(id='barcode', type='barcode', box=[30.77, 2.44, 35.58, 26.5], seed=7, unit=0.15),
  dict(id='stripes', type='hatch', box=[36.66, 1.95, 37.78, 14.55], pitch=1.89, w=0.95, slant=0.95, orient='v', tone='white'),
  dict(id='bar-gold', type='rect', box=[36.66, 14.95, 37.74, 24.78], tone='gold'),
  dict(id='title1', type='text', text='{name1}', x=7.1, top=6.25, cap=2.75, max_w=22.0),
  dict(id='title2', type='text', text='{name2}', x=7.1, top=9.85, cap=2.75, max_w=22.0),
  dict(id='logo', type='wkb', file='assets/logo-{logo}.wkb', fit=[7.4, 52.0, 15.7, 59.1], align='bottom', tone='white'),   # as on the Warfarin card: 1.2 mm above the quote
  dict(id='quote1', type='text', text='{quote1}', x=7.2, top=60.65, cap=0.95, max_w=26, backing=dict(tone='light', pad=[0.25, 0.25])),
  dict(id='quote2', type='text', text='{quote2}', x=7.2, top=62.5, cap=0.95, max_w=26, font=CJK, backing=dict(tone='light', pad=[0.25, 0.25])),
  dict(id='quote3', type='text', text='{quote3}', x=7.2, top=64.35, cap=0.95, max_w=26, backing=dict(tone='light', pad=[0.25, 0.25])),
  dict(id='xmark1', type='xmark', c=[39.85, 76.4], size=1.25, w=0.2, gap=0.25),
  dict(id='xmark2', type='xmark', c=[39.85, 87.6], size=1.25, w=0.2, gap=0.25),
  dict(id='rule', type='line', pts=[[41.65, 83.42], [30.4, 83.42], [29.1, 84.72]], w=0.22, tone='gold'),
  dict(id='hatch', type='hatch', box=[34.19, 84.3, 40.47, 85.46], pitch=0.9, w=0.5, slant=0.9, tone='gold', plate=0.25),
  dict(id='tag1', type='text', text='{tag1}', x=3.2, top=86.3, cap=0.93, rot=270, max_w=8.6, tone='gold'),
  dict(id='tag2', type='text', text='{tag2}', x=1.78, top=86.36, cap=0.93, rot=270, max_w=8.6, tone='gold'),
  dict(id='icon', type='rect', box=[1.64, 95.67, 4.29, 98.09], w=0.2, chamfer=0.35, tone='gold'),
  dict(id='icon-plus', type='poly', pts=[[2.87, 96.15], [3.07, 96.15], [3.07, 96.78], [3.7, 96.78], [3.7, 96.98], [3.07, 96.98], [3.07, 97.61], [2.87, 97.61], [2.87, 96.98], [2.24, 96.98], [2.24, 96.78], [2.87, 96.78]], tone='gold'),
  dict(id='block', type='poly', pts=[[5.87, 93.73], [8.36, 93.73], [8.36, 95.84], [10.72, 95.84], [10.72, 98.07], [5.87, 98.07]], tone='gold'),
  dict(id='bar-frame', type='rect', box=[11.66, 95.4, 40.88, 98.41], w=0.3, tone='gold'),
  dict(id='bar', type='rect', box=[11.98, 95.74, 40.56, 98.07], tone='white'),
]
back = [
  tr('circ-tl-1', [[9.25, 1.55], [9.25, 2.6], [13.0, 6.35]], 'ring'),
  tr('circ-tl-2', [[6.5, 3.1], [9.6, 6.2]], 'ring'),
  tr('circ-tl-3', [[6.6, 5.2], [7.8, 6.4]], 'ring'),
  tr('circ-tr-1', [[32.3, 1.55], [32.3, 2.5], [28.4, 6.4]], 'ring'),
  tr('circ-tr-2', [[34.6, 3.1], [30.6, 7.1]], 'ring'),
  tr('circ-tr-3', [[34.6, 5.6], [33.8, 5.6], [32.6, 6.8]], 'ring'),
  bus('circ-right', [34.95, 16.4], [['S', 6.6], ['SW', 6.0], ['S', 6.0]], 4, 0.8, 'right', 'ring', ('pad',), start_stagger=1.4),
  bus('circ-mid', [19.4, 20.4], [['S', 4.5]], 5, 0.8, 'left', None, ('pad',)),
  bus('circ-left', [10.0, 21.4], [['S', 3.0], ['SE', 4.5], ['E', 4.2]], 6, 0.75, 'right', 'ring', ('pad',), start_stagger=-0.0),
  bus('circ-left-low', [15.0, 32.6], [['W', 10.2], ['SW', 2.4], ['S', 8.5], ['SW', 7.0]], 4, 0.7, 'left', 'pad', ('none',)),
  tr('circ-left-diag', [[15.2, 36.6], [9.6, 36.6], [7.0, 39.2], [7.0, 45.0], [0.4, 51.6]], 'pad'),
  dict(id='contours', type='wkb', file='assets/back-contours.wkb', tone='gold'),  # traced from the Warfarin decoration; on top of the figure (as on the finished board)
  dict(id='stripes', type='hatch', box=[4.08, 1.8, 5.28, 14.4], pitch=1.89, w=0.95, slant=0.95, orient='v', tone='white'),
  dict(id='bar-gold', type='rect', box=[4.08, 14.75, 5.28, 24.7], tone='gold'),
  dict(id='rail-in', type='rect', box=[35.95, 0.45, 36.35, 82.45], tone='gold'),
  dict(id='rail-band', type='rect', box=[36.45, 0.3, 38.0, 52.3], tone='light'),
  dict(id='rail-out', type='rect', box=[38.1, 0.9, 38.95, 52.6], tone='gold'),
  dict(id='title1', type='text', text='{brand1}', x=7.46, top=7.12, cap=3.87, width=26.34),
  dict(id='title2', type='text', text='{brand2}', x=7.4, top=11.86, cap=3.27, width=26.31),
  dict(id='sub1', type='text', text='{sub1}', x=7.3, top=16.0, cap=1.25, max_w=27.5),
  dict(id='sub2', type='text', text='{sub2}', x=7.3, top=17.95, cap=1.25, max_w=27.5),
  dict(id='target', type='target', c=[15.4, 22.4], r=1.1, w=0.22, tick=0.95, gap=0.35, dot=0.7),
  dict(id='target2', type='target', c=[2.25, 65.0], r=0.62, w=0.18, tick=0.42, gap=0.2, dot=0.45),
  dict(id='xmark', type='xmark', c=[2.2, 69.6], size=1.0, w=0.18, gap=0.2),
  dict(id='barcode', type='barcode', box=[38.4, 60.3, 40.62, 80.6], seed=11, unit=0.15),
  dict(id='stamp', type='text', text='{stamp}', x=36.95, top=80.55, cap=0.85, rot=90, max_w=20.4),
  dict(id='hatch', type='hatch', box=[34.25, 82.9, 40.56, 84.06], pitch=0.9, w=0.5, slant=0.9, tone='gold', plate=0.25),
  dict(id='pins', type='bus', start=[39.2, 85.0], path=[['S', 2.5], ['SW', 1.27], ['S', 2.8]], n=3, pitch=0.9, side='right', w=0.22, start_cap='square', end_caps=['square'], tone='gold'),
  dict(id='pins-r', type='trace', pts=[[41.0, 88.2], [40.6, 88.2], [39.75, 89.05], [39.75, 91.2]], w=0.22, end='square', tone='gold'),
  dict(id='plate-edge', type='trace', pts=[[36.05, 84.45], [36.05, 91.2]], w=0.36, end='square', tone='gold'),
  dict(id='plate-diag', type='line', pts=[[36.05, 86.9], [31.9, 91.05], [29.6, 91.05]], w=0.36, tone='gold'),
  dict(id='name', type='text', text='{name_full}', x=1.9, top=82.85, cap=1.48, max_w=22.5, plate=0.3),
  dict(id='name2', type='text', text='{name_line2}', x=1.9, top=85.15, cap=1.48, max_w=22.5, plate=0.3),
  dict(id='archive', type='text', text='{archive}', x=1.9, top=87.65, cap=0.82, max_w=23.5, tone='gold', plate=0.3),
  dict(id='qr-frame', type='qr_frame', gap=0.45, w=0.3, corner_w=0.45, corner_len=1.0, chamfer=0.25, tone='gold'),
  tr('qr-a', [[34.2, 93.35], [31.0, 93.35], [29.9, 92.25]], 'smd', 'ring', tone='gold', under=False),
  tr('qr-b', [[34.2, 94.25], [29.0, 94.25], [26.6, 91.85]], 'smd', tone='gold', under=False),
  tr('qr-c', [[34.2, 95.15], [28.5, 95.15]], 'smd', 'pad', tone='gold', under=False),
  tr('qr-d', [[34.2, 96.05], [30.0, 96.05], [28.9, 97.15], [26.6, 97.15]], 'smd', tone='gold', under=False),
  tr('qr-e', [[34.2, 96.95], [30.6, 96.95], [28.7, 98.85]], 'smd', tone='gold', under=False),
  dict(id='bar-frame', type='rect', box=[0.95, 95.4, 27.1, 98.4], w=0.3, tone='gold'),
  dict(id='bar', type='rect', box=[1.28, 95.73, 26.77, 98.07], tone='white'),
]
write(T, name='pass-blue', title='终末地通行证（华法林版式）42×99.5 挂绳卡', process='blue-enig-white',
         note='Code-drawn after the Warfarin decoration (first board of the series). Every coordinate is mm in the view of its side. '
              'Circuits are background (under: the figure covers them); contours, frame, text, barcodes, QR frame are on top of the figure.',
         tones=TONES_BLUE,
         fields=dict(logo='rhodes', name1='WARFARIN', name2='R106', quote1='I HAVE ALWAYS BEEN ME', quote2='我依然是我', quote3='',
                     tag1='OPERATOR OF', tag2='ENDFIELD', brand1='ENDFIELD', brand2='INDUSTRIES',
                     sub1='TALOS-II MEDICAL DIVISION', sub2='CONFIDENTIAL ARCHIVE', name_full='BLOOD SPECIOLOGY', name_line2='ARCHIVE',
                     archive='SARKAZ MEDICAL RESEARCH // SECTOR-106', stamp='CONFIDENTIAL // RESTRICTED ACCESS'),
         front=dict(figure=dict(window='board', plates=[[2.6, 0, 5.95, 57], [29.9, 0, 38.2, 25.4], [0, 93.4, 42, 99.5]], fit='cover', anchor=[0.5, 0.5], halftone={}), elements=front),
         back=dict(figure=dict(window=[[0, 19.2], [35.7, 19.2], [35.7, 86.45], [31.7, 90.45], [0, 90.45]], plates=[], fit='cover', anchor=[0.5, 0.5], halftone={}), elements=back))
