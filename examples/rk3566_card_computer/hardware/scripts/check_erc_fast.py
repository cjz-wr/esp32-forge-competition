#!/usr/bin/env python3
"""Check current global ERC status and inspect only remaining items (fast!)."""
import json, sys
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body
import route_rk3566_6l as r6

js = r"""
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercRaw = await eda.sch_Drc.check(true, false, true);
return { ercPassed, ercCount: Array.isArray(ercRaw) ? ercRaw.length : ercRaw, ercItems: (ercRaw || []).slice(0, 30) };
"""
raw = invoke_js_body(r6.SESSION, js, timeout_ms=45000)
if "value" not in raw.get("parsed", {}):
    print("ERR:", json.dumps(raw, indent=2, ensure_ascii=False)[:1500])
    sys.exit(1)
v = raw["parsed"]["value"]
print("ercPassed:", v["ercPassed"], "ercCount:", v["ercCount"])
for i, it in enumerate(v["ercItems"] or []):
    print(f"  [{i}] {json.dumps(it, ensure_ascii=False)}")

