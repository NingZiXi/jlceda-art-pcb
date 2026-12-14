"""Everything that touches the live editor: snapshot, install (replace image primitives), Gerber verification,
DRC attempt, project export.

Rules this module enforces (they come from real incidents, keep them):
  * only image primitives on artwork layers 1-6 are deleted / created; outline polylines and fills are
    compared byte-for-byte before the change and again before the commit;
  * no project / board / PCB is ever created - the project tree must equal the snapshot or the run stops;
  * one command group per install, rolled back on any failure, saved only after all checks passed;
  * bottom layers: submit TOP-VIEW geometry with horizonMirror = true (the exported bottom Gerber then equals
    that top-view geometry).  Verified against Gerber; do not "pre-mirror" the data.
"""
import json, base64, zlib, io, zipfile, re, time
from pathlib import Path
import numpy as np, shapely as sh
from shapely.affinity import affine_transform as T
from .board import MIL, gko_paths, outline_polys
from .cfg import ART_LAYERS, OUTLINE_LAYER
from . import rules

GERBER = {1: 'Gerber_TopLayer.GTL', 2: 'Gerber_BottomLayer.GBL', 3: 'Gerber_TopSilkscreenLayer.GTO', 4: 'Gerber_BottomSilkscreenLayer.GBO',
          5: 'Gerber_TopSolderMaskLayer.GTS', 6: 'Gerber_BottomSolderMaskLayer.GBS', 11: 'Gerber_BoardOutlineLayer.GKO'}
EXT = ('.gtl', '.gbl', '.gto', '.gbo', '.gts', '.gbs', '.gko')

SNAPSHOT_JS = """const info=await eda.dmt_SelectControl.getCurrentDocumentInfo();
if(!info||info.documentType!==3)throw Error('the active tab is not a PCB document - open / activate the PCB tab and retry');
const pi=await eda.dmt_Project.getCurrentProjectInfo();
const tree=[pi.uuid,(pi.data||[]).map(b=>[b.name,b.pcb?.uuid||null,b.pcb?.name||null])];
const pcbs=(await eda.dmt_Pcb.getAllPcbsInfo()).map(x=>[x.uuid,x.name,x.parentBoardName]);
const bb=async id=>{try{return await eda.pcb_Primitive.getPrimitivesBBox([id])}catch(e){return null}};
const images=[];for(const x of await eda.pcb_PrimitiveImage.getAll()){const id=x.getState_PrimitiveId();images.push({id,layer:x.getState_Layer(),mirror:x.getState_HorizonMirror(),rot:x.getState_Rotation(),bb:await bb(id)})}
const lines=[];for(const x of await eda.pcb_PrimitivePolyline.getAll()){const id=x.getState_PrimitiveId();lines.push({id,layer:x.getState_Layer(),src:x.getState_Polygon().getSource(),bb:await bb(id)})}
const fills=[];for(const x of await eda.pcb_PrimitiveFill.getAll()){const id=x.getState_PrimitiveId();fills.push({id,layer:x.getState_Layer(),src:x.getState_ComplexPolygon().getSource(),bb:await bb(id)})}
const others={};for(const n of ['Pad','Via','Line','Arc','Component','Pour','Region','String','Dimension','Object','Attribute']){try{const c=eda['pcb_Primitive'+n];if(c)others[n]=(await c.getAll()).length}catch(e){others[n]='?'}}
let rule=null;try{rule=await eda.pcb_Drc.getCurrentRuleConfigurationName()}catch(e){}
return {version:eda.sys_Environment.getEditorCurrentVersion(),online:await eda.sys_Environment.isOnlineMode(),doc:info,
 projectName:pi.friendlyName||pi.name,tree,pcbs,images,lines,fills,others,rule};"""

