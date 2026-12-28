"""Verify the concurrency archives offline or reproduce the readiness experiment."""
import argparse
import csv
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess as sp
import tempfile

import postgres
import roadmap
import run
import saturation

HERE = Path(__file__).resolve().parent
BASE = "648f8144839f8d248dfe434b70a4680ce76c8b4f"
REACTOR = "54d0037550416a4d49d9ca67c5295eeda775d2aa"
BEFORE_TYPED = "a5cd767a105e3dae32d8fdd82da564825a599dde"
TYPED = "1e5bcfa5139fcfa89064845b467200a5854d6f37"
BEFORE_CONFIGURED = "e1df7e9aff82e3b64d5e87894e870b4cf29a0325"
CONFIGURED = "7a75a0136f7cfec2e7b6e0cc4ff97d945fbae121"
WAKE = "c191ca7f9053ccc0c887b66a6efd8670e034c141"
ADMISSION = "a0fe148f2926e8eb396e310b7dcb860f34780bc9"
LINKED = "1e61649fc7129064477d225e5d375ae19742d09d"
BEFORE_LINK = "80194f24b4ac032c654390200e496ee66f9bd954"
VERIFIED = "340891bb2c38157f671c088724a81bbb8dc4ab4f"
SINGLE_ROOT = "aad553402a21026976fd94de9774a263cb491583"
POOL_SHUTDOWN = "34507c7cfa70bed1f8e6bf5cbd34356a401be586"
BEFORE_EVENTS = "450933e5f259d4a90ac4d75b74cb899e21ba0a79"
EVENTS = "377cd4dae653d5c8171d98c9a67ef2600e9c9818"
BEFORE_STREAMS = "d57423e1b39a63efec4f294c030391043dbbb924"
STREAM_SNAPSHOT = "e0156d1be0c2c758a40d8fd56d5d8a8d39b592fa"
STREAM_REPEAT = "c682030064e6e97321a909b12c05866e8fc1ab98"
AUDIT = "4788fb99afb8b39bdf22e8c32442c78fd1cc1f82"
AUDIT_REPEAT = "6bae79fc4afa4307b780b8a5335091dc50d96be6"
ISOLATED = "6c1e3aa80c883c5a2831937101c4a35b9b096a63"


def collect(path, cpu):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        fixture = work / "fixture"
        fixture.mkdir()
        shutil.copyfile(HERE / "readiness.blood", fixture / "main.blood")
        shutil.copyfile(HERE / "native/package.blood", fixture / "package.blood")
        run.build_native(work, fixture=fixture)
        with path.open("x") as out:
            sp.run(["taskset", "-c", str(cpu), "./server"], cwd=work, stdout=out, check=True)


def readiness(path):
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 200:
        raise ValueError("expected 100 readiness pairs")
    times = [[], []]
    for i, row in enumerate(rows):
        trial = i // 2 + 1
        ready = (trial + i % 2) % 2
        elapsed = int(row["elapsed_ns"])
        if (int(row["round"]) != trial or row["ready"] != ("false", "true")[ready]
                or elapsed < 10_000_000):
            raise ValueError(row)
        times[ready].append(elapsed / 1e6)
    for label, samples in zip(("ordered", "ready"), times):
        print(f"{label}: median {median(samples):.3f} ms, p99 {sorted(samples)[98]:.3f} ms")
    print("Ready faster in", sum(b < a for a, b in zip(*times)), "of 100 pairs")


def smoke():
    """Check the release fixtures on a small runner without a saturation threshold."""
    cpus = sorted(os.sched_getaffinity(0))[:2]
    affinity = ",".join(map(str, cpus))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        os.environ.update(BENCH_SHARDS=str(len(cpus)), BENCH_SATURATION="1")
        run.build_native(work)
        body, expected = run.messages(1, 1)
        for mode in ("workers", "reactor", "shards", "typed-shards"):
            run.preflight(work, affinity, mode, 1, 1, 5000, body, expected, True)
            print(mode, "two requests, one backend read each")
        output = work / "ready.csv"
        collect(output, cpus[0])
        readiness(output)


