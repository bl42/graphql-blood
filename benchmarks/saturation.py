"""Linux loopback: one 5 ms wait per validated GraphQL request."""
import argparse
import csv
import os
from pathlib import Path
from statistics import median
import subprocess as sp
import tempfile
import time

import run

CORES = (1, 4, 8, 16)
CLIENTS = (16, 64, 256, 1024, 10000)
MODES = ("workers", "juniper", "juniper-mt", "async-graphql", "async-graphql-mt")
MATCHED = ("workers", "juniper-mt", "shards", "async-graphql-mt")
TYPED = ("typed-shards", "shards", "async-graphql-mt", "juniper-mt")
HEADER = ("engine,cores,clients,round,requests,elapsed_ns,p50_ns,p95_ns,dials,driver_cpu_ns,"
          "p99_ns,warmups,wall_ns,server_cpu_ns,peak_kib,voluntary,involuntary,threads")


def counters(pid):
    root = Path(f"/proc/{pid}")
    stat = (root / "stat").read_text().split()
    cpu = (int(stat[13]) + int(stat[14])) * 10**9 // os.sysconf("SC_CLK_TCK")
    status = dict(line.split(":", 1) for line in (root / "status").read_text().splitlines())
    switches = [0, 0]
    for thread in (root / "task").iterdir():
        for line in (thread / "status").read_text().splitlines():
            if "ctxt_switches:" in line:
                switches[int(line.startswith("non"))] += int(line.split()[1])
    return cpu, int(status["VmHWM"].split()[0]), *switches, int(status["Threads"])


def measure(work, engine, cores, clients, trial, dedicated=False, duration=1):
    os.environ["BENCH_SHARDS"] = str(cores)
    os.environ.pop("BENCH_TOKIO_THREADS", None)
    if engine.endswith("-mt"):
        os.environ["BENCH_TOKIO_THREADS"] = str(cores)
    mode = engine.removesuffix("-mt")
    cpu = f"0-{cores-1}"
    body, expected = run.messages(1, 1)
    if clients == CLIENTS[0] or (duration > 1 and clients == 1024):
        run.preflight(work, cpu, mode, 1, 1, 5000, body, expected, True)
    (work / "expected").write_bytes(expected)
    server, port = run.start(work, cpu, mode, 1, 1, 5000, False, True)
    try:
        if engine in ("shards","typed-shards"):
            listeners = sum(line.split()[1] == f"0100007F:{port:04X}" and line.split()[3] == "0A"
                            for line in Path("/proc/net/tcp").read_text().splitlines()[1:])
            if listeners != cores:
                raise RuntimeError(f"expected {cores} shard listeners, found {listeners}")
        before = counters(server.pid)
        start = time.monotonic_ns()
        row = sp.check_output(["taskset", "-c", "24-31", "./client", "-tail",
                               *(["-dedicated"] if dedicated else []),
                               "-url", f"http://127.0.0.1:{port}/graphql", "-expected", "expected",
                               "-body", body, "-clients", str(clients), "-warm", "300ms",
                               "-duration", f"{duration}s"], cwd=work, text=True, timeout=75)
        wall = time.monotonic_ns() - start
        cpu_ns, rss, voluntary, forced, threads = counters(server.pid)
        return (engine, cores, clients, trial, *map(int, row.split(",")), wall,
                cpu_ns-before[0], rss, voluntary-before[2], forced-before[3], threads)
    finally:
        run.stop(server)


