"""Collect compiled plan timings or verify the full comparison archive offline."""
import argparse
import csv
import io
from pathlib import Path
from statistics import median
import subprocess as sp
import tempfile

import compare_native
import engines
import pipelines
import postgres
import report
import run

BASE = "f99a9f5b05e17ec410a4f1e0cd72c3c2a1bba997"
HARDENED = "72fff2fd035e0d503115673190b31ea87f74c098"
OPTIMIZED = "e9e893066fe712f113af9f2d204179a53702479d"


def collect_plans(output, cpu):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        run.build_native(work, plans=True)
        text = sp.check_output(["taskset", "-c", str(cpu), "./server"], cwd=work, text=True)
    rows = list(csv.reader(io.StringIO(text)))
    with output.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["round", "compiled", "elapsed_ns"])
        writer.writerows(rows)
    plans(output)


def plans(path):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 16:
        raise ValueError("incomplete plan measurements")
    samples = [[], []]
    for index, row in enumerate(rows):
        trial, order = divmod(index, 2)
        compiled = (trial + order) % 2
        elapsed = int(row["elapsed_ns"])
        if (int(row["round"]) != trial or row["compiled"] != ("false", "true")[compiled]
                or elapsed <= 0):
            raise ValueError(f"invalid plan measurement {index}")
        samples[compiled].append(elapsed / 20000)
    before, after = map(median, samples)
    print(f"320,000 checked variable bindings: {before:.1f} → {after:.1f} ns/op ({after/before-1:+.2%})")


def native(path, candidate, cpu, base=BASE, *, lto=None, rounds=32):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    width = 2 * rounds
    if len(rows) != width * len(compare_native.CASES):
        raise ValueError("incomplete ordinary execution comparison")
    revisions = [base, candidate]
    print(f"{base[:7]} → {candidate[:7]}, CPU {cpu}" + (f", {lto} LTO" if lto else ""))
    total = 0
    for group, (case, mode, count) in enumerate(compare_native.CASES):
        samples = [[], []]
        for index, row in enumerate(rows[group*width:(group+1)*width]):
            trial, order = divmod(index, 2)
            rev = (trial + order) % 2
            elapsed = int(row["elapsed_ns"])
            if ((row["case"], row["mode"], int(row["iterations"])) != (case, mode, count)
                    or row["revision"] != revisions[rev] or int(row["round"]) != trial+1
                    or row["cpu"] != str(cpu) or row.get("lto") != lto or elapsed <= 0):
                raise ValueError(f"invalid native measurement {group}:{index}")
            samples[rev].append(elapsed/count)
            total += count
        before, after = map(median, samples)
        wins = sum(b < a for a, b in zip(*samples))
        paired = median(b / a for a, b in zip(*samples))
        print(f"{case} {mode}: {before:.1f} → {after:.1f} ns/op ({after/before-1:+.2%}), "
              f"median paired change {paired-1:+.2%}, faster in {wins}/{rounds} pairs")
    print(f"{total:,} checked native operations")


def grid(path, columns, expected):
    with path.open(newline="") as stream:
        groups = [tuple(row[key] for key in columns) for row in csv.DictReader(stream)]
    if len(set(groups)) != len(groups) or set(groups) != expected:
        raise ValueError(f"missing, duplicate or unexpected measurements in {path}")


def verify(folder):
    plans(folder / "plans.csv")
    native(folder / "native.csv", HARDENED, 31)
    native(folder / "repeat.csv", HARDENED, 15)
    native(folder / "optimized.csv", OPTIMIZED, 15)
    native(folder / "replication.csv", OPTIMIZED, 28)
    grid(folder / "engines.csv", ("case", "engine", "round"),
         {(case, mode, str(i)) for case in engines.CASES for mode in engines.modes(case) for i in range(1, 6)})
    cohorts = ("10", "100")
    rounds = ("1", "2", "3")
    grid(folder / "postgres.csv", ("authors", "pool", "clients", "mode", "round"),
         {(n, "4", c, mode, i) for n in cohorts for c in ("0", "16") for mode in postgres.MODES for i in rounds})
    grid(folder / "pipelines.csv", ("authors", "pool", "engine", "strategy", "round"),
         {(n, "4", e, s, i) for n in cohorts for e, s in pipelines.CASES for i in rounds})
    engines.report(folder / "engines.csv")
    for name, cases, modes in (("http", {"hello", "repeated", "unique", "work"}, run.FOUR),
                               ("hello", {"hello"}, run.FOUR),
                               ("workers", {"io", "io-one"}, run.WITH_WORKERS)):
        data = report.load(folder / f"{name}.csv")
        if set(data) != cases or any(set(group) != set(modes) for group in data.values()):
            raise ValueError(f"incomplete {name} comparison")
        samples = [runs for group in data.values() for runs in group.values()]
        if any(len(runs) != 3 for runs in samples):
            raise ValueError(f"missing {name} rounds")
        print(f"{name}: {sum(r['requests'] for runs in samples for r in runs):,} checked requests")
        for case, group in data.items():
            for mode, runs in group.items():
                print(case, mode, round(median(r["rps"] for r in runs)), "req/s",
                      round(median(r["p95_ns"] for r in runs)/1e6, 3), "ms p95")
    postgres.report(folder / "postgres.csv")
    pipelines.report(folder / "pipelines.csv")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plans", type=Path, help="collect just the variable binding comparison")
    parser.add_argument("--cpu", type=int, default=13)
    parser.add_argument("--report", type=Path, default=run.HERE / "roadmap")
    args = parser.parse_args()
    if args.plans:
        collect_plans(args.plans, args.cpu)
    else:
        verify(args.report)
