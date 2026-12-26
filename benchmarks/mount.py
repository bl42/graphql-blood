"""Measure the configured HTTP mount or verify the archived samples offline."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import random
from statistics import median
import subprocess as sp
import tempfile

import compare_native
import run

REVISIONS = {"old": "a2ba639f704e53d95683f0c7b7760e91d976f6a6",
             "new": "293b2262b3484e16b486ad2e337acab8e5647f90"}
CASES = {"configured": (0, 0), "blood-loader": (100, 10)}
VARIANTS = [f"{rev}-{kind}" for rev in REVISIONS for kind in ("typed", "scoped", "bound")]
FIELDS = "workload,trial,name,requests,elapsed,warm,cpu_ns".split(",")


def schedule():
    rng = random.Random(9280)
    for mode in CASES:
        for trial in range(0, 12, 2):
            order = VARIANTS.copy()
            rng.shuffle(order)
            for name in order:
                yield mode, trial, name
            for name in reversed(order):
                yield mode, trial + 1, name


def report(path):
    groups = {(mode, name): [] for mode in CASES for name in VARIANTS}
    timed = warmups = 0
    with path.open() as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != FIELDS:
            raise ValueError("unexpected mount archive fields")
        for key, row in zip(schedule(), reader, strict=True):
            mode, trial, name = key
            if (row["workload"], int(row["trial"]), row["name"]) != key or None in row:
                raise ValueError(("wrong sample", key, row))
            n, elapsed, warm, cpu = (int(row[k]) for k in FIELDS[3:])
            if min(n, warm) < 16 or elapsed < 550_000_000 or cpu <= 0:
                raise ValueError(("invalid counters", key, row))
            timed += n
            warmups += warm
            groups[mode, name].append((cpu / (n + warm) / 1000, n * 1e9 / elapsed))
    print(f"{timed:,} timed requests, {warmups:,} warmups")
    for mode in CASES:
        for name in VARIANTS:
            cpu, rate = zip(*groups[mode, name])
            print(mode, name, f"{median(cpu):.4f} µs CPU/request, {median(rate):,.0f} requests/s")
        old, new = (median(t for t, _ in groups[mode, name]) for name in ("old-typed", "new-bound"))
        print(mode, f"CPU change: {new / old - 1:+.1%}")


def build(work):
    # Reuse the exact resolver definitions from the measured revision for all six builds.
    fixture = work / "fixture"
    fixture.mkdir()
    def source(file):
        return sp.check_output(["git", "show", f"{REVISIONS['new']}:benchmarks/native/{file}"],
                               cwd=run.ROOT, text=True)
    (fixture / "package.blood").write_text(source("package.blood"))
    src = source("main.blood")
    resolvers = src[:src.index("priv struct Read {")] + src[src.index("@derive(graphql.Api)"):src.index("priv layer Workers(")]
    host = (run.HERE / "mount.blood").read_text()
    for name in VARIANTS:
        revision, kind = name.split("-")
        main = host
        if kind != "bound":
            main = host[:host.index("    provide { http.Exchange.FromApp")] + """    http.serve_with(port, http.ServeOptions {tick_ms:.Some(100)}, |_ms: u64| -> http.TickAction {
        .Continue
    })?
}

""" + host[host.index("pub fn main()"):]
        if kind == "typed":
            main = main.replace("Execution.Scoped", "Execution.Typed")
        (fixture / "main.blood").write_text(resolvers + "\n" + main)
        compare_native.build(REVISIONS[revision], work / name, fixture)
    sp.run(["go", "build", "-o", work / "client", run.HERE / "client.go"], check=True)


def cpu_ns(server):
    return sum(int(p.read_text().split()[0]) for p in Path(f"/proc/{server.pid}/task").glob("*/schedstat"))


def measure(work, output, cpu, clients):
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(FIELDS)
    for mode, (size, distinct) in CASES.items():
        body, expected = run.messages(size, distinct)
        (work / "expected").write_bytes(expected)
        args = cpu, mode, size, distinct, 0
        for name in VARIANTS:
            run.preflight(work / name, *args, body, expected)
        with ExitStack() as stack:
            servers = {}
            for name in VARIANTS:
                server, port = run.start(work / name, *args, None)
                stack.callback(run.stop, server)
                servers[name] = server, port
            for case, trial, name in schedule():
                if case != mode:
                    continue
                server, port = servers[name]
                before = cpu_ns(server)
                result = sp.check_output([
                    "taskset", "-c", clients, work / "client", "-url", f"http://127.0.0.1:{port}/graphql",
                    "-body", body, "-expected", work / "expected", "-clients", "16", "-dedicated",
                    "-count-warm", "-warm", "150ms", "-duration", "550ms",
                ], text=True, timeout=30)
                n, elapsed, *_, warm = map(int, result.split(","))
                writer.writerow([mode, trial, name, n, elapsed, warm, cpu_ns(server) - before])
                output.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, default=28)
    parser.add_argument("--load-cpus", default="20-23")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--report", type=Path)
    action.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.out:
        with tempfile.TemporaryDirectory() as tmp, args.out.open("x", newline="") as output:
            build(Path(tmp))
            measure(Path(tmp), output, args.cpu, args.load_cpus)
    report(args.report or args.out)
