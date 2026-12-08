"""Expression-table tier end to end: DE -> mechanism -> figures -> literature checks -> report."""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="folder with GSE*/ raw GEO files (checksums pinned in datasets.py)")
    ap.add_argument("--refs", required=True, help="folder with reference files (checksums pinned in refs_manifest.json)")
    ap.add_argument("--output", required=True, help="new folder")
    ap.add_argument("--permutations", default="1000")
    a = ap.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    py = [sys.executable, "-B"]
    steps = [
        [*py, HERE / "run_de.py", "--data", a.data, "--hgnc", Path(a.refs) / "hgnc_complete_set.txt", "--output", out / "de"],
        [*py, HERE / "run_mechanism.py", "--de", out / "de", "--refs", a.refs, "--output", out / "mechanism", "--permutations", a.permutations],
        [*py, HERE / "figures.py", "--data", a.data, "--refs", a.refs, "--de", out / "de", "--mech", out / "mechanism", "--output", out / "figures"],
        [*py, HERE / "deconvolution.py", "--data", a.data, "--refs", a.refs, "--output", out / "deconvolution"],
        [*py, HERE / "known_answers.py", out / "de", out / "mechanism", out / "known_answers.json"],
        [*py, HERE / "report.py", "--run", out],
    ]
    for s in steps:
        print(">>", " ".join(map(str, s[2:4])), flush=True)
        subprocess.run([str(x) for x in s], check=True)


if __name__ == "__main__":
    main()
