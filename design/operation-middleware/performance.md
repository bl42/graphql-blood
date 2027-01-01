# Operation middleware measurements

[API](README.md) · [Raw samples](measurements.csv) · [Driver](../../benchmarks/middleware.py) · [Controls](../../benchmarks/middleware.blood) · [Plugin cases](../../benchmarks/scopes.blood)

Blood 0.0.25, release builds, Linux x86-64, AMD Ryzen AI Max+ 395, pinned to CPU 6. Median elapsed **nanoseconds per operation** across 36 rounds. Each round rotates the order of three binaries: [v0.6.1](https://github.com/bl42/graphql-blood/tree/a50957a40a0f1eb6a29d7d3f5dc2cdd30205f137), the same controls on v0.7.0, and the v0.7.0 plugin cases. The CSV labels the two v0.7.0 binaries `tree`. All 29,880,000 timed calls check the status and exact body.

## Existing callers

| Same API on both revisions | v0.6.1 | v0.7.0 | Change | Allocations / bytes per op (before → after where changed) |
|---|---:|---:|---:|---:|
| `Execution.Typed`, no cache | 678.27 | 678.45 | <0.1% | 6 / 4,848 |
| `Execution.Typed`, plan hit | 332.33 | 328.31 | −1.2% | 3 / 600 |
| `Execution.Scoped`, no cache | 777.41 | 778.36 | +0.1% | 6 / 4,848 |
| `Execution.Scoped`, plan hit | 445.23 | 458.02 | +2.9% | 3 / 600 |
| `ResponseCache.Typed`, plan and response hit | 594.12 | 552.61 | −7.0% | 8 / 1,504 → 2 / 464 |
| `ResponseCache.Typed`, response hit without document cache | 911.55 | 860.17 | −5.6% | 11 / 5,752 → 5 / 4,712 |
| `Execution.Federated`, mutation | 2,991.81 | 3,003.73 | +0.4% | 51 / 20,472 |

The first middleware build took 10% longer on the combined plan and response hit. Two changes address that cost. Plan lookup now copies the cached program directly into the caller's slot. Response caching validates the complete JSON envelope with a cursor and builds short cache keys on the stack. Larger keys use a buffer sized for the escaped JSON. The key format, TTL, identity and invalidation rules are unchanged.

In the release run, the combined hit took 42 ns less than v0.6.1. With only a plan cache, `Execution.Scoped` still took 13 ns longer. Changes to how the schema moved through the mutex and to inlining failed to recover that cost, so those experiments were left out.

## Opting in

`Production.WithMiddleware` with `ExecutionScope.Typed` uses the reusable server schema slot. Its matching control is `Execution.Scoped`. The **extra** column compares against the v0.7.0 control in the same row, isolating the cost of opting in from changes to existing callers.

| Workload | v0.7.0 control | With middleware | Extra | Allocations / bytes with middleware |
|---|---:|---:|---:|---:|
| No cache, pass through | 778.36 | 808.37 | +30 ns / 3.9% | 6 / 4,848 |
| Plan hit, pass through | 458.02 | 489.42 | +31 ns / 6.9% | 3 / 600 |
| Plan hit, root authorization and metrics | 458.02 | 528.49 | +70 ns / 15.4% | 3 / 600 |
| Plan and response hit, root authorization and metrics | 552.61 | 565.30 | +13 ns / 2.3% | 2 / 464 |
| Federated mutation, request binding, authorization and strict routing | 3,003.73 | 3,080.67 | +77 ns / 2.6% | 54 / 20,784 |

The typed query returns one integer (`query Read {stock}`). Each case warms up for 2,000 calls, then measures 50,000 `Handler.run` calls. `response` has a warm document cache. `response-no-plan` validates the query on every call. Both use a warm in-memory response store. A response hit still computes a key and checks the cached JSON; resolving this trivial field from a plan is cheaper. The single declared name fits inline.

The [issue #3](https://github.com/bl42/graphql-blood/issues/3) mutation uses two declared roots, a skipped fragment field, a variable and a merged execution plan with one included write. It runs 10,000 timed calls per round after 2,000 warmups. The new path reuses a parsed template, installs per-request grants and checks the coerced ID against an allowed shard. It adds three allocations and 312 bytes. The resolver echoes its arguments. There is no database, network, real commit or concurrent contention in these measurements. They estimate local execution cost only.

## Reproduce

Run from the repository root with the `v0.6.1` tag available. Pick an allowed idle CPU and a fresh output path:

```sh
python3 -B benchmarks/middleware.py --cpu 6 --rounds 36 --csv middleware-samples.csv
```

CPU frequency, code layout and system load affect these short measurements. The CSV records total elapsed time, heap allocations and allocated bytes for each timed loop. Divide each by `operations` before taking the median.
