# Native Blood concurrency: evidence and limits

The [API guide](../docs/reactor.md) explains which parts work together.
For the application-owned listener see the [HTTP mount comparison](mount.md)
and the [mounted PostgreSQL feed](proxy.md#mounted-server).
These are experimental results from one Linux host. The benchmark times a
GraphQL operation with **one simulated 5 ms wait**. For actual network I/O
see [live backend checks](#live-backend-checks). All GraphQL server and
adapter code on the Blood side is native Blood.

**Build recommendation:** compare `--release` with `--release --lto full`
on your application. The [ordinary execution tests](#ordinary-execution)
found different timing changes across revisions and optimization modes.
The HTTP measurements below use the default release build.

## What the comparison measures

* Blood 0.0.19 (`5e13f0cd`), Rust 1.99.1 and Go 1.27.4 on an
  AMD Ryzen AI Max+ 395, 16 physical cores, SMT on. Server affinity
  `0..N-1`, Go client on `24-31`. At 16 cores the driver shares physical
  cores with the server. A core count is an affinity limit; it does not
  assert that every core was busy.
* Each closed-loop HTTP/1.1 client sends `{posts{title author{name}}}`
  over loopback. One post, one known user, one wait. The polled fixture
  uses the fixed ID `user-0`. A trace preflight checks the resolver count
  twice. The [driver](client.go) checks every response, including warmup,
  for HTTP 200 and the exact expected JSON after trimming outer whitespace.
* A fresh process per sample, a 300 ms warmup target, then 1 s of new
  requests (5 s in the sustained run) plus time to drain them. Large cohorts stagger connection
  startup, extending warmup. Throughput uses the actual elapsed time.
  A table entry is the median of three rounds. p99 is the median of
  per-round nearest-rank percentiles. No percentile pooling.
* Application CPU is process CPU seconds per wall second. CPU and context
  switch measurements include warmup and client teardown; switches use
  warmup plus measured requests. Peak RSS is the process high-water mark.
  Driver CPU is measured separately in the timed interval. Kernel socket
  buffers and client memory are outside application RSS.
* The Blood worker control uses 16 workers and a queue limit of 12,000.
  At 5 ms the theoretical ceiling is 3,200 requests/s. The single reactor
  and manual shards use a manual schema. Typed shards use `Timed.Turns`
  with `@derive(graphql.ReactorApi)` and an owned author ID and deadline.
  Both listeners use a 1 ms tick. Each shard owns a
  `SO_REUSEPORT` listener with capacity 12,000. Juniper 0.18.0 and
  async-graphql 7.2.1 use Axum and Tokio 1.55.0; `-mt` sets the runtime
  worker count to the CPU limit. The other Rust modes run on one thread.
  Each runtime has different timer precision and HTTP processing.
* Short rounds, a shared machine, local development builds during portions
  of collection and the client CPU limit constrain interpretation. There
  is no inference here about production throughput, arbitrary queries,
  database saturation or a general winner between runtimes.

## Typed HTTP listener

The [typed run](saturation-typed.csv) used `1e5bcfa` and 16 cores.
Each client had a dedicated connection. The driver checked 21,288,272
timed responses and 790,622 warmups over 24 five-second samples with
zero timed dials. The Blood rows use the same release binary. Each
typed shard runs a separate `http.BoundServer` with `reuseport:true`.
These numbers require multiple listeners. A single bound server uses one listener.

| Clients | Server | req/s | p50 ms | p95 ms | p99 ms | Peak MiB | CPUs |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1,024 | Blood typed | 132,478 | 7.71 | 8.96 | 10.20 | 20.9 | 1.59 |
| 1,024 | Blood manual | 134,177 | 7.65 | 8.86 | 10.12 | 18.6 | 1.45 |
| 1,024 | Juniper MT | 137,400 | 7.12 | 10.15 | 12.03 | 71.0 | 5.26 |
| 1,024 | async-graphql MT | 140,695 | 6.97 | 9.78 | 11.47 | 66.1 | 4.64 |
| 10,000 | Blood typed | 233,664 | 37.28 | 59.38 | 63.91 | 46.3 | 3.54 |
| 10,000 | Blood manual | 236,648 | 36.34 | 59.87 | 62.43 | 34.4 | 3.07 |
| 10,000 | Juniper MT | 195,576 | 45.10 | 83.22 | 104.89 | 353.2 | 7.53 |
| 10,000 | async-graphql MT | 202,065 | 43.40 | 68.08 | 95.63 | 309.3 | 6.73 |

Typed throughput was 1.3% below manual at both loads. At 10,000 clients
the typed path used 11.9 MiB more peak memory and about 0.47 more CPUs.
Throughput ranged from 226,776 to 238,935 req/s for typed and 229,378
to 238,245 for manual. The driver used about seven of its eight CPUs.
Against async-graphql MT, the typed listener trailed by 5.8% at 1,024
clients and led by 15.6% at 10,000. Its p99 was lower at both loads.
The [earlier worker comparison](#five-second-confirmation-with-workers)
used the same load shape on a different revision.

## Five-second confirmation with workers

The [longer run](saturation-sustained.csv) rebuilt `54d0037` and repeated
the two highest loads on 16 cores, with a private prewarmed connection
per client. All 24 samples completed with zero timed dials, checking
15,982,768 responses. Medians of three rounds:

| Clients | Server | req/s | p50 ms | p95 ms | p99 ms | Peak MiB | CPUs | Switches/request |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1,024 | Blood workers | 3,155 | 324.32 | 325.00 | 325.21 | 11.7 | 0.08 | 2.686 |
| 1,024 | Blood shards | 135,138 | 7.66 | 8.68 | 9.66 | 18.6 | 1.20 | 0.213 |
| 1,024 | Juniper MT | 139,579 | 7.04 | 9.81 | 11.63 | 73.9 | 5.15 | 3.303 |
| 1,024 | async-graphql MT | 143,481 | 6.85 | 9.52 | 11.32 | 66.3 | 4.48 | 1.985 |
| 10,000 | Blood workers | 3,155 | 3,167.20 | 3,168.91 | 3,169.80 | 61.9 | 0.09 | 2.355 |
| 10,000 | Blood shards | 238,036 | 35.93 | 57.70 | 60.93 | 40.2 | 2.65 | 0.577 |
| 10,000 | Juniper MT | 197,714 | 44.53 | 76.74 | 100.39 | 344.6 | 7.20 | 3.209 |
| 10,000 | async-graphql MT | 204,036 | 43.26 | 70.88 | 88.20 | 302.4 | 6.63 | 2.110 |

The ranking held. Shards trailed async-graphql throughput by 5.8% at
1,024 clients and led by 16.7% at 10,000. At 10,000, Blood shards
delivered 233,318–241,903 req/s across three rounds. Per-round p99 ranged
from 59.14 to 65.41 ms for shards, 75.64 to 96.12 ms for async-graphql
and 94.32 to 119.76 ms for Juniper. The driver used
about seven logical CPUs for all three nonblocking servers at that load.
Across the six earlier HTTP experiments, 704 successful samples account
for 44,867,479 timed responses and 7,355,017 warmup responses.

## Matched persistent connections

The [matched run](saturation-matched.csv) assigned a private, warmed HTTP
transport to every client. The driver rejected any extra connection during
warmup or measurement and any client with zero completed requests. It
checked 11,900,455 timed requests and 2,586,754 warmups, with zero timed
dials across 240 samples. Each cell below is requests/s, rounded.

| CPUs | Clients | Blood workers | Blood shards | Juniper MT | async-graphql MT |
|---:|---:|---:|---:|---:|---:|
| 1 | 16 | 3,111 | 2,140 | 2,552 | 2,543 |
| 1 | 64 | 3,141 | 8,577 | 9,961 | 10,184 |
| 1 | 256 | 3,147 | 29,718 | 36,194 | 36,183 |
| 1 | 1,024 | 3,155 | 90,773 | 50,723 | 51,428 |
| 1 | 10,000 | 3,155 | 77,506 | 40,186 | 41,101 |
| 4 | 16 | 3,066 | 2,161 | 2,587 | 2,579 |
| 4 | 64 | 3,158 | 8,663 | 10,128 | 10,261 |
| 4 | 256 | 3,150 | 34,263 | 38,344 | 38,995 |
| 4 | 1,024 | 3,154 | 124,008 | 139,187 | 142,059 |
| 4 | 10,000 | 3,158 | 229,011 | 101,817 | 119,398 |
| 8 | 16 | 3,105 | 2,160 | 2,577 | 2,578 |
| 8 | 64 | 3,151 | 8,632 | 10,143 | 10,293 |
| 8 | 256 | 3,149 | 34,231 | 37,722 | 39,838 |
| 8 | 1,024 | 3,154 | 132,041 | 145,214 | 146,747 |
| 8 | 10,000 | 3,144 | 215,196 | 170,133 | 185,029 |
| 16 | 16 | 3,059 | 2,148 | 2,569 | 2,546 |
| 16 | 64 | 3,141 | 8,498 | 9,917 | 9,896 |
| 16 | 256 | 3,132 | 33,977 | 39,450 | 39,230 |
| 16 | 1,024 | 3,117 | 134,482 | 136,325 | 139,954 |
| 16 | 10,000 | 3,153 | 234,195 | 190,228 | 204,953 |

| 16 cores, 10,000 clients | p99 ms | CPUs | Peak MiB | Switches/request | Driver CPUs |
|---|---:|---:|---:|---:|---:|
| Blood workers | 3,170.34 | 0.10 | 61.9 | 1.988 | 0.12 |
| Blood shards | 58.58 | 1.98 | 33.9 | 0.591 | 6.79 |
| Juniper MT | 111.67 | 4.09 | 308.4 | 2.938 | 6.76 |
| async-graphql MT | 100.40 | 3.30 | 292.6 | 1.870 | 7.01 |

The worker pool led at 16 clients. Both multithreaded Rust servers led
shards at 64 and 256 clients on every CPU setting. Shards led at 10,000
clients, but the four-CPU and 16-CPU medians differed by just 2.3%.
The driver used close to seven of eight logical CPUs. Do not extrapolate
linear scaling. The 16-core, 10,000-client ranges were 226,343–243,990
for shards, 162,506–194,469 for Juniper and 108,157–207,830 for
async-graphql. The three rounds do not establish a capacity limit.

## Earlier runs with a shared HTTP connection pool

The [worker pilot](saturation-base.csv) checked 108,225 timed responses.
The [five-mode run](saturation-final.csv), [single reactor](saturation-reactor.csv)
and [shards](saturation-shards.csv) together checked 16,876,031 timed
responses over 420 samples. Modes were collected in separate groups.
All 1,024-client samples had zero timed dials. At 10,000 clients, the
shared connection pool made up to 6,610 timed dials. Nominal clients
did not imply that many open connections at the start of timing.

| 16-core affinity | req/s at 1,024 clients | p99 ms | req/s at 10,000 clients | p99 ms | CPUs at 10k | Peak MiB | Switches/request |
|---|---:|---:|---:|---:|---:|---:|---:|
| Blood workers | 3,152 | 331.0 | 3,154 | 3,169.2 | 0.09 | 60.9 | 2.063 |
| Blood single reactor | 89,913 | 16.2 | 53,213 | 282.9 | 0.50 | 17.3 | 0.019 |
| Blood shards | 128,787 | 14.8 | 188,375 | 121.6 | 1.74 | 31.5 | 0.675 |
| Juniper | 47,960 | 26.1 | 30,212 | 331.0 | 0.67 | 193.8 | 0.006 |
| async-graphql | 47,838 | 26.2 | 22,300 | 332.5 | 0.55 | 177.0 | 0.007 |
| Juniper MT | 101,561 | 15.7 | 152,354 | 167.8 | 4.91 | 259.1 | 2.947 |
| async-graphql MT | 102,648 | 14.7 | 154,343 | 136.6 | 4.35 | 222.4 | 2.316 |

At 16 clients, workers did 3,115 requests/s versus 2,162 on shards.
At 256 clients, multithreaded async-graphql did 40,169 versus 34,190 on
shards. At 1,024 clients with one CPU the single Blood reactor did
84,715 versus 52,731 for single-threaded async-graphql. The single
reactor was unstable at 10,000 clients: the one-CPU median fell to
9,960 and p99 reached 1,852 ms. It also [timed out twice](saturation-reactor.failures)
at 10,000 clients. Earlier attempts saw a timeout with async-graphql
and a connection reset with Juniper. Successful retries are included
in the medians; failed attempts are excluded. These runs do not give
an error-rate estimate. Use the dedicated-connection comparison for
high-concurrency decisions.

## Typed readiness

The [release fixture](readiness.blood) launches a 10 ms timer followed
by eight 1 ms timers with a shared limit of two. Both generated services
check exactly the same ordered JSON. One waits in admission order; the
other selects the earliest ticket. With a single warmup pair and 100
alternating measured pairs on CPU 28, the [committed implementation](readiness-final.csv)
reduced the median from 14.332 to 10.068 ms (29.8%) and p99 from 14.350
to 10.090 ms. The ready selector won 100/100 pairs. An [earlier build](readiness.csv)
measured 14.327 and 10.075 ms. The benefit depends on skew and the
admission limit. This experiment isolates scheduling inside one typed
operation. The server saturation experiment measures a separate API.

## Dependent reads

For 100 posts, two ordinary service calls per post became two provider
dispatches total. In [2,496,000 checked operations](../design/loader-lowering/README.md#two-dependent-reads),
grouping cut elapsed time by 59.91–67.96% with ten user keys and
48.65–53.06% with 100 user keys. Both workloads resolved two distinct
companies. Grouping won all 96 hundred-parent pairs. With one post,
grouping cost 3.57–4.65% more time and no extra allocations. This is
the cost of **enabling** the two-reader transformation. The fixture
uses in-memory providers.

## Ordinary execution

### Blood 0.0.23

The [toolchain comparison](blood-023/README.md) isolates the ordinary
libraries from the example applications and PostgreSQL adapter. Starting
a single query root directly in the execution frame saved one allocation
and 2,056 bytes on `{hello}`. Against `e1df7e9`, three 32-pair runs per
build mode improved the greeting by 2.91–6.53% in default release
and 6.39–10.10% with full LTO. The largest observed slowdown across
the five workloads was 0.91% on direct repeated authors in the release
replication. Results below document earlier builds on Blood 0.0.19.

### Configured reactor and asynchronous sources

At `1e61649` synchronous document cache keys again omit listener identity.
Typed execution appends each response slot before linking its parent and
previous sibling through a slice of the earlier slots. Profiling the full-LTO
build at `80194f2` had identified the loop linking stored text fields as a
hot spot. The new run checked 17,152,000 operations against `e1df7e9`. All
four normalized runner definitions matched, as did allocation counts,
bytes, copies, backend calls and JSON. The measured overhead depends on
the workload. The full-LTO greeting still lost all 32 pairs, so **zero
disabled-feature cost remains unproven**.

In a separate `perf stat` check on CPU 30, the repeated-author loader
ran 400,000 times per full-LTO build. User-space instruction counts were
65.54 billion at `e1df7e9`, 66.33 billion at `80194f2` and 66.00 billion
at `1e61649`. Matching runner definitions alone cannot establish equal
work across the whole executable.

| Operation | [Release, CPU 28](linked-release-28.csv) ns/op | Change | [Full LTO, CPU 30](linked-full-30.csv) ns/op | Change |
|---|---:|---:|---:|---:|
| 100 titles | 4,393.9 → 4,464.4 | +1.60% | 3,432.2 → 3,475.2 | +1.25% |
| Ten authors, direct | 7,799.7 → 7,853.4 | +0.69% | 6,440.3 → 6,424.1 | −0.25% |
| Ten authors, loader | 8,461.2 → 8,397.1 | −0.76% | 6,955.0 → 7,034.9 | +1.15% |
| 100 authors, loader | 11,292.2 → 11,269.0 | −0.21% | 9,093.4 → 9,252.4 | +1.75% |
| Greeting | 592.6 → 582.2 | −1.76% | 479.6 → 491.2 | +2.42% |

The candidate SHA-256 values were
`aeca5c79d4edef9474ecee86d11199ec63c2c9763cb33194b9dc351b999ad717`
(release) and `151ca04a31ba002e8cede64968b4d57aba21375e8a7ee25b4b5b95efed26251b`
(full LTO). Base hashes match the table below. Both comparisons ran
alongside other checks on separate physical cores. To reproduce:

```sh
python3 -B benchmarks/compare_native.py e1df7e9 1e61649 --ordinary-only \
  --rounds 32 --cpu 28 --inspect-runners --csv local-release.csv
python3 -B benchmarks/compare_native.py e1df7e9 1e61649 --ordinary-only \
  --rounds 32 --cpu 30 --lto full --csv local-full.csv
```

#### Before changing response slot linking

The `e1df7e9` → `a0fe148` run checked 17,152,000 timed operations with
`--ordinary-only --rounds 32`. All four normalized runner definitions,
allocation profiles, backend calls and response bytes matched. Each binary
also matched its counterpart in the `c191ca7` comparison below. The two
revisions in each pair still produced different machine code. Under full
LTO the candidate lost **all 32 pairs on both loader workloads**. Zero
disabled-feature cost remains unproven.

| Operation | [Release, CPU 28](admission-release-28.csv) ns/op | Change | [Full LTO, CPU 30](admission-full-30.csv) ns/op | Change |
|---|---:|---:|---:|---:|
| 100 titles | 4,358.7 → 4,379.6 | +0.48% | 3,409.0 → 3,399.2 | −0.29% |
| Ten authors, direct | 7,720.8 → 7,760.0 | +0.51% | 6,367.6 → 6,619.0 | +3.95% |
| Ten authors, loader | 8,393.5 → 8,391.5 | −0.02% | 6,879.7 → 7,249.3 | +5.37% |
| 100 authors, loader | 11,327.6 → 11,328.6 | +0.01% | 9,086.8 → 9,473.8 | +4.26% |
| Greeting | 592.2 → 581.8 | −1.77% | 471.6 → 472.8 | +0.26% |

| Build | Base SHA-256 | Candidate SHA-256 |
|---|---|---|
| Release | `8f7c5b630a8b065f242f60edd2c99d2ff1093cbf1d319e0ba68e8de3acbf5427` | `fdccc5a9d98139ce0894e0747162e13929278559c62d6b8220afdc3db8d79814` |
| Full LTO | `d79e366026aabada17861735a04eab95e91f6dd3e6fc6fa80d49f1ec396f97a9` | `03fe1a0a5c8ebfc5977db8147c4bc6ebda38ecbc48b9998a00d67d99366ed732` |

These measurements ran alongside the database tests on separate physical
cores. We excluded a preliminary `3726ba8` comparison because CPU 29 shares
a core with the server on CPU 13. The full-LTO rerun uses CPU 30.

After adding provider wakeups and PostgreSQL pooling, we repeated the
same comparison with `c191ca7`. The four normalized runners, allocations,
bytes, copies, reads and ordered JSON still matched. The executables
differed (841,896 → 841,064 bytes for release, 857,504 → 860,384 for full
LTO). The largest timing regression was **7.83%** for the repeated-author
loader under full LTO. This remains an open release criterion.

| Operation | [Release](wake-release-28.csv) ns/op | Change | [Full LTO](wake-full-29.csv) ns/op | Change |
|---|---:|---:|---:|---:|
| 100 titles | 4,381.8 → 4,439.4 | +1.31% | 3,392.6 → 3,407.6 | +0.44% |
| Ten authors, direct | 7,633.1 → 7,736.2 | +1.35% | 6,464.5 → 6,736.2 | +4.20% |
| Ten authors, loader | 8,587.7 → 8,605.7 | +0.21% | 6,922.7 → 7,465.0 | +7.83% |
| 100 authors, loader | 11,728.7 → 11,664.6 | −0.55% | 9,097.5 → 9,410.4 | +3.44% |
| Greeting | 594.5 → 591.6 | −0.49% | 493.3 → 498.9 | +1.12% |

In a separate diagnostic we also removed the unused document cache profile
from the common fixture. Release IR split into 46 modules on the baseline
and 45 on the candidate. At least one `Vec.is_empty` specialization changed
from `inlinehint` to `alwaysinline`. The effect of that change on timing
hasn't been isolated. The original profile remains in the paired runs.

`compare_native.py e1df7e9 7a75a01 --ordinary-only` removes worker and
reactor entry points from the common base fixture. We ran 32 alternating
pairs per workload and build, 17,152,000 timed operations in total. Use
`--rounds 32 --cpu 28 --inspect-runners --csv release.csv` for the first comparison
and `--rounds 32 --cpu 29 --lto full --csv full.csv` for the second. The comparisons
ran concurrently on distinct physical cores; compare within each column.

| Operation | [Release](configured-release-28.csv) ns/op | Change | [Full LTO](configured-full-29.csv) ns/op | Change |
|---|---:|---:|---:|---:|
| 100 titles | 4,495.9 → 4,447.2 | −1.08% | 3,370.1 → 3,364.7 | −0.16% |
| Ten authors, direct | 7,596.3 → 7,614.3 | +0.24% | 6,430.4 → 6,482.6 | +0.81% |
| Ten authors, loader | 8,467.4 → 8,537.3 | +0.83% | 6,997.6 → 7,155.9 | +2.26% |
| 100 authors, loader | 11,432.5 → 11,508.7 | +0.67% | 8,987.4 → 9,152.1 | +1.83% |
| Greeting | 589.8 → 590.8 | +0.17% | 475.4 → 494.3 | +3.97% |

The four normalized runner definitions matched. Allocations, bytes,
copies, SQL-free fixture read counts and JSON matched. Executables differed
(841,896 → 844,200 bytes for release; 857,504 → 857,440 for full LTO).
Adding even an unused private function in a separate file to the baseline
changed its release binary. Code layout is a possible contributor. Zero
disabled-feature cost remains unproven: the candidate was slower in all
32 full-LTO pairs for 100 distinct authors. An earlier mixed executable
including the reactor (`9f88626`) showed up to +9.44% for the greeting.

### Previous main versus typed reactor revision

Both builds use `a5cd767`'s fixture, including its original `@derive(graphql.Api)`
services. We ran 32 alternating pairs per workload and build mode on CPU 28,
17,152,000 checked operations in all. The library changed from `a5cd767`
to `1e5bcfa`, including the single-parent loader optimization, manual and
typed listeners and the worker options. This measures the combined change
with the reactor disabled. Each column uses identical flags on both sides.

| Operation | [Release](typed-release-28.csv) ns/op | Change | [Full LTO](typed-full-28.csv) ns/op | Change |
|---|---:|---:|---:|---:|
| 100 titles | 4,387.0 → 4,453.5 | +1.51% | 3,939.7 → 3,945.9 | +0.16% |
| Ten authors, direct | 7,851.9 → 7,902.1 | +0.64% | 7,172.9 → 7,184.6 | +0.16% |
| Ten authors, loader | 8,282.5 → 8,471.4 | +2.28% | 7,851.4 → 7,850.6 | −0.01% |
| 100 authors, loader | 11,276.2 → 11,538.3 | +2.32% | 10,131.4 → 10,024.7 | −1.05% |
| Greeting | 587.7 → 599.6 | +2.02% | 484.3 → 486.7 | +0.50% |

The candidate won 6/160 default release pairs and 87/160 full-LTO pairs.
Allocation counts, bytes, buffer copies and backend read counts matched
in both comparisons. The heap profiles are the same as the table below.
The default regression was consistent. Full LTO narrowed the difference,
but these measurements do not establish zero cost.

As a separate check, we removed the HTTP dispatch and timed service call
from the base fixture's entry point, leaving only direct and loader
execution. Comparing `648f814` (already using the single-parent loader
optimization) with `1e5bcfa`, neither emitted LLVM IR contained the typed
reactor helpers. The four normalized direct and loader runner bodies
matched; one loader function changed linkage from `hidden` to `internal`.
The executable `.text` sections differed (743,376 versus 743,632 bytes).

### Earlier manual reactor comparison

We built the unmodified `648f814` fixture against that revision and
`54d0037`. The runner comparison found four direct, four loader and two
ordinary async LLVM definitions in each build. All ten matched after
normalizing long hexadecimal identifiers. This check covers the generated
runner bodies only. The complete benchmark binaries differ; the fixture
also includes the configurable worker listener. The candidate's `.text`
section grew from 1,686,784 to 1,690,416 bytes.

The 100-iteration heap profiles were identical across revisions:

| Operation | Allocations | Bytes | Buffer copies |
|---|---:|---:|---:|
| 100 titles | 16 | 39,520 | 0 |
| Ten authors, direct | 18 | 61,040 | 0 |
| Ten authors, loader | 30 | 66,968 | 0 |
| 100 authors, loader | 48 | 117,792 | 0 |
| Greeting | 7 | 5,701 | 0 |

The first timing comparison found a repeatable slowdown in the combined
benchmark binary despite the matching profiles. The two revisions
alternated 32 times per workload per CPU, checking 17,152,000 responses.

| Operation | [CPU 28](ordinary-28.csv) ns/op | Change | [CPU 15](ordinary-15.csv) ns/op | Change |
|---|---:|---:|---:|---:|
| 100 titles | 4,365 → 4,728 | +8.33% | 4,365 → 4,697 | +7.60% |
| Ten authors, direct | 7,812 → 8,139 | +4.18% | 7,790 → 8,055 | +3.40% |
| Ten authors, loader | 8,203 → 8,685 | +5.87% | 8,229 → 8,612 | +4.66% |
| 100 authors, loader | 11,221 → 11,728 | +4.51% | 11,218 → 11,677 | +4.08% |
| Greeting | 589 → 606 | +2.89% | 580 → 604 | +4.23% |

### Link-time optimization

The ordinary fixture creates each post and formats its title and user ID
inside the timed loop. Sampling the titles case with `perf record -e cycles:u`
put both builds' hottest instructions in that loop. In the
base executable, `objdump` showed an inline path for formatting IDs below
100. The candidate called a separate decimal-formatting function there.
Matching resolver definitions do not guarantee the same machine code
in the application. This observation does not explain every timing change.

To test sensitivity to these decisions, we rebuilt **both** revisions
with `blood build bench.main --release --lto full`. The fixture, request
bodies, alternating order and iteration counts stayed fixed. The second
comparison adds 17,152,000 checked operations. Full LTO increased the
`.text` sections to 1,727,732 and 1,731,636 bytes. Separate trace checks
on both builds confirmed 100 single-key reads for the direct author case
and one batch of 10 or 100 keys for the corresponding loaders.

| Operation | [CPU 28](ordinary-full-28.csv) ns/op | Change | [CPU 15](ordinary-full-15.csv) ns/op | Change |
|---|---:|---:|---:|---:|
| 100 titles | 3,924.8 → 3,902.5 | −0.57% | 3,939.2 → 3,926.9 | −0.31% |
| Ten authors, direct | 7,176.9 → 7,134.9 | −0.58% | 7,192.7 → 7,167.8 | −0.35% |
| Ten authors, loader | 7,880.1 → 7,826.5 | −0.68% | 7,844.0 → 7,799.6 | −0.57% |
| 100 authors, loader | 10,136.5 → 9,987.5 | −1.47% | 10,161.8 → 9,941.9 | −2.16% |
| Greeting | 499.3 → 470.4 | −5.79% | 492.4 → 472.9 | −3.95% |

With full LTO the candidate was faster in 278 of 320 pairs. Heap profiles
still matched the table above. The pinned conformance driver built with
the same flags also returned zero unexpected mismatches. Sub-percent
changes are small enough to warrant retesting on the target application.
These samples demonstrate no median regression with full LTO on this
fixture. They do not guarantee zero overhead across applications or fix
the default release regression.

## Live backend checks

### Configured listener and pooled reads

The [four-server comparison](postgres.md#configured-reactor-and-p99) uses
the task-backed pool. The [three-provider run](postgres.md#pooled-socket-adapter)
compares Blood workers and both reactor providers with 1, 16 and 64 clients.

In a separate test of `graphql_pg.ReadBatches` on PostgreSQL 18.7, one persistent Python client requested
three posts with two distinct authors and a repeated author alias. The
driver checked every response, one backend PID throughout, 2,000 author
queries and 2,000 `DISCARD ALL` resets. Client, server and PostgreSQL
shared CPU 13. Each row is one local release run.

| Pooled adapter | p50 ms | p95 ms | p99 ms | Separate 1,024-author query |
|---|---:|---:|---:|---:|
| Timer fallback (`2c518c7`) | 1.195 | 1.202 | 1.213 | 19.70 ms |
| Readable sockets and buffered work | 0.544 | 0.658 | 0.697 | 2.36 ms |

```sh
blood build backend.main --release -o /tmp/backend
BATCH_SAMPLES=2000 taskset -c 13 python3 -B scripts/backend.py /tmp/backend --batches-only
```

The timer still covers pending connects and writes. The driver also tests
session isolation, cancellation, database errors and overload. These short
single-client timings are sensitive to host load. They use a different
query and driver from the four-server comparison.

### Earlier one-shot checks

One local run on PostgreSQL 18.7 with 100,000 posts and 10,000 authors:
the one-shot parameterized read including a SQL NULL finished in
9.405 ms and the concurrent 200 ms delay in 209.665 ms. On a single
Blood listener, a database-backed GraphQL operation finished in
39.95 ms while a second operation was still waiting for HTTP bytes.
The test gates the HTTP response on receiving the database result.
These are observations from correctness checks, not latency distributions.

The harness also observed the two- and three-second queries running
and disappearing after deadline and disconnect. All six provider scopes
were released once. Existing pipelined reads at depths 1/8/32 completed
10,000 reads each in 94.512/24.174/17.219 ms. That pipeline uses a
different adapter from the one-shot polled reader.

## Reproduce

The offline check needs Python only. CI verifies matrix membership,
rounds, timing consistency, prewarmed connection counts and revisions.
The raw CSVs record timings and counters. Live collectors verify the
actual response bodies.

```sh
python3 -B benchmarks/concurrency.py
python3 -B design/loader-lowering/verify.py
```

`python3 -B benchmarks/concurrency.py --smoke` builds the native servers,
checks the worker, single-reactor, manual and typed sharded responses and runs the
typed readiness example on an available CPU. CI does not require a speedup.

On Linux with the stated CPU IDs, enough file descriptors, Go and Rust
installed, choose unused filenames. Use Blood 0.0.23 for the current
workspace and 0.0.19 for the historical comparisons below that build
older lockfiles. Each collection is separate.

```sh
python3 -B benchmarks/saturation.py matched.csv --matched --collect
python3 -B benchmarks/saturation.py sustained.csv --sustained --collect
python3 -B benchmarks/saturation.py typed.csv --typed --collect
python3 -B benchmarks/saturation.py five.csv --collect
python3 -B benchmarks/saturation.py single.csv --reactor --collect
python3 -B benchmarks/saturation.py shards.csv --shards --collect
python3 -B benchmarks/concurrency.py --collect-readiness ready.csv --cpu 28
python3 -B benchmarks/compare_native.py a5cd767 1e5bcfa --cpu 28 --rounds 32 --csv typed-release.csv
python3 -B benchmarks/compare_native.py a5cd767 1e5bcfa --cpu 28 --rounds 32 --lto full --csv typed-full.csv
python3 -B benchmarks/compare_native.py 648f814 54d0037 --inspect-runners --cpu 28 --rounds 32 --csv ordinary28.csv
python3 -B benchmarks/compare_native.py 648f814 54d0037 --cpu 15 --rounds 32 --csv ordinary15.csv
python3 -B benchmarks/compare_native.py 648f814 54d0037 --cpu 28 --rounds 32 --lto full --csv full28.csv
python3 -B benchmarks/compare_native.py 648f814 54d0037 --cpu 15 --rounds 32 --lto full --csv full15.csv
```

Omit `--collect` on `saturation.py` to print a single archive. Use
`--blood-only --rounds 1` for the pilot. The pilot predates the revised
warmup. The one-second HTTP matrices and dependent timings were collected during
development, before the final conformance and cleanup fixes. The ordinary
comparison pins both commits and builds the same base fixture against each.

## Configured listener wakeups

The [Linux wait probe](reactor_waits.py) counts `epoll_wait`, `epoll_pwait`
and `epoll_pwait2` calls across the process, including zero-time probes in
the outbound HTTP client. It runs the configured example for one second,
then starts the backend fixture with a peer that accepts a request
and withholds its HTTP response or PostgreSQL startup reply. Each
operation must expire, close the upstream
socket and still let a shutdown mutation finish.

| Blood 0.0.23, release, CPU 12 | `450933e` | `377cd4d` |
|---|---:|---:|
| One second idle | 946 | 1 |
| Stalled HTTP source, 500 ms budget, including startup and shutdown | 952 | 8 |
| Stalled PostgreSQL startup, same budget | 481 | 10 |

The counts measure system calls under `strace`. CPU and latency can vary.
Exact counts depend on scheduling. Use the same script for both builds:

```sh
blood build configured.main --release -o /tmp/configured
blood build backend.main --release -o /tmp/backend
taskset -c 12 python3 -B benchmarks/reactor_waits.py /tmp/configured /tmp/backend
```

The [scheduler tests](../graphql/readiness_tests.blood) also park 10,000
operations in memory and check that a duplicate notification selects one.
The [external consumer](../scripts/scoped-driver.txt) rejects premature
resumption while unrelated HTTP requests, deadlines and disconnects occur.
See [the configured provider contract](../docs/reactor.md#waking-a-configured-operation)
and [live database measurements](postgres.md#pooled-socket-adapter).

### Ordinary application builds

The [standalone comparison](compare_native.py) built a synchronous
application against `450933e` and `377cd4d`. The executables matched
byte for byte within each build mode on this Linux x86-64 toolchain:

| Mode | Bytes | SHA-256 of both executables |
|---|---:|---|
| [Release](events-release.csv) | 847,120 | `3fb8cb866e96951849debb9bbad31b1f86878432cbf92b8a499dcf24a686d011` |
| [Full LTO](events-full.csv) | 867,960 | `cd4f9252ce8ad4abb5c685aedde894dfe8f0658dc54ac52da83cd5f62e2fe717` |

These shared-machine runs overlapped other checks, including work on
the same physical core. Median timing differences across the 17,152,000
operations ranged from −11.81% to +13.26% **with identical binaries**.
Use the hashes to assess code generation for this fixture. The timings
show substantial noise and cannot establish a speed change.

Repeating the 32 pairs per workload on CPU 28 reproduced the same hashes.
Median differences ranged from −0.44% to +0.80% in
[release](events-repeat-release.csv) and −0.63% to +0.69% with
[full LTO](events-repeat-full.csv). Substitute `--cpu 28` and fresh
output names to repeat that run.

```sh
python3 -B benchmarks/compare_native.py 450933e 377cd4d --standalone --ordinary-only \
  --cpu 22 --rounds 32 --inspect-runners --csv local-events-release.csv
python3 -B benchmarks/compare_native.py 450933e 377cd4d --standalone --ordinary-only \
  --cpu 22 --rounds 32 --lto full --csv local-events-full.csv
```
