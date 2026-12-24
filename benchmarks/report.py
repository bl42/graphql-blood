"""Summarize complete rounds from run.py. No server or third-party tools required."""
import argparse
import csv
from pathlib import Path
from statistics import median

from run import BUDGET_MODES, CACHE_MODES, CASES, DISCONNECT_MODES, FIELDS, FOUR, MODES, WITH_WORKERS

LABELS = {
    "hello": "Greeting",
    "single": "1 post, 1 author",
    "repeated": "100 posts, 10 authors",
    "unique": "100 posts, 100 authors",
    "work": "100 posts, 10 authors, 25 µs/call",
    "serial": "100 posts, 10 authors, 1 client",
    "variable": "Greeting with a variable directive",
    "envelope": "Greeting with a 16 KiB request",
    "io": "5 ms waits, 16 clients",
    "io-one": "5 ms waits, 1 client",
}

COMPARISONS = {
    frozenset(MODES): "Apollo and Blood",
    frozenset(FOUR): "four servers",
    frozenset(WITH_WORKERS): "four servers plus worker listener",
    frozenset(CACHE_MODES): "document caching",
    frozenset(DISCONNECT_MODES[:2]): "query disconnect detection",  # Older direct-only runs
    frozenset(DISCONNECT_MODES): "query disconnect detection",
    frozenset(BUDGET_MODES): "execution budgets",
}


def load(path):
    samples = {}
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != FIELDS:
            raise ValueError("unexpected CSV columns")
        for row in reader:
            case = row.pop("case")
            mode = row.pop("server")
            values = {k: int(v) for k, v in row.items()}
            size, distinct, cost, clients = (values[k] for k in ("posts", "authors", "work_us", "clients"))
            if (case, size, distinct, cost, clients) not in CASES:
                raise ValueError(f"unknown configuration on line {reader.line_num}")
            expected = (int(size > 0), distinct) if mode.endswith("-loader") else (size, size)
            if (values["fetches"], values["keys"]) != expected:
                raise ValueError(f"wrong repository work on line {reader.line_num}")
            if not (0 < values["p50_ns"] <= values["p95_ns"] <= values["elapsed_ns"]
                    and values["requests"] >= clients and values["new_connections"] >= 0):
                raise ValueError(f"invalid measurement on line {reader.line_num}")
            values["rps"] = values["requests"] * 1e9 / values["elapsed_ns"]
            samples.setdefault(case, {}).setdefault(mode, []).append(values)
    if not samples:
        raise ValueError("empty CSV")
    expected_modes = frozenset(next(iter(samples.values())))
    if expected_modes not in COMPARISONS:
        raise ValueError("unknown or incomplete server comparison")
    rounds = len(next(iter(next(iter(samples.values())).values())))
    for name, modes in samples.items():
        if set(modes) != expected_modes:
            raise ValueError(f"missing server for {name}")
        for runs in modes.values():
            if [r["round"] for r in runs] != list(range(1, rounds + 1)):
                raise ValueError(f"missing or duplicate rounds for {name}")
        for i in range(rounds):
            if sorted(runs[i]["order"] for runs in modes.values()) != list(range(1, len(modes) + 1)):
                raise ValueError(f"invalid round order for {name}")
    return samples


def table(samples, cell, *, show_gain=False):
    rows = ["| Query | Apollo | Blood | Apollo + DataLoader.js | Blood + DataLoader |",
            "| --- | ---: | ---: | ---: | ---: |"]
    for name, modes in samples.items():
        cells = [cell(modes[mode]) for mode in MODES]
        if show_gain:
            rates = [median(r["rps"] for r in modes[mode]) for mode in MODES]
            for i in (1, 3):
                gain = rates[i] / rates[i - 1] - 1
                cells[i] += f" **({gain:+,.1%})**"
        rows.append(f"| {LABELS[name]} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def tables(samples):
    yield "Requests per second", table(
        samples, lambda runs: f"{median(r['rps'] for r in runs):,.0f}", show_gain=True)
    for field in ("p50_ns", "p95_ns"):
        yield field[:3] + " latency (ms)", table(
            samples, lambda runs: f"{median(r[field] for r in runs) / 1e6:.3f}")
    yield "Requests per second, minimum–maximum", table(
        samples, lambda runs: f"{min(r['rps'] for r in runs):,.0f}–{max(r['rps'] for r in runs):,.0f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    samples = load(args.csv)
    all_rows = [r for modes in samples.values() for runs in modes.values() for r in runs]
    print(f"{len(all_rows)} measurements, {sum(r['requests'] for r in all_rows):,} checked requests, "
          f"{sum(r['new_connections'] for r in all_rows)} new connections during measurement.")
    comparison = frozenset(next(iter(samples.values())))
    if comparison in (frozenset(FOUR), frozenset(WITH_WORKERS)):
        for name, modes in samples.items():
            print(f"\n{LABELS[name]}: median req/s, p50 ms, p95 ms")
            for mode in WITH_WORKERS if "workers" in comparison else FOUR:
                runs = modes[mode]
                print(f"{mode:22s} {median(r['rps'] for r in runs):10,.1f} "
                      f"{median(r['p50_ns'] for r in runs)/1e6:8.3f} {median(r['p95_ns'] for r in runs)/1e6:8.3f}")
        return
    if "configured" in comparison:
        feature = COMPARISONS[comparison]
        enabled, = [m for m in comparison if m != "configured" and not m.endswith("-loader")]
        variants = [(" direct", ""), (" loader", "-loader")] if "configured-loader" in comparison else [("", "")]
        print(f"\nMedian requests per second with {feature} off and on:")
        for name, modes in samples.items():
            for label, suffix in variants:
                off, on = [median(r["rps"] for r in modes[mode + suffix]) for mode in ("configured", enabled)]
                print(f"{name}{label}: {off:,.0f} off, {on:,.0f} on ({on/off-1:+.1%})")
        return
    for title, text in tables(samples):
        print(f"\n### {title}\n\n{text}")
    print("\nThroughput ratios (medians before division):")
    for name, modes in samples.items():
        a, b, al, bl = [median(r['rps'] for r in modes[mode]) for mode in MODES]
        print(f"{name}: Blood/Apollo {b/a:.2f}×, Blood loader/Apollo loader {bl/al:.2f}×; "
              f"loader/direct within Apollo {al/a:.2f}×, within Blood {bl/b:.2f}×")


if __name__ == "__main__":
    main()
