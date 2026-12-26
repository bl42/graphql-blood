# Blood 0.0.23: ordinary execution and worker memory

## Ordinary execution

How much does a synchronous typed application pay for adding the configured
reactor and asynchronous providers to the library? Each comparison builds
`graphql` and `dataloader` from `e1df7e9` and the specified candidate, using
the same ordinary fixture from the baseline. `--standalone` omits the
plugins and examples, including the PostgreSQL transport, and requires
identical dependency locks within each pair. This lets both revisions use
the same compiler despite incompatible historical workspace pins.

Linux x86-64, AMD Ryzen AI MAX+ 395, SMT enabled. Each CSV contains 32 pairs
per workload, alternating which process runs first, on one logical CPU.
The [runner](../compare_native.py) checks backend reads and exact JSON,
warms each process for one fifth of its measured iteration count and checks
every measured response. Each CSV covers 8,576,000 timed operations.
Percentages are changes in median **time**; negative is faster.

The final comparison at `34507c7` ran both build modes sequentially on
CPU 30. The standalone executable hashes matched the corresponding builds
at `aad5534` below. Only the PostgreSQL adapter and integration driver
changed between the two commits.

| Query | [Release](gb23-serial-release.csv), ns/op | Change | [Full LTO](gb23-serial-full.csv), ns/op | Change |
|---|---:|---:|---:|---:|
| 100 titles | 4,460.6 → 4,456.3 | −0.10% | 3,523.5 → 3,518.0 | −0.16% |
| 10 repeated authors, direct | 7,852.3 → 7,857.6 | +0.07% | 6,789.9 → 6,536.0 | −3.74% |
| 10 repeated authors, loader | 8,444.9 → 8,412.6 | −0.38% | 7,298.7 → 6,993.3 | −4.18% |
| 100 unique authors, loader | 11,861.3 → 11,866.7 | +0.05% | 9,643.8 → 9,461.0 | −1.90% |
| Greeting | 548.5 → 518.6 | −5.45% | 436.4 → 392.3 | −10.10% |

The two positive deltas split 17/32 and 16/32 pairs in the candidate's
favor. The results on other cores show how much these estimates vary:

| Ordinary query | [Release, CPU 28](gb23-root-release.csv) | [Release, CPU 29](gb23-repeat-release.csv) | [Full LTO, CPU 30](gb23-root-full.csv) | [Full LTO, CPU 31](gb23-repeat-full.csv) |
|---|---:|---:|---:|---:|
| 100 titles | −0.29% | −10.05% | −0.06% | −0.43% |
| 10 repeated authors, direct | −0.34% | +0.91% | −3.92% | −3.07% |
| 10 repeated authors, loader | −0.58% | +0.58% | −4.61% | −4.13% |
| 100 unique authors, loader | −0.64% | +0.39% | −2.06% | −1.72% |
| Greeting | −6.53% | −2.91% | −7.20% | −6.39% |

At `aad5534` a lone query root starts in the execution frame. It has no
siblings to gather. Mutations still pass through the task stack and the
normal mutation epoch barrier. The greeting went from seven allocations
and 5,701 bytes to six and 3,645 bytes. The four list workloads retained
their respective counts (16, 18, 30, 48) and bytes (39,520, 61,040, 66,968,
117,792). Every profile reported zero buffer copies. Across the six runs
the greeting won 183/192 pairs. These are all single-root documents; multi-root queries
and network traffic need separate measurements.

Independent builds and tests ran on this machine. The CPU 29 titles
baseline ranged from 4,529 to 7,456 ns/op. The candidate won 19/32 pairs,
and the median of individual pair changes was only −0.41%. Treat the
−10.05% ratio of medians as unstable. Even with matching normalized runner
definitions, these samples cannot prove zero runtime overhead.

### Separating compiler and library changes

* `80194f2` already includes the configured reactor but predates the
  response-slot change. With Blood 0.0.23 the changes ranged from −0.92%
  to +0.56% in [release](gb23-prelink-release.csv) and −7.32% to +0.08%
  under [full LTO](gb23-prelink-full.csv).
* `340891b` includes the new slot linking order. Under Blood 0.0.19 the
  [release](gb19-core-release.csv) builds emitted 46 and 45 IR shards.
  The normalized direct runners matched; the loader runners differed.
  Repeated and unique loaders regressed 2.29% and 3.15%. Under
  [full LTO](gb19-core-full.csv) both improved, by 4.18% and 3.14%.
* With the same library revisions on Blood 0.0.23, both [release](gb23-core-release.csv)
  builds emitted 48 shards and all four normalized runners matched. The
  two loader deltas were +0.30% and −0.60%. [Full LTO](gb23-core-full.csv)
  improved those cases by 3.83% and 1.38%. Blood changed how it assigns
  [generic symbols and shard digests](https://github.com/anomalyco/blood/pull/1173)
  in 0.0.21. This comparison spans multiple upstream changes and CPUs;
  it does not isolate any individual compiler commit.
* The 0.0.23 release greeting at `340891b` was 2.88% slower and lost 29/32
  pairs. A separate `perf stat` run on CPU 31 over one million greetings
  showed 7,964 → 7,927 user instructions but 2,627 → 2,679 cycles per
  operation. Those counters motivated eliminating the unnecessary task
  allocation. They do not identify a specific CPU stall.

### Reproduce

Use the matching Blood release with Clang, Git, Python and `taskset`.
Choose available CPUs with separate physical cores. For the 0.0.19
comparison only, use the older toolchain to build both standalone libraries.

```sh
python3 -B benchmarks/compare_native.py e1df7e9 34507c7 --standalone --ordinary-only \
  --cpu 30 --rounds 32 --inspect-runners --csv local-release.csv
python3 -B benchmarks/compare_native.py e1df7e9 34507c7 --standalone --ordinary-only \
  --cpu 30 --rounds 32 --lto full --csv local-full.csv
python3 -B benchmarks/concurrency.py
```

The last command verifies the archived revisions, cases, sample order,
iteration counts, CPU IDs and LTO flags offline.

## Worker pool memory

The [probe](probe/main.blood) has no GraphQL dependencies. Two forked
tasks must return the correct sum in each scope. Use the same two CPUs
on Linux, once with each release:

```sh
python3 -B benchmarks/blood-023/memory.py --cpus 2,3
```

The driver samples `/proc` in a normal process and then runs fresh ASan
processes with 0, 1, 10,000 and 100,000 scopes. A sanitizer failure makes
the driver exit nonzero. In the initial runs 0.0.19 passed only the empty
case. It reported 176,504 bytes at both 1 and 10,000 scopes and 250,232
at 100,000. Blood 0.0.23 passed all four without suppressions. Across
2,000,001 scopes normal resident memory stabilized at 2,604 KiB on 0.0.19
and 2,532 KiB on 0.0.23. Thread scheduling and allocator state can change
the exact values.

[Blood #929](https://github.com/anomalyco/blood/pull/929) explains the
process-lifetime worker queues and the sanitizer's reachability limitation.
Mapped memory still contributes to RSS. See the [full GraphQL sanitizer
results](../../COMPATIBILITY.md#sanitizer-results) for the affected tests.
