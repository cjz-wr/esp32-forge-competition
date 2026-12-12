#!/usr/bin/env python3
"""Export full 6-layer production deliverables (Gerber ZIP, BOM CSV, CPL CSV, Interactive BOM HTML, .epro2) directly from JLCEDA Pro."""
import base64
import json
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "50dc02e9-03f1-48bf-9a16-dd7c7210f101"
MFG_DIR = Path(__file__).resolve().parents[1] / "manufacturing"
MFG_DIR.mkdir(parents=True, exist_ok=True)


def export_one(label: str, js_expr: str, out_name: str) -> dict:
    js = f"""
const cur = await eda.dmt_SelectControl.getCurrentDocumentInfo().catch(()=>null);
if (!cur || cur.documentType !== 3) {{
  const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
  await new Promise(r => setTimeout(r, 600));
}}
const f = await ({js_expr});
if (!f) return {{ ok: false, err: 'null file returned' }};
const buf = new Uint8Array(await f.arrayBuffer());
let bin = '';
const chunk = 0x8000;
for (let i = 0; i < buf.length; i += chunk) {{
  bin += String.fromCharCode.apply(null, buf.subarray(i, i + chunk));
}}
return {{ ok: true, name: f.name || '', size: buf.length, b64: btoa(bin) }};
""".strip()
    r = invoke_js_body(SESSION, js, timeout_ms=120000)
    if not r.get("ok"):
        return {"label": label, "ok": False, "error": r.get("stderr") or str(r)}
    val = r["parsed"]["value"]
    if not val.get("ok"):
        return {"label": label, "ok": False, "error": val}
    raw = base64.b64decode(val["b64"])
    out_path = MFG_DIR / out_name
    out_path.write_bytes(raw)
    extra = {}
    if out_path.suffix.lower() == ".zip" and zipfile.is_zipfile(out_path):
        with zipfile.ZipFile(out_path) as zf:
            extra["zip_entries"] = zf.namelist()
    return {"label": label, "ok": True, "path": str(out_path), "size_bytes": len(raw), "orig_name": val.get("name"), **extra}


def main() -> int:
    results = []
    results.append(export_one("Gerber", "eda.pcb_ManufactureData.getGerberFile('Gerber_RK3566_Card_Computer')", "Gerber_RK3566_Card_Computer.zip"))
    results.append(export_one("BOM", "eda.pcb_ManufactureData.getBomFile('BOM_RK3566_Card_Computer', 'csv')", "BOM_RK3566_Card_Computer.csv"))
    results.append(export_one("CPL", "eda.pcb_ManufactureData.getPickAndPlaceFile('CPL_RK3566_Card_Computer', 'csv')", "CPL_RK3566_Card_Computer.csv"))
    results.append(export_one("InteractiveBOM", "eda.pcb_ManufactureData.getInteractiveBomFile('iBOM_RK3566_Card_Computer')", "iBOM_RK3566_Card_Computer.html"))
    (MFG_DIR / "export_manifest.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
