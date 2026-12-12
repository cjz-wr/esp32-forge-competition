#!/usr/bin/env python3
"""Render crisp high-res schematic_page_1.png & schematic_page_4.png via eda.sch_Document.renderRegion or openDocument!"""
import base64, json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

PREV_DIR = Path(__file__).resolve().parents[1] / "previews"

for page_name, tab_id, fname in [
    ("P1_Power_PMIC_Debug", "fcb8236d4c82e9bb@6e36fd7efb59471e8319127861aa6df3", "schematic_page_1.png"),
    ("P4_Expansion_HDMI_BT_MIPI", "0f8d63bb95f22e8b@6e36fd7efb59471e8319127861aa6df3", "schematic_page_4.png"),
]:
    js = f"""
let res = null;
try {{
  res = await eda.sch_Document.renderRegion({{ schematicName: 'Schematic1', pageName: {json.dumps(page_name)}, region: {{ minX: -40, minY: -40, maxX: 2640, maxY: 1640 }}, width: 2400, height: 1500, format: 'png' }});
}} catch (e) {{
  res = 'err1:' + String(e);
}}
if (res && typeof res === 'object') {{
  const flat = res.data && typeof res.data === 'object' ? res.data : res;
  for (const k of Object.keys(flat)) {{
    const v = flat[k];
    if (typeof v === 'string' && v.startsWith('data:image')) {{
      return {{ kind: 'dataurl:' + k, size: v.length, b64: v.split(',')[1] }};
    }}
    if (typeof v === 'string' && v.length > 5000) {{
      return {{ kind: 'rawb64:' + k, size: v.length, b64: v }};
    }}
    if (v && typeof v === 'object' && typeof v.arrayBuffer === 'function') {{
      const buf = new Uint8Array(await v.arrayBuffer());
      let bin = '';
      for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
      return {{ kind: 'blob:' + k, size: buf.length, b64: btoa(bin) }};
    }}
  }}
  return {{ kind: 'obj_inspect', keys: Object.keys(res), preview: JSON.stringify(res).slice(0, 300) }};
}}
return {{ kind: 'other', renderRes: String(res).slice(0,200) }};
"""
    val = invoke_js_body(r6.SESSION, js, timeout_ms=45000)["parsed"]["value"]
    print(fname, {k: v for k, v in val.items() if k != "b64"})
    if val.get("b64") and val.get("size", 0) > 20000:
        (PREV_DIR / fname).write_bytes(base64.b64decode(val["b64"]))
        print(f"  Saved crisp {fname}: {val['size']} bytes")
