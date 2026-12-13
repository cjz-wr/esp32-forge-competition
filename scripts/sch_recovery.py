"""Conservative schematic checkpoints and single-page recovery for forge_run."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

BUILDER = str(Path(__file__).with_name("sch_builder.py"))
MAX_REPAIRS = 2


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def live_pages(session):
    if __package__:
        from .eda_bridge import invoke_js_body
    else:
        from eda_bridge import invoke_js_body
    result = invoke_js_body(session, """
const boards = await eda.dmt_Board.getAllBoardsInfo();
if (boards.length !== 1) return [];
const project = await eda.dmt_Project.getCurrentProjectInfo();
const netlist = await eda.sch_Netlist.getNetlist();
return {project: project.uuid, pages: boards[0].schematic.page.map(p => p.uuid), netlist};
""", timeout_ms=15000)
    value = (result.get("parsed") or {}).get("value") if result.get("ok") else None
    if not isinstance(value, dict) or not value.get("project") or not value.get("netlist"):
        return None
    value["netlist"] = hashlib.sha256(json.dumps(value["netlist"], sort_keys=True).encode()).hexdigest()
    return value


def fingerprints(hw, count):
    paths = [hw / "sch_blueprint.json"]
    for i in range(1, count + 1):
        paths.extend([hw / "pages" / f"page_{i}.json", hw / "pages" / f"pins_{i}.json",
                      hw / "reports" / f"schematic_page_{i}.png"])
    return {str(p.relative_to(hw)): digest(p) for p in paths}


def save_checkpoint(path, circuit, session, limit, pages, layers, attempts, erc_ok):
    if not circuit.is_file():
        return False
    try:
        signatures = fingerprints(path.parent.parent, len(pages))
    except OSError:
        return False  # incomplete previews must not authorize reuse
    live = live_pages(session) if erc_ok and any(r["issues"] for r in pages) else None
    data = dict(live=live, circuit=digest(circuit), session=session, limit=limit, pages=pages,
                layers=layers, attempts=attempts, erc_ok=erc_ok, signatures=signatures)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)
    return bool(live)


def load_checkpoint(path, circuit, session, page, resume, rebuild):
    if rebuild:
        return None
    if not path.is_file():
        if page is not None:
            raise ValueError("No verified schematic checkpoint. Do not use sch-fix on an unrelated project.")
        return None
    data = json.loads(path.read_text(encoding="utf8"))
    if data["session"] != session or data["circuit"] != digest(circuit):
        if page is not None:
            raise ValueError("Circuit or session changed. Cannot reuse this page.")
        return None
    failed = [r["page"] for r in data["pages"] if r["issues"]]
    if not data["erc_ok"]:
        raise ValueError("Previous ERC failed. Diagnose live_sch_audit.json before retrying unchanged inputs.")
    if not failed:
        if page is not None:
            raise ValueError("sch-fix requires a visual failure with a clean electrical audit.")
        return None
    if not resume and page is None:
        raise ValueError(f"Pagination locked. Use --stage sch-fix --page {failed[0]} or --resume.")
    if page is not None and page not in failed:
        raise ValueError(f"Choose a failed page from {failed}.")
    if data["attempts"] >= MAX_REPAIRS:
        raise ValueError("Repair budget exhausted. Inspect schematic_visual_audit.json before rebuilding.")
    hw = path.parent.parent
    if data["signatures"] != fingerprints(hw, len(data["pages"])):
        raise ValueError("Schematic files changed since audit. Refusing to reuse stale pages.")
    if any((r.get("repair_error") or {}).get("rollback_ok") is False for r in data["pages"]):
        raise ValueError("Previous rollback failed. Inspect the affected page before further edits.")
    expected = [(r.get("overlaps") or {}).get("pageUuid") for r in data["pages"]]
    live = data.get("live")
    if not live or not all(expected) or live.get("pages") != expected or live_pages(session) != live:
        raise ValueError("Project, pages or netlist changed or unavailable. Stopping before edits.")
    data["attempts"] += 1
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)
    return data


def rebuild_page(run, name, bp, pins, uuid, session):
    """Reposition clears wires. Always reconstruct wires and zones in order."""
    base = [sys.executable, BUILDER]
    live = ["--blueprint", str(bp), "--session", session]
    target = [*live, "--page-uuid", uuid]
    steps = [
        ("reposition", [*base, "reposition", *target, "--pins-out", str(pins)]),
        ("wire", [*base, "wire", *live, "--pins", str(pins), "--no-zones", "--auto-nc", "--skip-erc"]),
        ("zones", [*base, "draw-zones", *target, "--out", str(bp), "--skip-erc"]),
    ]
    results = {}
    for key, cmd in steps:
        try:
            result = run(name + "_" + key, cmd, timeout_s=180)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return results, {"step": key, "error": str(exc)}
        val = result.get("parsed") or {}
        if not result["ok"] or not val or val.get("missing_refs") or val.get("unresolved") or val.get("collisions"):
            return results, result
        if key == "reposition" and val.get("pageUuid") != uuid:
            return results, {"step": key, "error": "Wrong page after reposition"}
        if key == "zones" and "zone_overflows" not in val:
            return results, {"step": key, "error": "Missing zone audit"}
        results[key] = result
    return results, None


def heal(run, idx, bp, pins, uuid, session, overflows):
    shifts = {}
    for item in overflows:
        move = item.get("suggested_move_group") or {}
        delta = (int(move.get("dx", 0)), int(move.get("dy", 0)))
        if item.get("ref") and max(map(abs, delta)) >= 10:
            shifts.setdefault(delta, []).append(item["ref"])
    if not shifts:
        return {}, None
    if not uuid:
        return {}, {"error": "Missing page UUID"}
    name = f"p{idx}_overflow_heal"
    candidate = bp.with_suffix(".candidate.json")
    candidate.write_bytes(bp.read_bytes())
    for (dx, dy), refs in shifts.items():
        # Offline only. move-group writes its output BEFORE any live invocation.
        cmd = [sys.executable, BUILDER, "move-group", "--blueprint", str(candidate),
               "--out", str(candidate), "--refs", ",".join(refs), "--dx", str(dx), "--dy", str(dy),
               "--exclude-zone-box"]
        move = run(name + "_move", cmd, timeout_s=30)
        moved = ((move.get("parsed") or {}).get("blueprint_sync") or {}).get("moved_refs", [])
        if not move["ok"] or set(moved) != set(refs):
            return {}, {"error": "Candidate move failed", "detail": move}
    trial_pins = pins.with_suffix(".candidate.json")
    results, error = rebuild_page(run, name, candidate, trial_pins, uuid, session)
    if not error and not results["zones"]["parsed"]["zone_overflows"]:
        bp.with_suffix(".before-heal.json").write_bytes(bp.read_bytes())
        pins.with_suffix(".before-heal.json").write_bytes(pins.read_bytes())
        candidate.replace(bp)
        trial_pins.replace(pins)
        return results, None
    restored, failure = rebuild_page(run, f"p{idx}_rollback", bp, pins, uuid, session)
    return restored, {"error": "Candidate rejected", "detail": error or results["zones"],
                      "rollback_ok": failure is None, "rollback_error": failure}
