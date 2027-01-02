"""Compare current execution with v0.6.1 (middleware) or v0.7.0 (scalar coercion)."""
import argparse
import csv
import io
import os
import shutil
import statistics
import subprocess as sp
import tarfile
import tempfile
from collections import defaultdict
from pathlib import Path

import run


def build(work, baseline, scalars=False):
    paths = ["graphql", "dataloader", "plugins", "examples", "package.lock", "workspace.blood"]
    if baseline:
        data = sp.check_output(["git", "archive", "v0.7.0" if scalars else "v0.6.1", *paths], cwd=run.ROOT)
        with tarfile.open(fileobj=io.BytesIO(data)) as files:
            files.extractall(work, filter="data")
    else:
        work.mkdir()
        for path in paths:
            src = run.ROOT / path
            (shutil.copytree if src.is_dir() else shutil.copyfile)(src, work / path)
    manifest = work / "workspace.blood"
    manifest.write_text(manifest.read_text().replace("examples/greetings", "bench"))
    fixture = work / "bench"
    fixture.mkdir()
    shutil.copyfile(run.HERE / "native/package.blood", fixture / "package.blood")
    shutil.copyfile(run.HERE / "middleware.blood", fixture / "middleware.blood")
    if scalars:
        shutil.copyfile(run.HERE / "scalar_controls.blood", fixture / "scalar_controls.blood")
    if not baseline:
        extra = "scalar_hooks.blood" if scalars else "scopes.blood"
        shutil.copyfile(run.HERE / extra, fixture / extra)
    sp.run(["blood", "pkg", "fetch"], cwd=work, check=True)
    entries = ["controls", "hooks"] if scalars else ["baseline", "scopes"]
    for entry in entries[:1] if baseline else entries:
        (fixture / "main.blood").write_text(
            "namespace bench\npub fn main() needs { std.sys.Stdio, std.sys.Clock } "
            "fails { graphql.SchemaError, std.sys.IoError } { " + entry + "()? }\n"
        )
        sp.run(["blood", "build", "bench.main", "--release", "-o", entry], cwd=work, check=True)
    return [work / entry for entry in entries]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--scalars", action="store_true", help="compare scalar coercion against v0.7.0")
    args = parser.parse_args()
    rows = []
    samples = defaultdict(list)
    with tempfile.TemporaryDirectory() as tmp:
        base, tree = Path(tmp) / "base", Path(tmp) / "tree"
        old, _ = build(base, True, args.scalars)
        same, extra = build(tree, False, args.scalars)
        entries = [("v0.7.0" if args.scalars else "v0.6.1", old), ("tree", same), ("tree", extra)]
        for i in range(args.rounds):
            for order, (rev, exe) in enumerate(entries):
                data = sp.check_output(["taskset", "-c", str(args.cpu), exe], text=True)
                for case, *fields in csv.reader(data.splitlines()):
                    n, ns, allocs, size = map(int, fields)
                    rows.append([i, order, rev, case, n, ns, allocs, size])
                    samples[rev, case].append((ns / n, allocs / n, size / n))
            entries.append(entries.pop(0))
    if args.csv:
        with args.csv.open("x", newline="") as out:
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow("round order revision case operations elapsed_ns allocations bytes".split())
            writer.writerows(rows)
    print("revision case median_ns/op allocations/op bytes/op")
    for key, values in samples.items():
        print(*key, *(round(statistics.median(col), 2) for col in zip(*values)))


if __name__ == "__main__":
    main()
