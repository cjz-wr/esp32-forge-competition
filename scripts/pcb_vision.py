"""Offline PCB layer views. SVG and JSON use the standard library. Pillow adds PNG."""
from __future__ import annotations

import argparse
import hashlib
import json
from html import escape
from pathlib import Path

if __package__:
    from .pcb_router import pad_half_extents
else:
    from pcb_router import pad_half_extents

STACK = {2: [1, 2], 4: [1, 15, 16, 2], 6: [1, 15, 16, 17, 18, 2]}
COLORS = {1: "#44d4ec", 2: "#f39162", 16: "#93de70"}
BG = "#0b1625"


def clip_segment(track, bounds):
    """Intersect the original segment with the crop without bending diagonals."""
    start, end = 0., 1.
    for i, key in enumerate("xy"):
        a, b = track[key+"1"], track[key+"2"]
        if a == b:
            if not bounds[i] <= a <= bounds[i+2]:
                return None
            continue
        lo, hi = sorted((bounds[j]-a)/(b-a) for j in (i, i+2))
        start, end = max(start, lo), min(end, hi)
    if start > end:
        return None
    return [tuple(track[k+"1"]*(1-u)+track[k+"2"]*u for k in "xy") for u in (start, end)]


def render(directory, data, plan, net="", center=None, blockers=(), png=False):
    """All layers are seen from above. Source coordinates are mil, origin bottom left."""
    directory.mkdir(parents=True, exist_ok=True)
    layers = STACK[int(plan["layers"])]
    planes = {p["layer"]: p["net"] for p in plan.get("inner_planes", [])}
    w, h = float(data["board_w"]), float(data["board_h"])
    if w <= 0 or h <= 0 or any(t["layer"] not in layers for t in plan["tracks"]):
        raise ValueError("Invalid board dimensions or layer")
    x0, y0, x1, y1 = 0, 0, w, h
    if center:
        x, y = center
        x0, y0, x1, y1 = max(0, x-300), max(0, y-300), min(w, x+300), min(h, y+300)
    scale = (980 if center else 1800) / max(x1-x0, y1-y0)
    width, height = round((x1-x0)*scale)+64, round((y1-y0)*scale)+86

    def xy(x, y):
        return round((x-x0)*scale)+32, round((y1-y)*scale)+54

    def ink(name, default):
        if net and name == net:
            return "#36ff90"
        if name in blockers:
            return "#ff466a"
        return "#566982" if net else default

    index = {"bounds_mil": [x0, y0, x1, y1], "target": net, "blockers": list(blockers),
             "layers": [], "orientation": "top_view", "plane_fill_rendered": False}
    if png:
        from PIL import Image, ImageDraw
        sheet = Image.new("RGB", (width*2, height*(len(layers)//2)), BG)
    for pos, layer in enumerate(layers):
        slug = f"L{pos+1}_id{layer}"
        tracks = [t for t in plan["tracks"] if t["layer"] == layer]
        label = planes.get(layer)
        title = f"L{pos+1} / ID {layer}   " + (f"{label} PLANE - fill not simulated" if label else f"SIGNAL / {len(tracks)} segments")
        if net:
            title += "   NET " + net
        svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">',
               f'<rect width="100%" height="100%" fill="{BG}"/>']
        if png:
            img = Image.new("RGB", (width, height), BG)
            draw = ImageDraw.Draw(img)

        def line(a, b, color, thickness=1, hint=""):
            svg.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{b[0]}" y2="{b[1]}" stroke="{color}" stroke-width="{thickness}" stroke-linecap="round"><title>{escape(hint)}</title></line>')
            if png:
                draw.line([a, b], fill=color, width=thickness)

        def text(x, y, value, color="#d8eaff"):
            svg.append(f'<text x="{x}" y="{y}" font-family="monospace" font-size="13" fill="{color}">{escape(value)}</text>')
            if png:
                draw.text((x, y-13), value.encode("ascii", "replace").decode(), fill=color)

        step = 100 if center else 500
        for x in range(0, int(w)+1, step):
            if x0 <= x <= x1:
                line(xy(x, y0), xy(x, y1), "#23405a")
                text(xy(x, y0)[0], height-10, str(x))
        for y in range(0, int(h)+1, step):
            if y0 <= y <= y1:
                line(xy(x0, y), xy(x1, y), "#23405a")
                text(0, xy(x0, y)[1], str(y))
        for t in sorted(tracks, key=lambda v: v["net"] == net):
            segment = clip_segment(t, index["bounds_mil"])
            if not segment:
                continue
            line(xy(*segment[0]), xy(*segment[1]),
                 ink(t["net"], COLORS.get(layer, "#bbdaff")),
                 max(1, round(t["width"]*scale)), f'{t["net"]} {t["width"]} mil')
        for p in data["pads"]:
            if p.get("layer", 1) not in (layer, 12) or not (x0 <= p["x"] <= x1 and y0 <= p["y"] <= y1):
                continue
            x, y = xy(p["x"], p["y"])
            a, b = [max(1, round(v*scale)) for v in pad_half_extents(p.get("size"), p.get("rot") or 0)]
            ref = f'{p["des"]}.{p["num"]}'
            color = ink(p.get("net"), "#ffca69")
            svg.append(f'<rect x="{x-a}" y="{y-b}" width="{2*a}" height="{2*b}" fill="{color}"><title>{escape(ref+" "+str(p.get("net")))}</title></rect>')
            if png:
                draw.rectangle((x-a, y-b, x+a, y+b), fill=color)
            if center or (net and p.get("net") == net):
                text(x-a, y-b-2, ref)
        for v in plan["vias"]:
            if not (x0 <= v["x"] <= x1 and y0 <= v["y"] <= y1):
                continue
            x, y = xy(v["x"], v["y"])
            for diameter, color in [(v["diameter"], ink(v["net"], "#ce91fa")), (v["hole"], BG)]:
                r = max(1, round(diameter*scale/2))
                svg.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}"/>')
                if png:
                    draw.ellipse((x-r, y-r, x+r, y+r), fill=color)
        text(32, 22, title)
        text(32, 41, "TOP VIEW / mil / approximate pad envelopes / not manufacturing artwork")
        (directory / (slug+".svg")).write_text("\n".join(svg+["</svg>"]), encoding="utf8")
        if png:
            img.save(directory / (slug+".png"))
            sheet.paste(img, ((pos%2)*width, (pos//2)*height))
        index["layers"].append(dict(id=layer, plane=label, tracks=len(tracks), svg=slug+".svg"))
    if png:
        sheet.save(directory / "comparison.png")
    return index


def export_views(pads_path, route_path, out, net="", png=False, failures_only=False):
    raw = json.loads(pads_path.read_text(encoding="utf-8-sig"))
    data = raw["parsed"]["value"] if "parsed" in raw else raw
    rotations = {c["des"]: c.get("rot", 0) for c in data.get("components", [])}
    for p in data["pads"]:
        p.setdefault("rot", rotations.get(p["des"], 0))
    payload = route_path.read_bytes()
    plan = json.loads(payload)
    for key in ("board_w", "board_h"):
        if abs(plan.get(key, data[key])-data[key]) > .1:
            raise ValueError("Board dimensions do not match the route plan")
    out.mkdir(parents=True, exist_ok=True)
    index = {} if failures_only else render(out, data, plan, net, png=png)
    index.update(route_sha256=hashlib.sha256(payload).hexdigest(), failures=[],
                 layer_ids=STACK[plan["layers"]], repair_history=plan.get("repair_history", []),
                 failed_connections=plan.get("failed_connections", []), png=png)
    for i, diag in enumerate(plan.get("congestion_diagnosis", [])[:12]):
        if not diag.get("pos_mil"):
            continue
        folder = f"failure_{i+1:02}"
        item = render(out / folder, data, plan, diag["net"], diag["pos_mil"],
                      diag.get("blocking_nets", []), png)
        item.update(folder=folder, diagnosis=diag)
        index["failures"].append(item)
    path = out / "vision_index.json"
    path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf8")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path("."))
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--net", default="")
    parser.add_argument("--png", action="store_true", help="Also produce PNGs and comparison sheet (requires Pillow)")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--failures-only", action="store_true")
    scope.add_argument("--all-layers", action="store_true", help="Export complete stack and failure views (default)")
    args = parser.parse_args()
    hw = args.project / "hardware"
    print(export_views(hw / "pcb_pads.json", args.plan or hw / "route_plan.json",
                       args.out or hw / "reports/vision", args.net, args.png, args.failures_only))