def verify():
    readiness(HERE / "readiness-final.csv")
    readiness(HERE / "readiness.csv")
    for cpu in (28, 15):
        roadmap.native(HERE / f"ordinary-{cpu}.csv", REACTOR, cpu, BASE)
        roadmap.native(HERE / f"ordinary-full-{cpu}.csv", REACTOR, cpu, BASE, lto="full")
    roadmap.native(HERE / "typed-release-28.csv", TYPED, 28, BEFORE_TYPED)
    roadmap.native(HERE / "typed-full-28.csv", TYPED, 28, BEFORE_TYPED, lto="full")
    roadmap.native(HERE / "configured-release-28.csv", CONFIGURED, 28, BEFORE_CONFIGURED)
    roadmap.native(HERE / "configured-full-29.csv", CONFIGURED, 29, BEFORE_CONFIGURED, lto="full")
    roadmap.native(HERE / "wake-release-28.csv", WAKE, 28, BEFORE_CONFIGURED)
    roadmap.native(HERE / "wake-full-29.csv", WAKE, 29, BEFORE_CONFIGURED, lto="full")
    roadmap.native(HERE / "admission-release-28.csv", ADMISSION, 28, BEFORE_CONFIGURED)
    roadmap.native(HERE / "admission-full-30.csv", ADMISSION, 30, BEFORE_CONFIGURED, lto="full")
    roadmap.native(HERE / "linked-release-28.csv", LINKED, 28, BEFORE_CONFIGURED)
    roadmap.native(HERE / "linked-full-30.csv", LINKED, 30, BEFORE_CONFIGURED, lto="full")
    for name, candidate, release, full in (
        ("gb19-core", VERIFIED, 31, 29),
        ("gb23-prelink", BEFORE_LINK, 28, 30),
        ("gb23-core", VERIFIED, 28, 30),
        ("gb23-root", SINGLE_ROOT, 28, 30),
        ("gb23-repeat", SINGLE_ROOT, 29, 31),
        ("gb23-serial", POOL_SHUTDOWN, 30, 30),
    ):
        print(name)
        folder = HERE / "blood-023"
        roadmap.native(folder / f"{name}-release.csv", candidate, release, BEFORE_CONFIGURED)
        roadmap.native(folder / f"{name}-full.csv", candidate, full, BEFORE_CONFIGURED, lto="full")
    for prefix, cpu in (("events", 22), ("events-repeat", 28)):
        roadmap.native(HERE / f"{prefix}-release.csv", EVENTS, cpu, BEFORE_EVENTS)
        roadmap.native(HERE / f"{prefix}-full.csv", EVENTS, cpu, BEFORE_EVENTS, lto="full")
    roadmap.native(HERE / "stream-ordinary.csv", STREAM_SNAPSHOT, 31, BEFORE_STREAMS, rounds=16)
    roadmap.native(HERE / "stream-ordinary-repeat.csv", STREAM_REPEAT, 29, BEFORE_STREAMS, rounds=16)
    roadmap.native(HERE / "stream-ordinary-full.csv", STREAM_REPEAT, 29, BEFORE_STREAMS, rounds=16, lto="full")
    roadmap.native(HERE / "stream-ordinary-audit.csv", AUDIT, 29, BEFORE_STREAMS, rounds=16)
    roadmap.native(HERE / "stream-ordinary-audit-full.csv", AUDIT, 29, BEFORE_STREAMS, rounds=16, lto="full")
    roadmap.native(HERE / "stream-ordinary-repeat-audit.csv", AUDIT_REPEAT, 31, BEFORE_STREAMS, rounds=16)
    roadmap.native(HERE / "stream-ordinary-isolated.csv", ISOLATED, 29, BEFORE_STREAMS, rounds=16)
    roadmap.native(HERE / "stream-ordinary-isolated-full.csv", ISOLATED, 29, BEFORE_STREAMS, rounds=16, lto="full")
    roadmap.native(HERE / "stream-ordinary-isolated-repeat.csv", ISOLATED, 26, BEFORE_STREAMS, rounds=32)
    roadmap.native(HERE / "stream-ordinary-ready.csv", "b5b1a7ad821cbcaeb30cbaa1d93812ff954036e1", 10,
                   "9fed6f5557abf9a8fb0ec92ac3ad8c4800b5c1d6", rounds=16)
    verify_blood_025()
    modes = ("worker", "reactor", "reactor", "worker", "worker", "reactor")
    roadmap.grid(HERE / "stream-transports.csv", ("series", "run", "mode"),
                 {(s, str(i), mode) for s in ("earlier", "final") for i, mode in enumerate(modes, 1)})
    roadmap.grid(HERE / "stream-nested.csv", ("run", "mode", "nested_payloads_per_query"),
                 {(str(i), mode, "7") for i, mode in enumerate((*modes, "mixed"), 1)})
    for filename in ("stream-comparison.csv", "stream-comparison-repeat.csv", "stream-comparison-final.csv"):
        stream_comparison(HERE / filename)
    stream_scaling()
    for name in ("postgres-reactor", "postgres-wake"):
        path = HERE / f"{name}.csv"
        roadmap.grid(path, ("authors", "pool", "clients", "mode", "round"),
                     {("10", "4", c, mode, str(i)) for c in ("1", "16", "64")
                      for mode in [*postgres.MODES, postgres.REACTOR] for i in range(1, 4)})
        postgres.report(path)
    for name in ("postgres-sockets", "postgres-admission", "postgres-before-events", "postgres-events"):
        path = HERE / f"{name}.csv"
        roadmap.grid(path, ("authors", "pool", "clients", "mode", "round"),
                     {(a, "4", c, mode, str(i)) for a in ("10", "100") for c in ("1", "16", "64")
                      for mode in postgres.PROVIDERS for i in range(1, 4)})
        postgres.report(path)
    for name, modes, rounds in (("base", ("workers",), 1), ("final", saturation.MODES, 3),
                                ("reactor", ("reactor",), 3), ("shards", ("shards",), 3),
                                ("matched", saturation.MATCHED, 3)):
        print(name)
        saturation.report(HERE / f"saturation-{name}.csv", modes, rounds)
    print("sustained")
    saturation.report(HERE / "saturation-sustained.csv", saturation.MATCHED, 3, (16,), (1024, 10000), 5)
    print("typed")
    saturation.report(HERE / "saturation-typed.csv", saturation.TYPED, 3, (16,), (1024, 10000), 5)


