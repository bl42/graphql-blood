# Cost of the replaceable loader contract

Blood 0.0.19 on Linux, Ryzen AI MAX+ 395. Baseline `0005f17`, final library
`397c89a`. The benchmark applications have **no custom loader**. This checks
the cost for existing applications, including those using `Load<T>`.

Median nanoseconds per operation in two runs of 32 alternating pairs. The
same native fixture runs in both binaries. The nested query returns 100 posts.

| Workload | CPU 28 before → after | Change | CPU 15 before → after | Change |
|---|---:|---:|---:|---:|
| Greeting | 568.7 → 567.8 | −0.15% | 581.1 → 577.5 | −0.62% |
| Titles | 4,643.8 → 4,335.1 | −6.65% | 4,669.5 → 4,332.5 | −7.22% |
| Direct, 10 authors | 7,985.7 → 7,730.1 | −3.20% | 8,004.5 → 7,724.2 | −3.50% |
| Loader, 10 authors | 8,599.8 → 8,127.0 | −5.50% | 8,583.1 → 8,155.7 | −4.98% |
| Loader, 100 authors | 11,564.6 → 11,122.3 | −3.82% | 11,644.9 → 11,238.8 | −3.49% |

The [initial run](loader-28.csv) regressed on both loader cases. A
[busy-host repeat](loader-15.csv) had large variance; a [quieter run](loader-quiet.csv)
still measured +1.21% and +0.47%. Inlining admission alone
([28](inline-28.csv), [15](inline-15.csv)) left a roughly 2% slowdown with
repeated keys. Moving selection setup and mutation reset outside the parent
loop gave the final results ([28](prepare-28.csv), [15](prepare-15.csv)).
Each comparison checks 8,576,000 timed operations against an independent JSON fixture.

For ten authors, allocation profiles remained at 18 allocations / 61,040
bytes / 0 buffer copies direct, 30 / 66,968 / 0 with `Load<T>`, and
14 / 54,864 / 3 with document caching. Each response was 5,210 bytes.
Host contention and code layout affect these observations. In particular,
the titles fixture uses no loader, so its timing cannot be attributed to
the change in key admission. These measurements cannot prove zero cost.

Run from the repository root with full Git history and `taskset`:

```sh
python3 -B benchmarks/loaders/verify.py
out=$(mktemp -d)
python3 -B benchmarks/compare_native.py 0005f17 397c89a --rounds 32 --cpu 28 --csv "$out/prepare-28.csv"
python3 -B benchmarks/compare_native.py 0005f17 397c89a --rounds 32 --cpu 15 --csv "$out/prepare-15.csv"
python3 -B benchmarks/allocations.py --rounds 2000
```

Substitute `698db07` or `49f12f1` and a new output path for earlier versions.
The verifier checks revisions, CPU, cases, iterations, round order and positive
durations. CI has no timing threshold.