GERBER_JS = """const info=await eda.dmt_SelectControl.getCurrentDocumentInfo();if(info?.uuid!==__CLI__.args.pcb)throw Error('wrong active document');
const layers=__CLI__.args.layers.map(l=>({layerId:l,isMirror:false}));
const f=await eda.pcb_ManufactureData.getGerberFile('chk',false,'mm',{integerNumber:4,decimalNumber:6},{metallicDrillingInformation:false,nonMetallicDrillingInformation:false,drillTable:false,flyingProbeTestingFile:false},layers);
if(!f)throw Error('no gerber');
const b64=await new Promise(r=>{const fr=new FileReader();fr.onload=()=>r(String(fr.result).split(',')[1]||'');fr.readAsDataURL(f)});
return {size:f.size,b64};"""

DECODE_JS = """const decode=async(a)=>{const b64=globalThis.__artpcb?.['L'+a.k];check(b64,'no staged data for layer '+a.k);
 const input=Uint8Array.from(atob(b64),c=>c.charCodeAt(0));const ds=new DecompressionStream('deflate');const w=ds.writable.getWriter();const r=ds.readable.getReader();
 const done=(async()=>{const ch=[];let n=0;for(;;){const q=await r.read();if(q.done)break;ch.push(q.value);n+=q.value.length}const raw=new Uint8Array(n);let o=0;for(const q of ch){raw.set(q,o);o+=q.length}return raw})();
 await w.write(input);await w.close();const v=new Int32Array((await done).buffer);let off=0;
 const rings=a.counts.map(n=>{const rr=new Array(n+1);let x=0,y=0,o=0;for(let j=0;j<n;j+=2){x+=v[off+j];y+=v[off+j+1];rr[o++]=x/100;rr[o++]=y/100;if(j===0)rr[o++]='L'}off+=n;return rr});
 check(off===v.length,'decode length '+a.k);const shape=eda.pcb_MathPolygon.createComplexPolygon(rings);check(shape,'shape '+a.k);return shape};
"""


# ------------------------------------------------------------------ snapshot
def export_gerber(E, layers, outdir):
    """export the given layers one by one (a combined export can exceed the 8 MiB result limit)."""
    outdir.mkdir(parents=True, exist_ok=True)
    got = []
    for lay in layers:
        o = E.invoke(GERBER_JS, dict(layers=[lay], pcb=E.pcb), timeout=600)
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(o['b64'])))
        for n in z.namelist():
            if n.lower().endswith(EXT):
                (outdir / Path(n).name).write_bytes(z.read(n)); got.append(Path(n).name)
    return got


def snapshot(job, E):
    """read the live board (read-only) -> state/board.json + state/outline.gko, and fill in eda.project / eda.pcb."""
    cur = E.invoke("return (await eda.dmt_SelectControl.getCurrentDocumentInfo())||null;")
    if not cur or cur.get('documentType') != 3:      # e.g. the 2D / 3D preview tab "2d-<pcb>@<project>" is in front
        m = re.match(r'^(?:2d|3d)-(.+@.+)$', (cur or {}).get('tabId') or '')
        if m:
            E.tab = m.group(1)
        elif not (E.pcb and E.project):
            raise SystemExit('the active editor tab is not a PCB - ask the user to click the PCB tab, then retry')
    else:
        E.tab = cur['tabId']
    with E.pcb_tab():
        st = E.invoke(SNAPSHOT_JS)
        E.project, E.pcb = st['doc']['parentProjectUuid'], st['doc']['uuid']
        E.tab = f'{E.pcb}@{E.project}'
        return _snapshot(job, E, st)


