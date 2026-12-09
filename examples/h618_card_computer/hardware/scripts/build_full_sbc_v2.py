#!/usr/bin/env python3
"""Place & wire all 4 clean A3 sheets of H618-Full-Discrete-SBC, verify global ERC=0, and export 4 PNGs."""
import json
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from eda_bridge import invoke_js_body
import build_full_sbc_sch as b

SESSION = b.SESSION
REP_DIR = b.REP_DIR

META = {
    "projUuid": "321feed2af9049dc904858616a624ad6",
    "schUuid": "6ed19fde6a410cff",
    "P1": {"uuid": "98d81fee158b8156", "name": "P1_Power_PMIC_TypeC"},
    "P2": {"uuid": "8b4ae9b18eadee4c", "name": "P2_H618_SoC_LPDDR4"},
    "P3": {"uuid": "ca7408d677821a8c", "name": "P3_H618_IO_USB_ETH"},
    "P4": {"uuid": "e3ae00898c7900f2", "name": "P4_WiFi_TF_LCD_Audio"},
}


def main() -> int:
    # Do NOT call modifySchematicPageTitleBlock BEFORE wiring (sch_builder step 7 resizes each sheet to physical A3 safely AFTER wires!)
    for pk in ("P1", "P2", "P3", "P4"):
        b.PAGES[pk] = META[pk]

    probed = b.load_probed_pins()
    builders = {
        "P1": b.build_p1(),
        "P2": b.build_p2(probed),
        "P3": b.build_p3(probed),
        "P4": b.build_p4(),
    }

    summary = {"meta": META}
    for pk in ("P1", "P2", "P3", "P4"):
        comps, bp = builders[pk]
        print(f"=== [{pk}] Placing {len(comps)} symbols ===", flush=True)
        pins_data = b.place_page(pk, comps)
        (REP_DIR / f"{pk.lower()}_pins.json").write_text(json.dumps(pins_data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"=== [{pk}] Wiring ===", flush=True)
        w = b.wire_page(pk, bp, pins_data)
        ov = (w["result"].get("overlaps") or {}).get("overlaps", [])
        summary[pk] = {
            "placed": pins_data["placed_count"],
            "wires": w["result"].get("wireOk"),
            "flags": w["result"].get("flagOk"),
            "labels": w["result"].get("labelOk"),
            "nc": w["result"].get("ncOk"),
            "unresolved": len(w["plan"]["unresolved"]),
            "collisions": len(w["plan"]["collisions"]),
            "overlaps": len(ov),
        }
        print(f"=== [{pk}] Done: {summary[pk]} ===", flush=True)

    # Global strict ERC across ALL 4 A3 schematic sheets
    erc_js = """
await eda.sch_Netlist.getNetlist().catch(() => {});
const passed = await eda.sch_Drc.check(true, false, false);
const details = await eda.sch_Drc.check(true, false, true);
return { ercPassed: passed, ercCount: (details || []).length, ercDetails: (details || []).slice(0, 20) };
""".strip()
    erc_val = invoke_js_body(SESSION, erc_js, timeout_ms=60000).get("parsed", {}).get("value", {})
    summary["GLOBAL_ERC"] = erc_val

    # Export all 4 A3 PNG sheets in one ZIP bundle
    bundle_path = b.export_page_png("P4")
    sheets_dir = REP_DIR / "sheets_v2"
    sheets_dir.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(bundle_path):
        with zipfile.ZipFile(bundle_path) as zf:
            zf.extractall(sheets_dir)
            summary["exported_pngs"] = [str(sheets_dir / n) for n in zf.namelist()]
    else:
        summary["exported_pngs"] = [str(bundle_path)]

    (REP_DIR / "multi_sheet_summary_v2.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 0 if erc_val.get("ercPassed") else 1


if __name__ == "__main__":
    sys.exit(main())
