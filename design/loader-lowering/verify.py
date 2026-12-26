"""Check the complete run matrix without rebuilding Blood."""
import csv
from statistics import median

from run import CASES, HERE


def verify(path, cpu, check_singleton=False):
    with path.open(newline="") as stream:
        rows = iter(csv.DictReader(stream))
        total = 0
        for name in ("builtin", "custom"):
            for posts, distinct, count in CASES:
                times = {"direct": [], "grouped": []}
                allocations = {"direct": set(), "grouped": set()}
                for trial in range(12):
                    for mode in (list(times) if trial % 2 == 0 else list(reversed(times))):
                        row = next(rows, None)
                        if not row or (row["loader"], row["mode"]) != (name, mode):
                            raise ValueError((path, name, posts, distinct, trial, mode))
                        values = tuple(int(row[k]) for k in ("posts", "distinct", "cpu", "round", "iterations"))
                        elapsed, allocs = int(row["elapsed_ns"]), int(row["allocs_per_op"])
                        if values != (posts, distinct, cpu, trial, count) or min(elapsed, allocs) <= 0:
                            raise ValueError(row)
                        times[mode].append(elapsed / count)
                        allocations[mode].add(allocs)
                        total += count
                direct, grouped = map(median, times.values())
                if any(len(a) != 1 for a in allocations.values()):
                    raise ValueError(allocations)
                before, after = (next(iter(a)) for a in allocations.values())
                if check_singleton and posts == 1 and after > before:
                    raise ValueError(f"{name}: singleton added {after-before} allocation(s)")
                faster = sum(b < a for a, b in zip(*times.values()))
                print(f"{cpu} {name} {posts}/{distinct}: {direct:.1f} → {grouped:.1f} ns/op "
                      f"({grouped/direct-1:+.2%}, faster in {faster}/12), {before} → {after} allocations")
        if next(rows, None) is not None:
            raise ValueError("unexpected extra samples")
        print(f"{total:,} timed operations")


if __name__ == "__main__":
    for core in (28, 15):
        verify(HERE / f"results-{core}.csv", core)
        verify(HERE / f"singleton-{core}.csv", core, check_singleton=True)
        verify(HERE / f"chain-{core}.csv", core, check_singleton=True)
