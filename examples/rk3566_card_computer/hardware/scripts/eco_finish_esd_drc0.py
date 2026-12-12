#!/usr/bin/env python3
"""Delete the 3 old L1 tracks under newly lowered U_ESD1/2 + 2 floating PMIC_PWRON orphans,
re-stitch HDMI_TX_D0N & HDMI_TX_D1P cleanly with A*, rebuild pours, verify literal DRC = 0!"""
import heapq, json, math, sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import pcb_router
import route_rk3566_6l as r6

SESSION = r6.SESSION
BOARD_W = r6.BOARD_W
BOARD_H = r6.BOARD_H
L17_ZONES = r6.L17_ZONES
VIA_DRILL, VIA_OD, VIA_R, W_HWY, MIN_CLR, MIN_VV_C2C = 5.9, 10.0, 5.0, 3.62, 3.62, 14.2
ALL_LAYERS = (1, 16, 17, 2)


def l17_seg_allowed(net, x1, y1, x2, y2, margin=20.0):
    for zn, zx0, zy0, zx1, zy1 in L17_ZONES:
        if zn == net: continue
        if pcb_router.seg_dist_to_rect(x1, y1, x2, y2, (zx0+zx1)*0.5, (zy0+zy1)*0.5, (zx1-zx0)*0.5, (zy1-zy0)*0.5) < margin:
            return False
    return True


def l17_pt_allowed(net, x, y, margin=20.0):
    for zn, zx0, zy0, zx1, zy1 in L17_ZONES:
        if zn == net: continue
        if (zx0 - margin <= x <= zx1 + margin) and (zy0 - margin <= y <= zy1 + margin):
            return False
    return True


js_clean = r"""
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const delT = new Set();
const delV = new Set();
for (const g of (drcRaw || [])) {
  for (const s of (g.list || [])) {
    for (const o of (s.list || [])) {
      const ids = Array.isArray(o.objs) ? o.objs : [];
      if (g.name === 'Connection Error') {
        if (o.errorObjType === 'Track') ids.forEach(id => delT.add(String(id)));
        if (o.errorObjType === 'Via') ids.forEach(id => delV.add(String(id)));
      } else if (g.name === 'Clearance Error') {
        // Delete ONLY the old HDMI_TX_D0N / HDMI_TX_D1P / GND L1 tracks that clashed under U_ESD1/2
        const s1 = o.obj1 && o.obj1.suffix ? String(o.obj1.suffix) : '';
        const s2 = o.obj2 && o.obj2.suffix ? String(o.obj2.suffix) : '';
        if ((s1.includes('HDMI_TX_D0N') || s1.includes('HDMI_TX_D1P')) && o.obj1.typeName === 'Track' && ids[0]) delT.add(String(ids[0]));
        if ((s2.includes('HDMI_TX_D0N') || s2.includes('HDMI_TX_D1P')) && o.obj2.typeName === 'Track' && ids[1]) delT.add(String(ids[1]));
      }
    }
  }
}
if (delT.size) await eda.pcb_PrimitiveLine.delete([...delT]);
if (delV.size) await eda.pcb_PrimitiveVia.delete([...delV]);

// Dump state
const allLines = await eda.pcb_PrimitiveLine.getAll();
const allVias = await eda.pcb_PrimitiveVia.getAll();
const allPads = await eda.pcb_PrimitivePad.getAll();
return {
  delT: delT.size, delV: delV.size,
  tracks: allLines.filter(l => [1,2,15,16,17,18].includes(l.getState_Layer())).map(l => ({
    id: l.getState_PrimitiveId(), net: String(l.getState_Net() || ''), layer: l.getState_Layer(),
    x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(),
    width: l.getState_LineWidth() || 3.8,
  })),
  vias: allVias.map(v => ({
    id: v.getState_PrimitiveId(), net: String(v.getState_Net() || ''),
    x: v.getState_X(), y: v.getState_Y(), hole: v.getState_HoleDiameter() || 5.9, diameter: v.getState_Diameter() || 10.0,
  })),
  pads: allPads.map(p => ({
    net: String(p.getState_Net() || ''), x: p.getState_X(), y: p.getState_Y(),
    layer: p.getState_Layer(), size: p.getState_Pad(),
    rot: Math.round((p.getState_Rotation ? p.getState_Rotation() : 0) || 0),
  })),
};
"""
live = invoke_js_body(SESSION, js_clean, timeout_ms=90000)["parsed"]["value"]
print(f"Cleaned {live['delT']} tracks & {live['delV']} vias", flush=True)
tracks = live["tracks"]; vias = live["vias"]
pads = []
for idx, p in enumerate(live["pads"]):
    hw, hh = pcb_router.pad_half_extents(p.get("size"), p.get("rot", 0.0))
    lay = int(p.get("layer", 1))
    is_tht = (lay == 12)
    lays = {1, 16, 17, 2} if is_tht else ({2} if lay == 2 else {1})
    pads.append({"idx": idx, "net": p["net"], "x": float(p["x"]), "y": float(p["y"]), "hw": hw, "hh": hh, "is_tht": is_tht, "layers": lays})