def _snapshot(job, E, st):
    job.save(eda=dict(project=E.project, pcb=E.pcb, projectName=st['projectName']))
    st['taken'] = time.strftime('%Y-%m-%d %H:%M:%S')
    job.p('state', 'board.json').write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding='utf8')
    tmp = job.p('state', 'gko')
    export_gerber(E, [OUTLINE_LAYER], tmp)
    g = tmp / GERBER[OUTLINE_LAYER]
    if not g.exists():
        raise SystemExit('the editor exported no board outline - does the PCB have an outline on the board outline layer?')
    job.p('state', 'outline.gko').write_bytes(g.read_bytes())
    # cross-check: the outline primitive read through the API must lie on the exported outline (same frame)
    board, cuts = outline_polys(job.p('state', 'outline.gko'))
    edge = sh.union_all([board.exterior] + [c.exterior for c in cuts])
    worst = 0.0
    for l in st['lines']:
        s = l['src']
        if l['layer'] == OUTLINE_LAYER and s and isinstance(s[0], (int, float)):
            worst = max(worst, edge.distance(sh.Point(s[0] * MIL, -s[1] * MIL)))
    if worst > 0.01:
        raise SystemExit(f'outline from the API and from Gerber disagree by {worst:.3f} mm - do not continue, inspect state/')
    return st


# ------------------------------------------------------------------ install
def plan(k, g_top):
    """top-view mm (y down) -> EDA mil (y up), local to the bbox top-left.
    Encoding: 0.01 mil integers, per ring first point absolute then deltas, int32 LE, zlib, base64."""
    g = sh.orient_polygons(T(g_top, [1 / MIL, 0, 0, -1 / MIL, 0, 0]))
    x0, y0, x1, y1 = g.bounds
    counts, pts = [], []
    for poly in sh.get_parts(g):
        if poly.geom_type != 'Polygon':
            continue
        for ring in (poly.exterior, *poly.interiors):
            q = np.rint((np.asarray(ring.coords[:-1]) - [x0, y1]) * 100).astype(np.int64)
            pts.append(np.vstack([q[:1], np.diff(q, axis=0)]).astype('<i4').ravel())
            counts.append(2 * len(q))
    raw = np.concatenate(pts).astype('<i4').tobytes()
    return dict(k=k, pos=[x0, y1, x1 - x0, y1 - y0], counts=counts, data=base64.b64encode(zlib.compress(raw, 9)).decode())


def layer_geoms(job, B, tag=None):
    """layer id -> artwork in editor top view."""
    return {lay: B.to_top(side, sh.from_wkb(job.layer(side, key, tag).read_bytes())) for lay, (side, key) in ART_LAYERS.items()}


def _precheck_js(E, B):
    st = B.state
    old = sorted(i['id'] for i in st['images'] if i['layer'] in ART_LAYERS)
    outline = json.dumps([[l['id'], l['layer'], l['src']] for l in st['lines']], separators=(',', ':'))
    fills = json.dumps([[f['id'], f['layer'], f['src']] for f in st['fills']], separators=(',', ':'))
    js = E.guard_js(st) + f"""const OLD={json.dumps(old)},OUTLINE={outline},FILLS={fills};
const artNow=async()=>(await images.getAll()).filter(x=>x.getState_Layer()>=1&&x.getState_Layer()<=6);
const pre=async()=>{{check(JSON.stringify((await artNow()).map(x=>x.getState_PrimitiveId()).sort())===JSON.stringify(OLD),'image primitives changed since the snapshot - take a new snapshot');
 check(await outlineNow()===JSON.stringify(OUTLINE),'outline primitives differ from the snapshot');check(await fillsNow()===JSON.stringify(FILLS),'fill primitives differ from the snapshot')}};
""" + DECODE_JS
    return js, old


def backup_images(job, E, B, name):
    """save the full polygon source of every current artwork image (the way back if the result is not wanted)."""
    js, old = _precheck_js(E, B)
    if not old:
        return None
    E.invoke(js + """await pre();globalThis.__artpcb=globalThis.__artpcb||{};
globalThis.__artpcb.bk=JSON.stringify((await artNow()).map(x=>({id:x.getState_PrimitiveId(),layer:x.getState_Layer(),x:x.getState_X(),y:x.getState_Y(),w:x.getState_Width(),h:x.getState_Height(),mirror:x.getState_HorizonMirror(),rot:x.getState_Rotation(),poly:x.getState_ComplexPolygon()})));return globalThis.__artpcb.bk.length;""")
    f = job.p('state', name)
    f.write_text(E.fetch('bk'), encoding='utf8')
    return f