def verify_blood_025():
    folder = HERE / "blood-025"
    stream_comparison(folder / "stream-comparison.csv")
    for name in ("native.csv", "native-repeat.csv"):
        roadmap.native(folder / name, "5dcc7acf03cd45dae40c1e9031edcf54a526a5e5", 6,
                       "a74e58d3a7beb229db4288288a45fbe32f64ab5d", rounds=24)
    verify_allocations(folder / "allocations.csv", ("base", "candidate"))
    verify_websocket(folder / "websocket.csv", ("0.0.23", "0.0.25"), 6)
    pairs = {(v, str(i)) for v in ("0.0.23", "0.0.25") for i in range(1, 7)}
    for suffix, short, long in (("", "4000", "32"), ("-repeat", "12000", "96")):
        path = folder / f"streams{suffix}.csv"
        cases = (("sse", "1", "2", short), ("multipart", "1", "", short),
                 ("sse", "1", "4096", long), ("sse", "8", "4096", long))
        roadmap.grid(path, ("server", "round", "clients", "transport", "shards", "events", "operations"),
                     {(*pair, "4", *case) for pair in pairs for case in cases})
        with path.open(newline="") as stream:
            for row in csv.DictReader(stream):
                if (not 0 < float(row["p50_ms"]) <= float(row["p95_ms"]) <= float(row["p99_ms"])
                        or not float(row["ops_s"]) > 0 or int(row["peak_kib"]) <= 0):
                    raise ValueError(f"invalid streaming result: {row}")
        path = folder / f"postgres{suffix}.csv"
        roadmap.grid(path, ("version", "round", "clients", "pool", "authors", "mode"),
                     {(*pair, "64", "4", "10", postgres.SOCKETS) for pair in pairs})
        with path.open(newline="") as stream:
            for row in csv.DictReader(stream):
                total = int(row["requests"]) + int(row["warmup"])
                postgres.check_reads(row["mode"], total, 10, int(row["post_calls"]), int(row["post_rows"]),
                                     int(row["author_calls"]), int(row["author_rows"]))
                if (int(row["resets"]) != 2 * total or int(row["requests"]) <= 0
                        or int(row["elapsed_ns"]) <= 0 or int(row["rss_kib"]) <= 0
                        or not 0 < int(row["p50_ns"]) <= int(row["p95_ns"]) <= int(row["p99_ns"])):
                    raise ValueError(f"invalid PostgreSQL result: {row}")


def verify_allocations(allocations, versions):
    roadmap.grid(allocations, ("version", "request"),
                 {(v, str(i)) for v in versions for i in range(1, 33)})
    with allocations.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    for version in versions:
        profiles = {tuple(int(r[k]) for k in ("first_allocs", "first_bytes", "second_allocs", "second_bytes"))
                    for r in rows if r["version"] == version}
        if len(profiles) != 1 or min(next(iter(profiles))) <= 0:
            raise ValueError(f"inconsistent SSE allocation profile: {version}")
        print("SSE pull allocations and bytes", version, *profiles.pop())


