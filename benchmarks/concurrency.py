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
