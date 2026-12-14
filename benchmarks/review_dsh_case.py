"""Recheck a saved DSH case without contacting EDA or changing the project."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pcb_layout_checker
import sch_builder
import sch_placer


def review(hw, plan_path, limit, out=None):
    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))

    bp = read(hw / "sch_blueprint.json")
    pages, info = sch_placer.split_schematic_pages(bp, max_per_page=limit)
    pins = {}
    for source in (hw / "pages").glob("pins_*.json"):
        for comp in read(source)["components"]:
            ref = comp["ref"]
            if ref in pins:
                raise ValueError(f"Repeated pin snapshot for {ref}. Use one consistent original project.")
            pins[ref] = comp
    if set(pins) != {comp["ref"] for comp in bp["components"]}:
        raise ValueError("Snapshot and schematic reference sets disagree")
    info["checks"] = []
    if out:
        out.mkdir(parents=True, exist_ok=True)
    for i, page in enumerate(pages, 1):
        snapshot = {"components": [pins[c["ref"]] for c in page["components"]]}
        for c in page["components"]:
            old = pins[c["ref"]]
            delta = (c.get("rot", 0) - old.get("rot", 0)) % 360
            if delta % 90:
                raise ValueError("Only orthogonal symbol rotations are supported")
            for pin in old["pins"]:
                dx, dy = pin["x"]-old["x"], pin["y"]-old["y"]
                for _ in range(int(delta // 90)):
                    dx, dy = -dy, dx
                pin.update(x=old["x"]+dx, y=old["y"]+dy, rot=(pin.get("rot", 0)+delta) % 360)
            old["rot"] = c.get("rot", 0)
        placed, _ = sch_placer.auto_place_schematic(page, snapshot)
        for c in placed["components"]:
            old = pins[c["ref"]]
            if old.get("rot", 0) != c.get("rot", 0):
                raise ValueError("Changed rotation requires fresh pin coordinates")
            for pin in old["pins"]:
                for axis in "xy":
                    pin[axis] += c[axis] - old[axis]
            old.update(x=c["x"], y=c["y"])
        wire = sch_builder.compile_wire_plan(placed, snapshot, auto_nc=True)
        if out:
            for name, item in (("page", placed), ("wire", wire)):
                (out / f"{name}_{i}.json").write_text(json.dumps(item, ensure_ascii=False, indent=2), "utf8")
        info["checks"].append({"score": sch_placer.score_sch_placement(placed, snapshot),
                               "collisions": wire["collisions"]})
    plan = read(plan_path)
    data = read(hw / "pcb_pads.json")
    data = data["parsed"]["value"] if "parsed" in data else data
    layout = pcb_layout_checker.check_pcb_layout({**data, **plan})
    clean = all(c["score"]["clean"] and not c["collisions"] for c in info["checks"])
    return {"offline_only": True, "layers": plan["layers"], "schematic": info, "layout": layout,
            "ok": clean and layout["passed"] and plan["passed"] and not plan["failed_connections"]}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("plan", type=Path)
    cli.add_argument("--max-per-page", type=int, default=40)
    cli.add_argument("--out", type=Path, help="Separate directory for offline page/route previews")
    args = cli.parse_args()
    if args.out and args.out.resolve().is_relative_to(args.project.resolve()):
        cli.error("Use an output directory outside the original project")
    result = review(args.project / "hardware", args.plan, args.max_per_page, args.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["ok"] else 1)
