"""Compare the same configured operation on v0.6.1, this tree and opt-in middleware."""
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


def build(work, baseline):
    paths = ["graphql", "dataloader", "plugins", "examples", "package.lock", "workspace.blood"]
    if baseline:
        data = sp.check_output(["git", "archive", "v0.6.1", *paths], cwd=run.ROOT)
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
    if not baseline:
        shutil.copyfile(run.HERE / "scopes.blood", fixture / "scopes.blood")
    sp.run(["blood", "pkg", "fetch"], cwd=work, check=True)
    for entry in (["baseline"] if baseline else ["baseline", "scopes"]):
        (fixture / "main.blood").write_text(
            "namespace bench\npub fn main() needs { std.sys.Stdio, std.sys.Clock } "
            "fails { graphql.SchemaError, std.sys.IoError } { " + entry + "()? }\n"
        )
        sp.run(["blood", "build", "bench.main", "--release", "-o", entry], cwd=work, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--cpu", type=int, default=min(os.sched_getaffinity(0)))
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    rows = []
    samples = defaultdict(list)
    with tempfile.TemporaryDirectory() as tmp:
        base, tree = Path(tmp) / "base", Path(tmp) / "tree"
        build(base, True)
        build(tree, False)
        entries = [("v0.6.1", base / "baseline"), ("tree", tree / "baseline"), ("tree", tree / "scopes")]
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
