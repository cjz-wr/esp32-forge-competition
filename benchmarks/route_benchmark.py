"""Offline route regression benchmark. Never opens EDA or modifies the fixtures."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CASES = {"555": ("555-breath_Trae", 2), "s3": ("esp32-4p-hy4", 4),
         "p4": ("esp32p4_6l_multimedia_terminal", 6)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, default="555")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--baseline", type=Path, help="Trusted previous pcb_router.py to compare")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    folder, layers = CASES[args.case]
    pads = ROOT / "examples" / folder / "hardware" / "pcb_pads.json"
    if not pads.is_file():
        public = {"555": "555_breath_deepseek_dsh/hardware/reports",
                  "s3": "esp32s3_4l_gateway_deepseek_dsh/hardware"}
        if args.case not in public:
            parser.error(f"Missing fixture: {pads}")
        pads = ROOT / "examples" / public[args.case] / "pcb_pads.json"
    routers = {"current": ROOT / "scripts/pcb_router.py"}
    if args.baseline:
        routers["baseline"] = args.baseline
    timings = {key: [] for key in routers}
    hashes = set()
    passed = True
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(args.repeat):
            for key in (list(routers) if i % 2 == 0 else list(reversed(routers))):
                output = Path(tmp) / f"{key}-{i}.json"
                start = time.perf_counter()
                result = subprocess.run([sys.executable, "-X", "utf8", str(routers[key]), "--pads-json",
                                         str(pads), "--layers", str(layers), "--out", str(output)],
                                        stdout=subprocess.DEVNULL, timeout=360)
                timings[key].append(time.perf_counter() - start)
                if not output.exists():
                    return 1
                data = output.read_bytes()
                hashes.add(hashlib.sha256(data).hexdigest())
                passed &= result.returncode == 0 and json.loads(data)["passed"] is True
    print(json.dumps({"case": args.case, "fixture": str(pads.relative_to(ROOT)), "passed": passed, "identical": len(hashes) == 1,
                      "median_s": {k: statistics.median(v) for k, v in timings.items()},
                      "samples_s": timings, "sha256": sorted(hashes)}, indent=2))
    return 0 if passed and len(hashes) == 1 else 1


if __name__ == "__main__":
    sys.exit(main())