def report(path, modes, rounds, cores=CORES, clients=CLIENTS, duration=1):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    expected = {(m, c, n, t) for m in modes for c in cores for n in clients for t in range(rounds)}
    groups = {}
    for row in rows:
        m = row.pop("engine")
        r = {k: int(v) for k, v in row.items()}
        key = m, r["cores"], r["clients"]
        expected.remove((*key, r["round"]))
        # Guard against measuring the default single-thread runtime by mistake.
        if m.endswith("-mt") and r["threads"] < r["cores"] + 1:
            raise ValueError(("missing runtime workers", m, row))
        if m in ("shards","typed-shards") and r["threads"] < r["cores"]:
            raise ValueError(("missing shard threads", row))
        if m in ("juniper", "async-graphql", "reactor") and r["threads"] != 1:
            raise ValueError(("unexpected background threads", m, row))
        if (min(r.values()) < 0 or r["requests"] < r["clients"] or r["elapsed_ns"] < duration*10**9
                or (modes in (MATCHED,TYPED) and (r["dials"] or r["warmups"] < r["clients"]))
                or not 0 < r["p50_ns"] <= r["p95_ns"] <= r["p99_ns"] <= r["elapsed_ns"] <= r["wall_ns"]
                or min(r["server_cpu_ns"], r["peak_kib"], r["threads"]) <= 0):
            raise ValueError(row)
        groups.setdefault(key, []).append((r["requests"]*1e9/r["elapsed_ns"], r["p99_ns"]/1e6,
            r["server_cpu_ns"]/r["wall_ns"], r["peak_kib"]/1024,
            (r["voluntary"]+r["involuntary"])/(r["requests"]+r["warmups"])))
    if expected:
        raise ValueError(f"{len(expected)} missing samples")
    print("engine cores clients req/s p99_ms CPUs peak_MiB switches/request")
    for key, group in sorted(groups.items()):
        print(*key, *(round(median(col), 3) for col in zip(*group)))
    print(sum(int(r["requests"]) for r in rows), "checked timed requests")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--blood-only", action="store_true")
    p.add_argument("--reactor", action="store_true")
    p.add_argument("--shards", action="store_true")
    p.add_argument("--matched", action="store_true", help="compare workers, shards and multithreaded Tokio with prewarmed connections")
    p.add_argument("--sustained", action="store_true", help="repeat the highest two matched loads for five seconds on 16 cores")
    p.add_argument("--typed", action="store_true", help="compare typed and manual shards with both Tokio servers on 16 cores")
    p.add_argument("--collect", action="store_true")
    p.add_argument("--resume", action="store_true", help="continue a partial collection with the same builds")
    p.add_argument("--built", type=Path)
    p.add_argument("--rounds", type=int, default=3)
    args = p.parse_args()
    modes = ("reactor",) if args.reactor else MODES[:1] if args.blood_only else MODES
    if args.shards:
        modes = ("shards",)
    if args.matched or args.sustained:
        modes = MATCHED
    if args.typed:
        modes = TYPED
    cores, clients, duration = ((16,), (1024,10000), 5) if args.sustained or args.typed else (CORES, CLIENTS, 1)
    if args.collect:
        os.environ["BENCH_SATURATION"] = "1"
        completed = set()
        if args.resume:
            with args.file.open() as existing:
                for row in csv.DictReader(existing):
                    completed.add((row["engine"], int(row["cores"]), int(row["clients"]), int(row["round"])))
        with tempfile.TemporaryDirectory() as folder, args.file.open("a" if args.resume else "x") as output:
            work = args.built or Path(folder)
            if not args.built:
                run.build(work, [mode.removesuffix("-mt") for mode in modes])
            writer = csv.writer(output, lineterminator="\n")
            if not args.resume:
                writer.writerow(HEADER.split(","))
            for trial in range(args.rounds):
                for c in cores:
                    for n in clients:
                        for mode in (modes if trial % 2 == 0 else reversed(modes)):
                            if (mode, c, n, trial) in completed:
                                continue
                            print(mode, c, n, trial, flush=True)
                            for attempt in range(3):
                                try:
                                    sample = measure(work, mode, c, n, trial, modes in (MATCHED,TYPED), duration)
                                    break
                                except (sp.CalledProcessError, sp.TimeoutExpired) as err:
                                    with args.file.with_suffix(".failures").open("a") as failures:
                                        print(mode, c, n, trial, attempt, type(err).__name__, file=failures)
                                    if attempt == 2:
                                        raise
                            writer.writerow(sample)
                            output.flush()
    report(args.file, modes, args.rounds, cores, clients, duration)
