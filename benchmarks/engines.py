"""Time query text through encoded JSON in process, including request-local loaders."""
import argparse
import csv
import json
import os
from pathlib import Path
import random
from statistics import median
import subprocess as sp
import tempfile

from run import FOUR, SEED, build, command, messages

ENGINES = ["blood", "graphql-js", "apollo", "juniper", "async-graphql"]
# posts, distinct authors, simulated microseconds, warmup and timed iterations
CASES = {
    "hello": (0, 0, 0, 5000, 10000),
    "titles": (100, 10, 0, 1500, 2000),
    "repeated": (100, 10, 0, 500, 600),
    "unique": (100, 100, 0, 500, 600),
    "work": (100, 10, 25, 50, 100),
    "io": (100, 10, 5000, 10, 40),
}
FIELDS = "case,engine,round,fetches,keys,iterations,elapsed_ns".split(",")


def fixture(case):
    size, distinct, *_ = CASES[case]
    if case == "titles":
        posts = [{"title": f"Post {i}"} for i in range(size)]
        return "{posts{title}}", json.dumps({"data": {"posts": posts}}, separators=(",", ":"))
    body, expected = messages(size, distinct)
    return json.loads(body)["query"], expected.decode()


def modes(case):
    if case in ("hello", "titles"):
        return ENGINES.copy()
    return ENGINES + [m + "-loader" for m in ENGINES]


def measure(work, args, case, mode, writer):
    size, distinct, cost, warm, count = CASES[case]
    query, expected = fixture(case)
    reads = [] if case in ("hello", "titles") else (
        [distinct] if mode.endswith("-loader") else [1] * size)

    def run(trace, counts):
        cmd, env = command(args.cpu, mode, size, distinct, cost, trace, "engine", case == "io")
        output = sp.check_output([*cmd, query, *map(str, counts)], cwd=work,
                                 env=env, text=True, timeout=120).splitlines()
        response = output.pop()
        if response != expected:
            raise ValueError((case, mode, "incorrect response", response[:250]))
        return list(map(int, output))

    # Each executable performs one reference operation before its timed loops.
    events = run(True, [1])
    if events[:-1] != ([0] + reads) * 2:
        raise ValueError((case, mode, "incorrect author reads", events))
    if args.check:
        return
    samples = run(False, [warm] + [count] * args.rounds)
    if len(samples) != args.rounds + 1 or min(samples) <= 0:
        raise ValueError((case, mode, "unexpected samples", samples))
    for i, elapsed in enumerate(samples[1:], 1):
        writer.writerow([case, mode, i, len(reads), sum(reads), count, elapsed])
    print(f"{case:9} {mode:21} {median(samples[1:])/count/1000:10.2f} us/op", flush=True)


def report(path):
    data = {}
    total = 0
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != FIELDS:
            raise ValueError("invalid columns")
        for row in reader:
            case, mode = row["case"], row["engine"]
            size, distinct, _, _, count = CASES[case]
            calls = (0, 0) if case in ("hello", "titles") else (
                (1, distinct) if mode.endswith("-loader") else (size, size))
            times = data.setdefault(case, {}).setdefault(mode, [])
            if (tuple(int(row[k]) for k in ("fetches", "keys")) != calls or
                    int(row["round"]) != len(times) + 1 or int(row["iterations"]) != count or
                    int(row["elapsed_ns"]) <= 0):
                raise ValueError(f"invalid sample on line {reader.line_num}")
            times.append(int(row["elapsed_ns"]) / count / 1000)
            total += count
    if len({len(times) for group in data.values() for times in group.values()}) != 1:
        raise ValueError("empty or incomplete rounds")
    print(f"{total:,} checked operations; median microseconds per operation")
    print("| Case | " + " | ".join(ENGINES) + " |")
    print("|---|" + "---:|" * len(ENGINES))
    for case, group in data.items():
        if set(group) != set(modes(case)):
            raise ValueError(f"incomplete comparison: {case}")
        for suffix in ("", "-loader"):
            if ENGINES[0] + suffix in group:
                cells = [f"{median(group[m + suffix]):,.2f}" for m in ENGINES]
                print(f"| {case}{suffix} | " + " | ".join(cells) + " |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, default=13)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--out", type=Path, default=Path("engine.csv"))
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.report:
        return report(args.report)
    if args.rounds < 1 or args.cpu not in os.sched_getaffinity(0):
        parser.error("choose positive rounds and an available CPU")
    rng = random.Random(SEED)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(work, FOUR, http=False)
        with open(os.devnull if args.check else args.out, "w" if args.check else "x", newline="") as out:
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow(FIELDS)
            for case in args.cases:
                order = modes(case)
                rng.shuffle(order)
                for mode in order:
                    measure(work, args, case, mode, writer)
                    out.flush()
                print(case, "responses and reads verified", flush=True)
    if not args.check:
        report(args.out)


if __name__ == "__main__":
    main()