def install(job, E, B, apply=False, tag=None):
    """dry run: pre-checks, backup, decode every layer inside the editor - changes nothing.
    apply: one command group - delete the old artwork images, create six new ones, verify, commit, save."""
    tag = tag or job.tag
    plans = [plan(k, g) for k, g in sorted(layer_geoms(job, B, tag).items())]
    for p in plans:
        print('layer', p['k'], 'rings', len(p['counts']), 'b64 KB', round(len(p['data']) / 1024, 1), 'pos(mil)', [round(v, 3) for v in p['pos']], flush=True)
    js, old = _precheck_js(E, B)
    meta = lambda p: json.dumps({k: p[k] for k in ('k', 'pos', 'counts')}, separators=(',', ':'))
    bk = backup_images(job, E, B, f'backup-images-before-{tag}.json')
    print('backup of current images:', bk, flush=True)
    if not apply:
        for p in plans:
            E.stage(f"L{p['k']}", p['data'])
            r = E.invoke(js + f"await pre();const a={meta(p)};const t0=Date.now();const s=await decode(a);delete globalThis.__artpcb['L'+a.k];return {{k:a.k,ok:!!s,ms:Date.now()-t0}};")
            print('decode ok', r, flush=True)
        print('DRY RUN OK: nothing changed on the board', flush=True)
        return None
    gid = E.invoke(js + f"""await pre();const {{groupId}}=await d.beginCommandGroup({json.dumps('Art PCB artwork ' + tag)});check(groupId,'command group');
if(OLD.length){{check(await images.delete(OLD),'delete old images');check((await artNow()).length===0,'old images remain')}}return groupId;""")
    print('command group', gid, flush=True)
    try:
        for p in plans:
            E.stage(f"L{p['k']}", p['data'])
            r = E.invoke(E.guard_js(B.state) + DECODE_JS + f"""const a={meta(p)};const s=await decode(a);const [x,y,w,h]=a.pos;
const o=await images.create(x,y,s,a.k,w,h,0,a.k%2===0,false);check(o,'create layer '+a.k);delete globalThis.__artpcb['L'+a.k];return {{k:a.k,id:o.getState_PrimitiveId()}};""")
            print('created', r, flush=True)
        m = json.dumps([dict(k=p['k'], pos=p['pos']) for p in plans])
        res = E.invoke(js + f"""const gid={json.dumps(gid)},plans={m};const now=await artNow();check(now.length===6,'image count '+now.length);
const out=[];for(const a of plans){{const o=now.find(v=>v.getState_Layer()===a.k);check(o,'missing layer '+a.k);
 check(o.getState_HorizonMirror()===(a.k%2===0)&&o.getState_Rotation()===0,'orientation '+a.k);
 const bb=await eda.pcb_Primitive.getPrimitivesBBox([o.getState_PrimitiveId()]);const [x,y,w,h]=a.pos;
 const err=Math.max(Math.abs(bb.minX-x),Math.abs(bb.maxY-y),Math.abs(bb.maxX-x-w),Math.abs(bb.minY-(y-h)));check(err<0.05,'placement '+a.k+' '+err);
 out.push({{layer:a.k,id:o.getState_PrimitiveId(),mirror:o.getState_HorizonMirror(),bbox:bb,err}})}}
check(await outlineNow()===JSON.stringify(OUTLINE),'outline altered');check(await fillsNow()===JSON.stringify(FILLS),'fills altered');
check(await d.commitCommandGroup(gid),'commit');const saved=await d.save();check(saved,'save');
return {{saved,images:out,outlines:(await poly.getAll()).length,fills:(await fill.getAll()).length}};""")
    except Exception as e:
        print('FAILED, rolling back:', str(e)[:1500], flush=True)
        try:
            print('rollback', E.invoke(f"return await eda.pcb_Document.rollbackCommandGroup({json.dumps(gid)});"), flush=True)
        except Exception as e2:
            print('ROLLBACK FAILED - tell the user to press undo in the editor and not to save:', str(e2)[:1500], flush=True)
        raise
    res.update(tag=tag, installed=time.strftime('%Y-%m-%d %H:%M:%S'))
    job.p('state', 'install-result.json').write_text(json.dumps(res, indent=1), encoding='utf8')
    return res


