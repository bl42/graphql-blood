"""Measure schema construction and uncached Schema.validate on one Linux CPU."""
import argparse
import csv
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess as sp
import tempfile

import compare_native
import run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="also build this Git revision with the same fixture")
    parser.add_argument("--cpu", type=int, default=max(os.sched_getaffinity(0)))
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--csv", type=Path, required=True)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    samples = {}
    with tempfile.TemporaryDirectory() as tmp, args.csv.open("x", newline="") as out:
        fixture = Path(tmp) / "fixture"
        fixture.mkdir()
        shutil.copyfile(run.HERE / "validation.blood", fixture / "main.blood")
        shutil.copyfile(run.HERE / "native/package.blood", fixture / "package.blood")
        builds = [("working", Path(tmp) / "working")]
        run.build_native(builds[0][1], fixture=fixture)
        if args.base:
            base = Path(tmp) / "base"
            revision = compare_native.build(args.base, base, fixture)
            builds.append((revision, base))
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow("revision,round,cpu,schema,types,case,calls,elapsed_ns,allocations,bytes".split(","))
        for trial in range(1, args.rounds + 1):
            for revision, directory in builds:
                rows = sp.check_output(["taskset", "-c", str(args.cpu), directory / "server"], text=True)
                for row in csv.reader(rows.splitlines()):
                    schema, size, case, calls, *totals = row
                    writer.writerow([revision, trial, args.cpu, *row])
                    key = (schema, size, case, revision[:10])
                    samples.setdefault(key, []).append([int(n) / int(calls) for n in totals])
            builds.reverse()
    print("schema types case revision ns/call allocations/call bytes/call")
    for key, rows in samples.items():
        print(*key, *(f"{median(column):.0f}" for column in zip(*rows, strict=True)))


if __name__ == "__main__":
    main()
