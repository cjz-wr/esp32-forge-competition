#!/usr/bin/env python3
"""Hardware + Firmware Dependency Graph & ECO Impact Analysis (Blast Radius).

Supports Feature Change Workflow v2.2 for hardware revisions:
- Detects risk level (L0-L4)
- Verifies locked constraints (locked_pins, locked_outline, locked_connectors)
- Computes pinmap diff, block diff, power delta, BOM diff, and impacted firmware macros
- Emits structured JSON + optional Markdown ECO report
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def macro_name(sig: Dict[str, Any]) -> str:
    raw = f"PIN_{sig.get('block_id', '')}_{sig.get('name', '')}".upper()
    return "".join(c if c.isalnum() else "_" for c in raw)


def analyze_revision_impact(
    old_arch: Dict[str, Any],
    new_arch: Dict[str, Any],
    old_pinmap: Dict[str, Any],
    new_pinmap: Dict[str, Any],
    old_bom: Optional[Dict[str, Any]] = None,
    new_bom: Optional[Dict[str, Any]] = None,
    old_board: Optional[Dict[str, Any]] = None,
    new_board: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    # 1. Block diff
    old_blocks = {b["id"]: b for b in old_arch.get("blocks", [])}
    new_blocks = {b["id"]: b for b in new_arch.get("blocks", [])}
    blocks_added = sorted(set(new_blocks) - set(old_blocks))
    blocks_removed = sorted(set(old_blocks) - set(new_blocks))
    blocks_modified = sorted(
        bid for bid in (set(old_blocks) & set(new_blocks)) if old_blocks[bid] != new_blocks[bid]
    )

    # 2. PinMap diff & Firmware macro impact
    old_sigs = {(s["block_id"], s["name"]): s for s in old_pinmap.get("signals", [])}
    new_sigs = {(s["block_id"], s["name"]): s for s in new_pinmap.get("signals", [])}

    pins_added = []
    pins_removed = []
    pins_remapped = []
    fw_macros_impacted = set()

    for key in sorted(set(new_sigs) - set(old_sigs)):
        s = new_sigs[key]
        pins_added.append({"block_id": s["block_id"], "name": s["name"], "gpio": s["gpio"]})
        fw_macros_impacted.add(macro_name(s))

    for key in sorted(set(old_sigs) - set(new_sigs)):
        s = old_sigs[key]
        pins_removed.append({"block_id": s["block_id"], "name": s["name"], "gpio": s["gpio"]})
        fw_macros_impacted.add(macro_name(s))

    for key in sorted(set(old_sigs) & set(new_sigs)):
        if old_sigs[key]["gpio"] != new_sigs[key]["gpio"]:
            pins_remapped.append(
                {
                    "block_id": key[0],
                    "name": key[1],
                    "old_gpio": old_sigs[key]["gpio"],
                    "new_gpio": new_sigs[key]["gpio"],
                }
            )
            fw_macros_impacted.add(macro_name(new_sigs[key]))

    # 3. Locked constraint preservation checks
    locked_violations: List[str] = []
    locked_pins = set(old_pinmap.get("locked_pins", []))
    for s in old_pinmap.get("signals", []):
        if s.get("locked") or s["gpio"] in locked_pins:
            k = (s["block_id"], s["name"])
            if k not in new_sigs:
                locked_violations.append(f"Locked signal {s['block_id']}:{s['name']} ({s['gpio']}) was removed.")
            elif new_sigs[k]["gpio"] != s["gpio"]:
                locked_violations.append(
                    f"Locked signal {s['block_id']}:{s['name']} moved from {s['gpio']} to {new_sigs[k]['gpio']}."
                )

    outline_changed = False
    layers_changed = False
    if old_board and new_board:
        outline_changed = (
            old_board.get("width_mm") != new_board.get("width_mm")
            or old_board.get("height_mm") != new_board.get("height_mm")
        )
        layers_changed = old_board.get("layers") != new_board.get("layers")
        if old_board.get("locked_outline") and outline_changed:
            locked_violations.append(
                f"Locked board outline changed from {old_board.get('width_mm')}x{old_board.get('height_mm')}mm "
                f"to {new_board.get('width_mm')}x{new_board.get('height_mm')}mm."
            )
        old_locked_conns = set(old_board.get("locked_connectors", []))
        new_locked_conns = set(new_board.get("locked_connectors", []))
        missing_conns = sorted(old_locked_conns - new_locked_conns)
        if missing_conns:
            locked_violations.append(f"Locked connectors lost in revision: {missing_conns}")

    # 4. Power delta
    old_load = sum(float(b.get("max_current_ma", 0)) for b in old_blocks.values())
    new_load = sum(float(b.get("max_current_ma", 0)) for b in new_blocks.values())
    power_delta_ma = round(new_load - old_load, 2)

    # 5. BOM diff
    bom_diff = {"added": [], "removed": [], "changed": [], "cost_delta": 0.0}
    if old_bom and new_bom:
        ob = {i["ref"]: i for i in old_bom.get("items", [])}
        nb = {i["ref"]: i for i in new_bom.get("items", [])}
        bom_diff["added"] = [nb[r] for r in sorted(set(nb) - set(ob))]
        bom_diff["removed"] = [ob[r] for r in sorted(set(ob) - set(nb))]
        bom_diff["changed"] = [
            {"ref": r, "old": ob[r]["name"], "new": nb[r]["name"]}
            for r in sorted(set(ob) & set(nb))
            if ob[r] != nb[r]
        ]
        old_cost = sum(float(i.get("unit_price", 0)) * int(i.get("qty", 1)) for i in ob.values())
        new_cost = sum(float(i.get("unit_price", 0)) * int(i.get("qty", 1)) for i in nb.values())
        bom_diff["cost_delta"] = round(new_cost - old_cost, 2)

    # 6. Risk level classification (L0 - L4)
    mcu_changed = old_arch.get("mcu", {}).get("family") != new_arch.get("mcu", {}).get("family") or old_arch.get(
        "mcu", {}
    ).get("model") != new_arch.get("mcu", {}).get("model")
    power_topo_changed = old_arch.get("power", {}).get("input_type") != new_arch.get("power", {}).get("input_type")

    if mcu_changed or outline_changed or layers_changed or power_topo_changed:
        risk_level = "L4"
    elif pins_remapped or (old_load > 0 and abs(power_delta_ma) / old_load > 0.3) or len(blocks_added) + len(blocks_removed) >= 2:
        risk_level = "L3"
    elif blocks_added or blocks_removed or blocks_modified or pins_added or pins_removed:
        risk_level = "L2"
    elif bom_diff["changed"]:
        risk_level = "L1"
    else:
        risk_level = "L0"

    pcb_zones_impacted = sorted(set(blocks_added + blocks_removed + blocks_modified))
    if power_delta_ma != 0:
        pcb_zones_impacted.append("power_distribution")

    return {
        "risk_level": risk_level,
        "locked_constraints_preserved": len(locked_violations) == 0,
        "locked_violations": locked_violations,
        "mcu_changed": mcu_changed,
        "blast_radius": {
            "blocks_added": blocks_added,
            "blocks_removed": blocks_removed,
            "blocks_modified": blocks_modified,
            "pins_added": pins_added,
            "pins_removed": pins_removed,
            "pins_remapped": pins_remapped,
            "power_delta_ma": power_delta_ma,
            "pcb_zones_impacted": pcb_zones_impacted,
            "firmware_macros_impacted": sorted(fw_macros_impacted),
            "bom_diff": bom_diff,
        },
    }


def render_eco_markdown(impact: Dict[str, Any]) -> str:
    br = impact["blast_radius"]
    lines = [
        "# 硬件与固件增量改版 ECO 变更单",
        "",
        f"- **风险等级**：`{impact['risk_level']}`",
        f"- **已锁定约束保留状态**：`{'PASS (0 破坏)' if impact['locked_constraints_preserved'] else 'FAIL (存在破坏)'}`",
        f"- **功耗预算变化**：`{br['power_delta_ma']:+.1f} mA`",
        f"- **BOM 成本变化**：`{br['bom_diff']['cost_delta']:+.2f}`",
        "",
        "## Blast Radius（爆炸半径）",
        f"- 新增功能块：`{br['blocks_added']}`",
        f"- 移除功能块：`{br['blocks_removed']}`",
        f"- 修改功能块：`{br['blocks_modified']}`",
        f"- 新增引脚：`{br['pins_added']}`",
        f"- 移除引脚：`{br['pins_removed']}`",
        f"- 重映射引脚：`{br['pins_remapped']}`",
        f"- PCB 受影响区域：`{br['pcb_zones_impacted']}`",
        f"- 固件受影响宏：`{br['firmware_macros_impacted']}`",
    ]
    if impact["locked_violations"]:
        lines.extend(["", "## 锁定约束违规（MUST 修复）"] + [f"- {v}" for v in impact["locked_violations"]])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Hardware + Firmware ECO Blast Radius Analyzer")
    parser.add_argument("--old-arch", required=True)
    parser.add_argument("--new-arch", required=True)
    parser.add_argument("--old-pinmap", required=True)
    parser.add_argument("--new-pinmap", required=True)
    parser.add_argument("--old-bom")
    parser.add_argument("--new-bom")
    parser.add_argument("--old-board")
    parser.add_argument("--new-board")
    parser.add_argument("--eco-md", help="Optional path to save Markdown ECO report")
    args = parser.parse_args()

    res = analyze_revision_impact(
        old_arch=load_json(Path(args.old_arch)),
        new_arch=load_json(Path(args.new_arch)),
        old_pinmap=load_json(Path(args.old_pinmap)),
        new_pinmap=load_json(Path(args.new_pinmap)),
        old_bom=load_json(Path(args.old_bom)) if args.old_bom else None,
        new_bom=load_json(Path(args.new_bom)) if args.new_bom else None,
        old_board=load_json(Path(args.old_board)) if args.old_board else None,
        new_board=load_json(Path(args.new_board)) if args.new_board else None,
    )
    if args.eco_md:
        Path(args.eco_md).write_text(render_eco_markdown(res), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["locked_constraints_preserved"] else 2


if __name__ == "__main__":
    sys.exit(main())