def verify_websocket(websocket, versions, rounds):
    roadmap.grid(websocket, ("version", "round"),
                 {(v, str(i)) for v in versions for i in range(1, rounds + 1)})
    with websocket.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    for v in versions:
        group = [r for r in rows if r["version"] == v]
        for metric in ("ping_ms", "events_s", "nested_s", "peak_kib"):
            values = [float(r[metric]) for r in group]
            if not all(n > 0 for n in values):
                raise ValueError(f"invalid WebSocket measurement: {metric}")
            print("WebSocket", v, metric, median(values))


def stream_scaling():
    verify_allocations(HERE / "stream-allocations.csv", ("base", "ready"))
    verify_websocket(HERE / "stream-websocket.csv", ("base", "ready"), 4)
    stages = HERE / "stream-stages.csv"
    comparisons = (HERE / "stream-scaling.csv", HERE / "blood-025/stream-scaling.csv")
    columns = ("transport", "server", "round", "clients", "operations")
    roadmap.grid(stages, columns, {("sse", name, str(i), "4", "4000")
                                  for name in ("base", "schema", "plans", "frames", "wake") for i in range(1, 5)})
    cases = (("default", "2", "4000"), ("fresh", "2", "4000"), ("default", "4096", "32"))
    engines = ("blood", "baseline", "async-graphql", "juniper", "graphql-js")
    for comparison in comparisons:
        roadmap.grid(comparison, ("cpus", "connections", "events", *columns),
                     {(cpus, connections, events, "sse", engine, str(i), "4", count)
                      for cpus in ("0", "0-7") for connections, events, count in cases
                      for engine in (engines if cpus == "0" else (*engines, "single")) for i in range(1, 5)})
    for path in (stages, *comparisons):
        print(path.relative_to(HERE))
        groups = {}
        with path.open(newline="") as stream:
            for row in csv.DictReader(stream):
                if (not 0 < float(row["p50_ms"]) <= float(row["p95_ms"]) <= float(row["p99_ms"])
                        or not float(row["ops_s"]) > 0 or int(row["peak_kib"]) <= 0):
                    raise ValueError(f"invalid streaming result: {row}")
                if path in comparisons:
                    reuse = row["connections"] == "default" and row["server"] in ("async-graphql", "juniper", "graphql-js")
                    if int(row["reused"]) != (int(row["operations"]) if reuse else 0):
                        raise ValueError(f"unexpected connection reuse: {row}")
                key = tuple(row.get(k, "") for k in ("cpus", "connections", "events", "server"))
                groups.setdefault(key, []).append(float(row["ops_s"]))
        for key, samples in groups.items():
            rate = median(samples)
            print(*key, f"{rate*4096:,.0f} events/s" if key[2] == "4096" else f"{rate:,.0f} subscriptions/s")


def stream_comparison(comparison):
    print(comparison)
    workloads = {"sse": ("blood", "async-graphql", "juniper", "graphql-js"), "multipart": ("blood", "apollo")}
    roadmap.grid(comparison, ("transport", "server", "round", "clients", "operations"),
                 {(transport, server, str(i), "4", "2000") for transport, servers in workloads.items()
                  for server in servers for i in range(1, 5)})
    with comparison.open(newline="") as stream:
        samples = list(csv.DictReader(stream))
    for row in samples:
        if (not 0 < float(row["p50_ms"]) <= float(row["p95_ms"]) <= float(row["p99_ms"])
                or float(row["ops_s"]) <= 0 or int(row["peak_kib"]) <= 0):
            raise ValueError(f"invalid streaming result: {row}")
    for transport, servers in workloads.items():
        for server in servers:
            group = [r for r in samples if r["server"] == server and r["transport"] == transport]
            print(transport, server, *(f"{median(float(r[k]) for r in group):.3f}"
                                       for k in ("ops_s", "p50_ms", "p95_ms", "p99_ms", "peak_kib")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect-readiness", type=Path)
    parser.add_argument("--smoke", action="store_true", help="build and exercise native listener and readiness fixtures")
    parser.add_argument("--cpu", type=int, default=28)
    args = parser.parse_args()
    if args.smoke:
        smoke()
    elif args.collect_readiness:
        collect(args.collect_readiness, args.cpu)
        readiness(args.collect_readiness)
    else:
        verify()