pad_buckets = defaultdict(list)
for p in pads:
    for bx in range(int((p["x"] - p["hw"] - 25) // 50), int((p["x"] + p["hw"] + 25) // 50) + 1):
        for by in range(int((p["y"] - p["hh"] - 25) // 50), int((p["y"] + p["hh"] + 25) // 50) + 1):
            pad_buckets[(bx, by)].append(p)
track_buckets = defaultdict(list)
for t in tracks:
    for bx in range(int(min(t["x1"], t["x2"]) // 50), int(max(t["x1"], t["x2"]) // 50) + 1):
        for by in range(int(min(t["y1"], t["y2"]) // 50), int(max(t["y1"], t["y2"]) // 50) + 1):
            track_buckets[(t["layer"], bx, by)].append(t)
via_buckets = defaultdict(list)
for v in vias:
    via_buckets[(int(v["x"] // 50), int(v["y"] // 50))].append(v)

new_tracks = []; new_vias = []
def add_track(net, lay, x1, y1, x2, y2, w=W_HWY):
    if math.hypot(x2-x1, y2-y1) < 0.05: return
    t = {"id": "", "net": net, "layer": lay, "x1": round(x1,2), "y1": round(y1,2), "x2": round(x2,2), "y2": round(y2,2), "width": w}
    tracks.append(t); new_tracks.append(t)
    for bx in range(int(min(t["x1"], t["x2"]) // 50), int(max(t["x1"], t["x2"]) // 50) + 1):
        for by in range(int(min(t["y1"], t["y2"]) // 50), int(max(t["y1"], t["y2"]) // 50) + 1):
            track_buckets[(lay, bx, by)].append(t)

def add_via(net, vx, vy):
    v = {"id": "", "net": net, "x": round(vx,2), "y": round(vy,2), "hole": VIA_DRILL, "diameter": VIA_OD}
    vias.append(v); new_vias.append(v)
    via_buckets[(int(v["x"] // 50), int(v["y"] // 50))].append(v)

def seg_clear(lay, x1, y1, x2, y2, net, w=W_HWY):
    if min(x1,x2)<38 or max(x1,x2)>BOARD_W-38 or min(y1,y2)<38 or max(y1,y2)>BOARD_H-38: return False
    if lay == 17 and not l17_seg_allowed(net, x1, y1, x2, y2, margin=20.0): return False
    req_p = w*0.5 + MIN_CLR
    for bx in range(int((min(x1,x2)-25)//50), int((max(x1,x2)+25)//50)+1):
        for by in range(int((min(y1,y2)-25)//50), int((max(y1,y2)+25)//50)+1):
            for fp in pad_buckets.get((bx,by), ()):
                if lay not in fp["layers"] or fp["net"] == net: continue
                if pcb_router.seg_dist_to_rect(x1,y1,x2,y2, fp["x"],fp["y"],fp["hw"],fp["hh"]) < (req_p if not fp["is_tht"] else w*0.5+12.0): return False
            for v in via_buckets.get((bx,by), ()):
                if v["net"] == net: continue
                if pcb_router._point_to_seg_dist(v["x"],v["y"], x1,y1,x2,y2) < v.get("diameter",VIA_OD)*0.5+w*0.5+MIN_CLR: return False
            for t in track_buckets.get((lay,bx,by), ()):
                if t["net"] == net: continue
                if pcb_router._seg_to_seg_dist(x1,y1,x2,y2, t["x1"],t["y1"],t["x2"],t["y2"]) < (w+t["width"])*0.5+MIN_CLR: return False
    return True

def via_clear(vx, vy, net):
    if vx<40 or vx>BOARD_W-40 or vy<40 or vy>BOARD_H-40: return False
    bx, by = int(vx//50), int(vy//50)
    for dbx in (-1,0,1):
        for dby in (-1,0,1):
            for v in via_buckets.get((bx+dbx, by+dby), ()):
                if math.hypot(vx-v["x"], vy-v["y"]) < max(MIN_VV_C2C, v.get("diameter",VIA_OD)*0.5+VIA_R+MIN_CLR+0.5): return False
            for lay in ALL_LAYERS:
                for t in track_buckets.get((lay, bx+dbx, by+dby), ()):
                    if t["net"] == net: continue
                    if pcb_router._point_to_seg_dist(vx,vy, t["x1"],t["y1"],t["x2"],t["y2"]) < VIA_R+t["width"]*0.5+MIN_CLR: return False
            for fp in pad_buckets.get((bx+dbx, by+dby), ()):
                if fp["net"] == net and not fp["is_tht"]: continue
                if pcb_router.seg_dist_to_rect(vx,vy,vx,vy, fp["x"],fp["y"],fp["hw"],fp["hh"]) < VIA_R+(MIN_CLR+0.1 if not fp["is_tht"] else 14.0): return False
    return True

def get_strict_islands(net):
    n_pads = [p for p in pads if p["net"]==net]; n_tracks = [t for t in tracks if t["net"]==net]; n_vias = [v for v in vias if v["net"]==net]
    P, V, T = len(n_pads), len(n_vias), len(n_tracks); uf = list(range(P+V+T))
    def find(k):
        while uf[k]!=k: uf[k]=uf[uf[k]]; k=uf[k]
        return k
    def union(a, b):
        ra, rb = find(a), find(b)
        if ra!=rb: uf[rb]=ra
    for pi, p in enumerate(n_pads):
        for vi, v in enumerate(n_vias):
            if pcb_router.seg_dist_to_rect(v["x"],v["y"],v["x"],v["y"], p["x"],p["y"],p["hw"],p["hh"]) <= 2.5: union(pi, P+vi)
        for ti, t in enumerate(n_tracks):
            if t["layer"] in p["layers"] and pcb_router.seg_dist_to_rect(t["x1"],t["y1"],t["x2"],t["y2"], p["x"],p["y"],p["hw"],p["hh"]) <= 0.5: union(pi, P+V+ti)
    for vi, v in enumerate(n_vias):
        for ti, t in enumerate(n_tracks):
            if pcb_router._point_to_seg_dist(v["x"],v["y"], t["x1"],t["y1"],t["x2"],t["y2"]) <= 4.0: union(P+vi, P+V+ti)
    for i in range(T):
        for j in range(i+1, T):
            if n_tracks[i]["layer"]==n_tracks[j]["layer"] and pcb_router._seg_to_seg_dist(n_tracks[i]["x1"],n_tracks[i]["y1"],n_tracks[i]["x2"],n_tracks[i]["y2"], n_tracks[j]["x1"],n_tracks[j]["y1"],n_tracks[j]["x2"],n_tracks[j]["y2"]) <= 1.0: union(P+V+i, P+V+j)
    pad_roots = set(find(pi) for pi in range(P)); isl_nodes = defaultdict(list)
    for ti, t in enumerate(n_tracks):
        r = find(P+V+ti)
        if r in pad_roots: isl_nodes[r].append((t["layer"], t["x1"], t["y1"])); isl_nodes[r].append((t["layer"], t["x2"], t["y2"]))
    for pi, p in enumerate(n_pads):
        r = find(pi)
        for lay in (1,16,2) if p["is_tht"] else (list(p["layers"])[:1]): isl_nodes[r].append((lay, p["x"], p["y"]))
    for vi, v in enumerate(n_vias):
        r = find(P+vi)
        if r in pad_roots:
            for lay in ALL_LAYERS:
                if lay!=17 or l17_pt_allowed(net, v["x"], v["y"]): isl_nodes[r].append((lay, v["x"], v["y"]))
    return list(isl_nodes.values())

def route_between(net, isl_a, isl_b, step=4.0, w=W_HWY):
    def dedup(pts):
        seen=set(); out=[]
        for l,x,y in pts:
            k=(l,int(round(x*2)),int(round(y*2)))
            if k not in seen: seen.add(k); out.append((l,x,y))
        return out
    pts_a=dedup(isl_a); pts_b=dedup(isl_b)
    pts_a.sort(key=lambda a: min(math.hypot(a[1]-b[1], a[2]-b[2]) for b in pts_b))
    pts_b.sort(key=lambda b: min(math.hypot(b[1]-a[1], b[2]-a[2]) for a in pts_a))
    starts=[]
    for l,x,y in pts_a[:50]:
        gx,gy=int(round(x/step)),int(round(y/step))
        for dx in (-2,-1,0,1,2):
            for dy in (-2,-1,0,1,2):
                sx,sy=(gx+dx)*step,(gy+dy)*step
                if math.hypot(sx-x,sy-y)<=step*2.3 and seg_clear(l,x,y,sx,sy,net,w): starts.append((l,gx+dx,gy+dy,(l,x,y)))
    tmap={}
    for l,x,y in pts_b[:50]:
        gx,gy=int(round(x/step)),int(round(y/step))
        for dx in (-2,-1,0,1,2):
            for dy in (-2,-1,0,1,2):
                tx,ty=(gx+dx)*step,(gy+dy)*step
                if math.hypot(tx-x,ty-y)<=step*2.3 and seg_clear(l,x,y,tx,ty,net,w):
                    if (l,gx+dx,gy+dy) not in tmap: tmap[(l,gx+dx,gy+dy)]=(l,x,y)
    if not starts or not tmap: return False
    tsamp=list(tmap.keys())[:24]
    def h(l,gx,gy): return min(abs(gx-tx)+abs(gy-ty)+(2 if l!=tl else 0) for tl,tx,ty in tsamp)*step*1.12
    pq=[]; came={}; g_sc={}; origs={}
    for l,gx,gy,orig in starts:
        n=(l,gx,gy)
        if n not in g_sc: g_sc[n]=0.0; came[n]=None; origs[n]=orig; heapq.heappush(pq,(h(l,gx,gy),0.0,n))
    gxmin,gxmax=int(45/step),int((BOARD_W-45)/step); gymin,gymax=int(45/step),int((BOARD_H-45)/step)
    vc={}; exp=0
    while pq and exp<80000:
        _,g,cur=heapq.heappop(pq)
        if cur in tmap:
            path=[]; n=cur
            while n is not None: path.append(n); n=came[n]
            path.reverse()
            os=origs[path[0]]; add_track(net,os[0],os[1],os[2],path[0][1]*step,path[0][2]*step,w)
            ss=path[0]; prev=path[0]
            for k in range(1,len(path)):
                cn=path[k]
                if cn[0]!=prev[0]:
                    add_track(net,ss[0],ss[1]*step,ss[2]*step,prev[1]*step,prev[2]*step,w); add_via(net,prev[1]*step,prev[2]*step); ss=cn
                elif k>=2 and path[k-2][0]==prev[0] and (prev[1]-path[k-2][1],prev[2]-path[k-2][2])!=(cn[1]-prev[1],cn[2]-prev[2]):
                    add_track(net,ss[0],ss[1]*step,ss[2]*step,prev[1]*step,prev[2]*step,w); ss=prev
                prev=cn
            add_track(net,ss[0],ss[1]*step,ss[2]*step,prev[1]*step,prev[2]*step,w)
            ot=tmap[path[-1]]; add_track(net,ot[0],path[-1][1]*step,path[-1][2]*step,ot[1],ot[2],w)
            return True
        if g>g_sc.get(cur,1e18)+1e-4: continue
        exp+=1; l,gx,gy=cur; cx,cy=gx*step,gy*step
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1),(1,1),(1,-1),(-1,1),(-1,-1)):
            nx_,ny_=gx+dx,gy+dy
            if nx_<gxmin or nx_>gxmax or ny_<gymin or ny_>gymax: continue
            nxt=(l,nx_,ny_); ng=g+(step if (dx==0 or dy==0) else step*1.4142)
            if ng>=g_sc.get(nxt,1e18)-1e-4: continue
            if not seg_clear(l,cx,cy,nx_*step,ny_*step,net,w): continue
            g_sc[nxt]=ng; came[nxt]=cur; heapq.heappush(pq,(ng+h(l,nx_,ny_),ng,nxt))
        vk=(gx,gy); vok=vc.get(vk)
        if vok is None: vok=via_clear(cx,cy,net); vc[vk]=vok
        if vok:
            for ol in ALL_LAYERS:
                if ol==l or (ol==17 and not l17_pt_allowed(net,cx,cy,margin=20.0)): continue
                nv=(ol,gx,gy); ng=g+24.0
                if ng<g_sc.get(nv,1e18)-1e-4: g_sc[nv]=ng; came[nv]=cur; heapq.heappush(pq,(ng+h(ol,gx,gy),ng,nv))
    return False

for net in ("HDMI_TX_D0N", "HDMI_TX_D1P", "PMIC_PWRON"):
    islands = get_strict_islands(net)
    print(f"  [{net:14s}] islands={len(islands)}", end="", flush=True)
    while len(islands) > 1:
        islands.sort(key=len)
        a = islands[0]
        b = islands[min(range(1,len(islands)), key=lambda j: min(math.hypot(pa[1]-pb[1], pa[2]-pb[2]) for pa in a[:25] for pb in islands[j][:45]))]
        ok = route_between(net, a, b, step=4.0) or route_between(net, a, b, step=3.0, w=3.55) or route_between(net, a, b, step=8.0)
        if not ok: print(" -> FAILED", flush=True); sys.exit(1)
        islands = get_strict_islands(net)
    print(" -> CONNECTED!", flush=True)

js_t = f"const arr = {json.dumps(new_tracks)}; let ok = 0; for (const t of arr) {{ const r = await eda.pcb_PrimitiveLine.create(t.net, t.layer, t.x1, t.y1, t.x2, t.y2, t.width).catch(()=>null); if (r) ok++; }} return {{ ok }};"
invoke_js_body(SESSION, js_t, timeout_ms=90000)
js_v = f"const arr = {json.dumps(new_vias)}; let ok = 0; for (const v of arr) {{ const r = await eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, v.hole, v.diameter).catch(()=>null); if (r) {{ await eda.pcb_PrimitiveVia.modify(r.getState_PrimitiveId(), {{ viaType: 0 }}).catch(()=>{{}}); ok++; }} }} return {{ ok }};"
invoke_js_body(SESSION, js_v, timeout_ms=90000)

js_drc = r"""
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();
const drcPassed = await eda.pcb_Drc.check(true, false, false);
const drcRaw = await eda.pcb_Drc.check(true, false, true);
const byType = {};
for (const grp of (drcRaw || [])) {
  byType[grp.name || 'DRC'] = grp.count !== undefined ? grp.count : (grp.list ? grp.list.length : 1);
}
return {
  drcPassed, byType,
  totalComps: (await eda.pcb_PrimitiveComponent.getAll()).length,
  totalLines: (await eda.pcb_PrimitiveLine.getAll()).length,
  totalVias: (await eda.pcb_PrimitiveVia.getAll()).length,
  totalPours: (await eda.pcb_PrimitivePour.getAll()).length,
};
"""
drc = invoke_js_body(SESSION, js_drc, timeout_ms=120000)["parsed"]["value"]
(r6.REP_DIR / "final_drc_zero_verified.json").write_text(json.dumps(drc, ensure_ascii=False, indent=2), encoding="utf-8")
print("FINAL LIVE STRICT DRC:", json.dumps(drc, indent=2), flush=True)
sys.exit(0 if drc.get("drcPassed") else 1)
