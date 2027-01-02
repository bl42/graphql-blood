# Scalar coercion performance

Across 36 rounds the four existing workloads took **0.7–1.8% longer** than on [v0.7.0](https://github.com/bl42/graphql-blood/tree/bea81a43f6ac870ad5312f408826d25798e065df). Each retained the same allocation count and byte total. On the new SDL server, opting into trimming added **50 ns per plan hit** and one 392-byte allocation for the provider's list.

## Existing applications

Median nanoseconds per operation. Both revisions use the same [controls](../../benchmarks/scalar_controls.blood) and `Production` settings.

| Executor | v0.7.0 | v0.8.0 | Change | Allocations / bytes per operation, both |
| --- | ---: | ---: | ---: | ---: |
| `Execution.Manual`, uncached | 1,935.72 | 1,949.75 | +0.7% | 31 / 9,232 |
| `Execution.Manual`, plan hit | 1,216.96 | 1,234.35 | +1.4% | 27 / 4,112 |
| `Execution.Scoped`, typed, uncached | 773.15 | 787.27 | +1.8% | 6 / 4,848 |
| `Execution.Scoped`, typed, plan hit | 443.84 | 447.18 | +0.8% | 3 / 600 |

The manual query measures `length(text:$text)`, `length(text:"  desk  ")` and `label`. Standard execution returns lengths 8 and 8 and preserves spaces in the label. The typed query reads `stock` and returns 42. A plan hit uses `DocumentCache.Memory(8)`; the manual operation still binds the variable and both queries still run their resolvers.

## Cost of opting in

The [policy](../../benchmarks/scalar_hooks.blood) trims supplied `String` variables and returned strings. The checked result has lengths 4 and 8 and the label `"desk"`. Each row compares **v0.8.0 against itself** on the same executor.

| Executor | Standard, ns | Trim, ns | Difference | Allocations / bytes with trim |
| --- | ---: | ---: | ---: | ---: |
| `Execution.Manual`, uncached | 1,949.75 | 2,002.62 | +2.7% | 31 / 9,232 |
| `Execution.Manual`, plan hit | 1,234.35 | 1,269.88 | +2.9% | 27 / 4,112 |
| `Execution.Sdl`, uncached | 2,031.70 | 2,114.44 | +4.1% | 32 / 9,624 |
| `Execution.Sdl`, plan hit | 1,321.60 | 1,371.78 | +3.8% | 28 / 4,504 |

`Execution.Sdl` with `ScalarCodecs.Standard` adds 82–87 ns to the prebuilt manual baseline with identical allocations. It borrows a reusable schema and recreates the provider list per operation. The trimming policy uses one entry. Using `Production.WithMiddleware` and `ExecutionScope.Sdl` with that policy and a plan hit took 1,410.63 ns (29 allocations, 4,568 bytes), including collection of declared roots.

## Reproduction

Blood 0.0.25, Linux x86-64, AMD Ryzen AI Max+ 395, release builds pinned to logical CPU 6. The [runner](../../benchmarks/middleware.py) rotates three binaries each round: v0.7.0 controls, v0.8.0 controls and v0.8.0 opt-in cases. The [raw CSV](samples.csv) labels both v0.8.0 binaries `tree`. After 2,000 warmups per case and round, each manual case runs 12,000 times and each typed case 50,000 times. All **11,952,000** timed operations check status and exact response bytes.

```sh
BLOOD_TOOLCHAIN=0.0.25 python3 -B benchmarks/middleware.py --scalars --cpu 6 --rounds 36 --csv local-samples.csv
```

Use a fresh output path and an idle physical core, including its SMT sibling. The timings cover in-process `Handler.run` on short strings with no overlapping requests. They exclude startup, HTTP, database work and the extra schema copy used on overlap. Small timing differences can vary by build and machine.