# ------------------------------------------------------------------ verification
def gerber_geom(path):
    """filled regions (G36/G37) of a Gerber layer as shapely, top-view mm; even-odd inside one region."""
    polys, reg, cur = [], None, None

    def close():
        nonlocal cur
        if reg is not None and cur and len(cur) > 2:
            reg.append(np.array(cur))
        cur = None
    for line in open(path, encoding='utf8', errors='ignore'):
        line = line.strip()
        if line.startswith('G36'):
            reg, cur = [], None
        elif line.startswith('G37'):
            close()
            q = None
            for c in reg or []:
                p = sh.Polygon(c).buffer(0)
                q = p if q is None else q.symmetric_difference(p)
            if q is not None and not q.is_empty:
                polys.append(q)
            reg = None
        elif reg is not None:
            m = re.match(r'G01X(-?\d+)Y(-?\d+)D0([12])', line)
            if m:
                x, y = int(m[1]) / 1e6, -int(m[2]) / 1e6
                if m[3] == '2':
                    close(); cur = [(x, y)]
                elif cur is not None:
                    cur.append((x, y))
    return sh.union_all(polys) if polys else sh.Polygon()


def verify(job, E, B, tag=None, export=True):
    """export the six artwork layers + outline from the live board and compare them with the local artwork,
    geometry against geometry (a coarse raster comparison under-reports fine artwork and looks like a failure)."""
    tag = tag or job.tag
    D = job.p('gerber')
    if export:
        for f in D.glob('Gerber_*'):
            f.unlink()
        print('exported', export_gerber(E, [1, 2, 3, 4, 5, 6, OUTLINE_LAYER], D), flush=True)
    want = layer_geoms(job, B, tag)
    top = lambda g: T(g, [1, 0, 0, 1, B.X0, B.Y0])
    board_top, cut_top = top(B.board_F), top(B.cut_F)
    rep = {}
    for lay, (side, key) in ART_LAYERS.items():
        gg, loc = gerber_geom(D / GERBER[lay]), want[lay].buffer(0)
        for p in B.protected:                        # protected fills are exported on their layer too: not artwork
            if p['layer'] == lay:
                gg = gg.difference(top(p['geom_F']).buffer(0.05))
        d = gg.symmetric_difference(loc)
        mirrored = T(loc, [-1, 0, 0, 1, 2 * B.X0 + B.W, 0])
        keep = top(B.keep_F[side])
        e = dict(match=round(1 - d.area / max(gg.union(loc).area, 1e-9), 5),
                 match_if_mirrored=round(1 - gg.symmetric_difference(mirrored).area / max(gg.union(mirrored).area, 1e-9), 5),
                 deviations_thicker_than_0p02mm=len([q for q in sh.get_parts(d.buffer(-0.01)) if not q.is_empty]),
                 to_outline_mm=rules._dist(gg, board_top.exterior), to_cutout_mm=rules._dist(gg, cut_top), to_keepout_mm=rules._dist(gg, keep))
        rep[lay] = e
        print(lay, side, key, e, flush=True)
    b2, c2 = outline_polys(D / GERBER[OUTLINE_LAYER])
    same = b2.equals(board_top) and sh.union_all(c2).equals(cut_top) if c2 else b2.equals(board_top) and cut_top.is_empty
    out = dict(tag=tag, layers=rep, outline_identical_to_snapshot=bool(same),
               ok=bool(same and all(v['match'] > 0.999 and v['match'] > v['match_if_mirrored'] for v in rep.values())))
    job.p('out').mkdir(exist_ok=True)
    job.p('out', f'gerber-verify-{tag}.json').write_text(json.dumps(out, indent=1), encoding='utf8')
    return out


