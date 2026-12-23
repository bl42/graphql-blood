"""Regenerate the independent GraphQL.js oracle in a disposable directory."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ORACLE = ROOT / "final-contract"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--traces", type=Path, default=ROOT / "owner-stop",
                        help="Directory with matched.tsv, grouped-one.tsv and grouped-eight.tsv")
    args = parser.parse_args()
    files = [args.traces.resolve() / (name + ".tsv")
             for name in ("matched", "grouped-one", "grouped-eight")]
    script = ORACLE / "random.cjs"
    modules = str(Path(__file__).resolve().parent / "node_modules")
    if os.environ.get("NODE_PATH"):
        modules += os.pathsep + os.environ["NODE_PATH"]
    with tempfile.TemporaryDirectory(prefix="gb-reference-") as temp:
        directory = Path(temp)
        def run(*options):
            return subprocess.run(["node", script, *options], cwd=directory,
                                  env=dict(os.environ, NODE_ENV="production", NODE_PATH=modules), check=True,
                                  stdout=subprocess.PIPE, text=True, timeout=180).stdout
        print(run("make", "2048"), end="")
        for name in ("queries.txt", "oracle.ndjson", "raised.ndjson"):
            raw = (directory / name).read_bytes()
            if raw != (ORACLE / name).read_bytes():
                raise SystemExit(f"Oracle differs: {name}")
            print(f"{name}: byte-identical ({len(raw):,} bytes)")
        report = run(*files)
        for line in report.splitlines():
            print(line.replace(str(args.traces.resolve()) + "/", ""))
        if report.count("exact error sets=1594/2048; additional raised sibling errors=1479 in 454 documents") != 3:
            raise SystemExit("Unexpected error comparison")
        if report.count("fetches=3655 guards=8763 policies=21898") != 2 or \
                report.count("fetches=20246 guards=8763 policies=21898") != 1:
            raise SystemExit("Unexpected effects or backend dispatches")


if __name__ == "__main__":
    main()
