#!/usr/bin/env python3
"""Search LCSC official system library for RK3566-compatible Wi-Fi + Bluetooth combo modules & IPEX-1 RF connector."""
from __future__ import annotations
import json, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from eda_bridge import invoke_js_body

SESSION = "73d1b276-f0ed-4531-b6b6-f0b29d2dcaf9"

js = r"""
const queries = [
  'AP6256', 'AP6212', 'AP6212A', 'RTL8821CS', 'RTL8723DS',
  'BL-M8821CS1', '6221A-SRC', '6256B', 'AIC8800', 'IPEX'
];
const out = {};
for (const q of queries) {
  try {
    const items = await eda.lib_Device.search(q, undefined, undefined, undefined, 8, 1);
    out[q] = (items || []).slice(0, 6).map(x => ({
      uuid: x.uuid,
      libUuid: x.libraryUuid,
      name: x.name,
      mpn: x.manufacturerId || x.productCode || '',
      lcsc: x.supplierId || '',
      fp: x.footprintName || '',
      desc: (x.description || '').slice(0, 90),
    }));
  } catch (e) {
    out[q] = { err: String(e) };
  }
}
return out;
"""
res = invoke_js_body(SESSION, js, timeout_ms=90000)["parsed"]["value"]
print(json.dumps(res, ensure_ascii=False, indent=2))
