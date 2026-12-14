"""Read JLCEDA Gerber.zip and render copper with through drills, in shared board coordinates."""
import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path


def export_actual(archive, out):
    from gerbonara import GerberFile, ExcellonFile
    out.mkdir(parents=True, exist_ok=True)
    result = {"source_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
              "orientation": "top_view", "layers": [], "drills": {}}
    with zipfile.ZipFile(archive) as z:
        def read(name):
            if z.getinfo(name).file_size > 64000000:
                raise ValueError("Oversize CAM member")
            return z.read(name).decode("utf-8-sig")
        outline = GerberFile.from_string(read("Gerber_BoardOutlineLayer.GKO"))
        bounds = outline.bounding_box()
        result["bounds_mm"] = bounds
        holes = []
        for name in z.namelist():
            if not name.endswith(".DRL"):
                continue
            if not re.fullmatch(r"Drill_(?:N?PTH)_Through(?:_Via)?\.DRL", name):
                raise ValueError("Only through holes are supported: "+name)
            # Gerbonara 1.5 needs a linear routed slot in place of the G85 shorthand.
            code = re.sub(r"(?m)^(X[-+.0-9]+Y[-+.0-9]+)G85(X[-+.0-9]+Y[-+.0-9]+)\r?$",
                          r"G00\1\nM15\nG01\2\nM16\nG05", read(name))
            drill = ExcellonFile.from_string(code)
            result["drills"][name] = len(drill.objects)
            for obj in drill.objects:
                obj.polarity_dark = False
                holes.append(obj)
        inner = sorted(n for n in z.namelist() if n.startswith("Gerber_InnerLayer"))
        if len(inner) not in (0, 2, 4) or inner != [f"Gerber_InnerLayer{i}.G{i}" for i in range(1,len(inner)+1)]:
            raise ValueError("Unexpected inner layer names")
        for i, name in enumerate(["Gerber_TopLayer.GTL", *inner, "Gerber_BottomLayer.GBL"], 1):
            copper = GerberFile.from_string(read(name))
            copper.objects.extend(holes)
            path = out / f"L{i}.svg"
            path.write_text(str(copper.to_svg(force_bounds=bounds, fg="#bb691b", bg="#ffffff")), "utf8")
            result["layers"].append({"source": name, "svg": path.name})
    target = out / "gerber_index.json"
    target.write_text(json.dumps(result, indent=2), "utf8")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(export_actual(args.archive, args.out))
