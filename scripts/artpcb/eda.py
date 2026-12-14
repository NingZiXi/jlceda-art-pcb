"""Talk to the running JLCEDA / EasyEDA Pro editor through its CLI (`lceda-pro invoke`).

Facts this module encodes (verified on editor 4.1.128, re-check on other versions):
  * invoke source is limited to about 1 MiB and one result to about 8 MiB -> big payloads are staged in
    globalThis in chunks and read back in slices;
  * ok:true only means the code ran, so every snippet throws when a check fails;
  * PCB APIs need the PCB tab to be the active document.  The 2D/3D preview is a different tab
    ("2d-<pcb>@<project>"); pcb_tab() activates the PCB tab and puts the user's tab back afterwards.
"""
import json, subprocess

CHUNK = 900_000
SLICE = 3_000_000


class Eda:
    def __init__(self, job):
        e = job.c['eda']
        if not e.get('cli') or not e.get('session'):
            raise SystemExit('artpcb.json: eda.cli / eda.session missing - run `artpcb.py snapshot --cli <exe> --session <id>` first')
        self.cli, self.session, self.project, self.pcb = e['cli'], str(e['session']), e.get('project', ''), e.get('pcb', '')
        self.tab = f'{self.pcb}@{self.project}'

    def invoke(self, code, args=None, timeout=600):
        cmd = [self.cli, 'invoke', '--session', self.session, '--code-file', '-', '--timeout', str(timeout * 1000)]
        if args is not None:
            cmd += ['--args', json.dumps(args)]
        r = subprocess.run(cmd, input=code, encoding='utf8', capture_output=True, timeout=timeout + 60)
        try:
            o = json.loads(r.stdout[r.stdout.index('{'):])
        except ValueError:
            raise RuntimeError((r.stderr + r.stdout)[:2000])
        if not o.get('ok'):
            raise RuntimeError(json.dumps(o, ensure_ascii=False)[:2000])
        return o['value']

    # --- large data
    def stage(self, name, text):
        """put a long string into globalThis.__artpcb[name]."""
        n = 0
        for i in range(0, max(len(text), 1), CHUNK):
            part = json.dumps(text[i:i + CHUNK])
            n = self.invoke("globalThis.__artpcb=globalThis.__artpcb||{};" +
                            (f"globalThis.__artpcb[{json.dumps(name)}]={part};" if i == 0 else f"globalThis.__artpcb[{json.dumps(name)}]+={part};") +
                            f"return globalThis.__artpcb[{json.dumps(name)}].length;")
        assert n == len(text), (n, len(text))

    def fetch(self, name):
        """read a long string back from globalThis.__artpcb[name] and delete it there."""
        key = json.dumps(name)
        n = self.invoke(f"return globalThis.__artpcb[{key}].length;")
        s = ''.join(self.invoke(f"return globalThis.__artpcb[{key}].slice({i},{i + SLICE});") for i in range(0, n, SLICE))
        assert len(s) == n
        self.invoke(f"delete globalThis.__artpcb[{key}];return true;")
        return s

    def clear(self):
        self.invoke("delete globalThis.__artpcb;return true;")

    # --- active tab
    def pcb_tab(self):
        return _PcbTab(self)

    def guard_js(self, state):
        """JS prelude: refuse to run unless the editor still shows the same project tree and PCB as the snapshot."""
        return GUARD.replace('__PROJECT__', json.dumps(self.project)).replace('__PCB__', json.dumps(self.pcb)) \
            .replace('__TREE__', json.dumps(state['tree'])).replace('__PCBS__', json.dumps(state['pcbs']))


class _PcbTab:
    """activate the PCB tab, wait until the PCB API really answers for it, and put the user's tab back afterwards.
    Right after a tab switch the PCB classes still throw or return nothing for a moment, so "tab id matches" is
    not enough: the primitive counts must be readable and stable."""

    def __init__(self, eda):
        self.eda = eda

    def __enter__(self):
        e = self.eda
        r = e.invoke("""const TAB=__CLI__.args.tab;const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const prev=await eda.dmt_SelectControl.getCurrentDocumentInfo();let now=prev;
for(let t=0;t<3&&now?.tabId!==TAB;t++){try{await eda.dmt_EditorControl.activateDocument(TAB)}catch(e){}
 for(let i=0;i<16&&now?.tabId!==TAB;i++){await sleep(500);now=await eda.dmt_SelectControl.getCurrentDocumentInfo()}}
if(now?.tabId!==TAB)throw Error('cannot activate the PCB tab '+TAB+' (is the PCB open in the editor?)');
const count=async()=>{try{return [(await eda.pcb_PrimitiveImage.getAll()).length,(await eda.pcb_PrimitivePolyline.getAll()).length,(await eda.pcb_PrimitiveFill.getAll()).length].join()}catch(e){return null}};
let last=null,ok=0;for(let i=0;i<40&&ok<2;i++){const c=await count();ok=(c!==null&&c===last)?ok+1:0;last=c;await sleep(prev?.tabId===TAB?50:700)}
if(ok<2)throw Error('the PCB tab is active but its data did not become readable');
return {prev:prev?.tabId||null};""", dict(tab=e.tab), timeout=120)
        self.prev = r['prev']
        return e

    def __exit__(self, *a):
        if self.prev and self.prev != self.eda.tab:
            try:
                self.eda.invoke("""const TAB=__CLI__.args.tab;try{await eda.dmt_EditorControl.activateDocument(TAB)}catch(e){}
for(let i=0;i<20;i++){if((await eda.dmt_SelectControl.getCurrentDocumentInfo())?.tabId===TAB)break;await new Promise(r=>setTimeout(r,500))}return true;""", dict(tab=self.prev), timeout=60)
            except Exception:
                pass
        return False


# shared helpers for every snippet that touches the board
GUARD = """const projectId=__PROJECT__,docId=__PCB__;
const check=(x,m)=>{if(!x)throw Error(m)};
const d=eda.pcb_Document,images=eda.pcb_PrimitiveImage,poly=eda.pcb_PrimitivePolyline,fill=eda.pcb_PrimitiveFill;
const info=await eda.dmt_SelectControl.getCurrentDocumentInfo();
check(info?.uuid===docId&&info.parentProjectUuid===projectId,'wrong active document: the PCB tab of the snapshot must be active');
const treeNow=async()=>{const pi=await eda.dmt_Project.getCurrentProjectInfo();return JSON.stringify([pi.uuid,(pi.data||[]).map(b=>[b.name,b.pcb?.uuid||null,b.pcb?.name||null])])};
const pcbsNow=async()=>JSON.stringify((await eda.dmt_Pcb.getAllPcbsInfo()).map(x=>[x.uuid,x.name,x.parentBoardName]));
check(await treeNow()===JSON.stringify(__TREE__),'project tree changed since the snapshot (boards / PCBs differ)');
check(await pcbsNow()===JSON.stringify(__PCBS__),'PCB list changed since the snapshot');
const outlineNow=async()=>JSON.stringify((await poly.getAll()).map(x=>[x.getState_PrimitiveId(),x.getState_Layer(),x.getState_Polygon().getSource()]));
const fillsNow=async()=>JSON.stringify((await fill.getAll()).map(x=>[x.getState_PrimitiveId(),x.getState_Layer(),x.getState_ComplexPolygon().getSource()]));
"""