# ------------------------------------------------------------------ DRC and export
def drc(job, E, tag=None):
    """ask the editor for a DRC verdict.  On 4.1.128 the API gives no usable verdict for image-only boards
    (check() -> undefined, checkDetailed() -> state 'failed' with zero violations): report it as INCONCLUSIVE
    and ask the user to run Design > Check DRC in the editor.  Never report this as a pass."""
    r = E.invoke("""let a,r,err={};try{a=await eda.pcb_Drc.check(true,false,true)}catch(e){err.check=String(e).slice(0,300)}
try{r=await eda.pcb_Drc.checkDetailed({includeGroups:true})}catch(e){err.detailed=String(e).slice(0,300)}
let rule=null;try{rule=await eda.pcb_Drc.getCurrentRuleConfigurationName()}catch(e){}
return {check:a===undefined?'undefined':a,detailed:r?{...r,violations:(r.violations||[]).slice(0,50),nViol:(r.violations||[]).length}:null,err,rule};""", timeout=900)
    d = r.get('detailed') or {}
    n = d.get('nViol', 0)
    if r['check'] is True or d.get('state') in ('passed', 'pass', 'success'):
        r['verdict'] = 'passed'
    elif n:
        r['verdict'] = f'{n} violations'
    else:
        r['verdict'] = 'inconclusive'
    job.p('out', f'drc-result-{tag or job.tag}.json').write_text(json.dumps(r, indent=1, ensure_ascii=False), encoding='utf8')
    return r


def export_online(job, E, B):
    """document source (.epcb2) + project file (.epro2) of the live state, and proof that they hold the new images."""
    name = job.c['eda'].get('projectName') or B.state.get('projectName')
    r = E.invoke("""const info=await eda.dmt_SelectControl.getCurrentDocumentInfo();if(info?.uuid!==__CLI__.args.pcb)throw Error('wrong active document');
const b64=async f=>await new Promise(r=>{const fr=new FileReader();fr.onload=()=>r(String(fr.result).split(',')[1]||'');fr.readAsDataURL(f)});
const src=await eda.sys_FileManager.getDocumentSource();let f=null,perr=null;
try{f=await eda.sys_FileManager.getProjectFile(__CLI__.args.name,undefined,'epro2')}catch(e){perr=String(e)}
globalThis.__artpcb=globalThis.__artpcb||{};globalThis.__artpcb.src=src;globalThis.__artpcb.proj=f?await b64(f):'';
return {srcLen:src.length,name:f?.name||null,size:f?.size||0,perr};""", dict(pcb=E.pcb, name=name), timeout=900)
    O = job.p('out', 'online'); O.mkdir(parents=True, exist_ok=True)
    src = E.fetch('src')
    (O / 'PCB.epcb2').write_text(src, encoding='utf8', newline='')
    proj = E.fetch('proj')
    res = dict(epcb2=str(O / 'PCB.epcb2'), epro2=None, project_error=r.get('perr'))
    text = src
    if proj:
        pf = O / (r['name'] or 'project.epro2')
        pf.write_bytes(base64.b64decode(proj)); res['epro2'] = str(pf)
        try:
            z = zipfile.ZipFile(pf)
            text = '\n'.join(z.read(n).decode('utf8', 'ignore') for n in z.namelist() if n.lower().endswith(('.epru', '.epcb', '.epcb2', '.json')))
        except zipfile.BadZipFile:
            pass
    inst = job.p('state', 'install-result.json')
    if inst.exists():
        new = [i['id'] for i in json.loads(inst.read_text())['images']]
        old = [i['id'] for i in B.state['images'] if i['layer'] in ART_LAYERS]
        res['new_image_ids_present'] = all(i in text for i in new)
        res['previous_image_ids_present'] = any(i in text for i in old if i not in new)
    res['protected_ids_present'] = all(x['id'] in text for x in B.state['lines'] + B.state['fills'])
    return res
