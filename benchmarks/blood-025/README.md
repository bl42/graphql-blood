# Blood 0.0.25 upgrade

Compared graphql-blood `v0.1.0` (`a74e58d`, Blood 0.0.23) with `5dcc7ac`
(Blood 0.0.25). Both used release builds with Clang 21 on the same Linux
host. Each pair alternated which version ran first. The comparison includes
the compiler, its standard library, the locked packages and the GraphQL
changes needed to compile with them. Times and rates are medians.

**Recommendation:** adopt 0.0.25 for the next release. Ordinary execution
improved in both runs and PostgreSQL improved in the isolated run. Streaming
results were mixed: short requests slowed slightly and eight-listener SSE
p99 increased by 1.57 ms. Keep monitoring these workloads.

## Ordinary execution

The [native driver](../compare_native.py) used the same `--ordinary-only`
fixture for both versions on CPU 6. The [24 pairs per case](native.csv) covered
6,432,000 operations with checked JSON and backend read counts.

| Case | 0.0.23 ns/op | 0.0.25 ns/op | Change |
|---|---:|---:|---:|
| Greeting | 480.8 | 421.4 | −12.36% |
| Titles | 4,149.5 | 4,109.0 | −0.98% |
| Repeated authors, direct | 7,410.7 | 7,182.2 | −3.08% |
| Repeated authors, DataLoader | 7,866.6 | 7,625.9 | −3.06% |
| Unique authors, DataLoader | 10,826.1 | 10,561.5 | −2.44% |

Allocations and allocated bytes matched for every case, with zero buffer
copies. The ordinary executable shrank from 853,008 to 842,656 bytes.
The [repeat](native-repeat.csv) reproduced both executable hashes and
showed 1.46–13.35% lower median times on 0.0.25. The direct and DataLoader
runners had different normalized LLVM definitions across compiler versions.
Neither build emitted named GraphQL streaming methods.

To repeat from the repository root with a full Git history, put Blood
0.0.25 on `PATH` and set `BLOOD_023` to the 0.0.23 executable:

```sh
python3 -B benchmarks/compare_native.py v0.1.0 5dcc7ac --base-blood "$BLOOD_023" \
  --ordinary-only --inspect-runners --cpu 6 --rounds 24 --csv local-native.csv
python3 -B benchmarks/stream_allocations.py --base-blood "$BLOOD_023" > local-allocations.csv
```

## PostgreSQL and streaming

Six pairs per case. Latencies include the complete request. For 4,096-event
SSE they cover the entire subscription. Memory is server peak RSS.

| Workload | Blood | Rate/s | p50 / p95 / p99 ms | MiB |
|---|---|---:|---:|---:|
| PostgreSQL requests | 0.0.23 | 19,646 | 3.186 / 3.509 / 3.624 | 9.29 |
| | 0.0.25 | 20,759 | 3.051 / 3.267 / 3.373 | 9.00 |
| Two-event SSE subscriptions | 0.0.23 | 10,539 | 0.319 / 0.648 / 0.806 | 4.32 |
| | 0.0.25 | 10,422 | 0.316 / 0.655 / 0.810 | 4.14 |
| Multipart queries | 0.0.23 | 12,965 | 0.287 / 0.384 / 0.575 | 4.33 |
| | 0.0.25 | 12,844 | 0.288 / 0.386 / 0.563 | 4.15 |
| SSE events, one listener | 0.0.23 | 241,275 | 71.377 / 77.135 / 79.020 | 8.25 |
| | 0.0.25 | 250,839 | 69.354 / 75.957 / 78.974 | 7.91 |
| SSE events, eight listeners | 0.0.23 | 662,446 | 19.977 / 36.037 / 42.337 | 13.93 |
| | 0.0.25 | 667,791 | 19.932 / 34.024 / 43.911 | 13.19 |

The table uses separate runs of the [database](postgres-repeat.csv) and
[streaming](streams-repeat.csv) workloads. In the [first database run](postgres.csv)
throughput varied from 3,868 to 19,618 requests/s while the [first streaming
run](streams.csv) ran concurrently on separate CPUs. The repeat changed
CPU placement and increased sample length. Compare versions within a run.

- [PostgreSQL driver](../postgres.py): `blood-sockets-loader`, 64 HTTP
  clients, four connections, 100 posts and ten distinct authors. PostgreSQL
  18.7 verified two reads and two session resets per request. After a one
  second warmup, the first run measured two seconds on CPU 15, clients
  10–11 and database 12–14. The repeat measured four seconds on CPU 6,
  clients 8–11 and database 0–3. The newer build led all six repeat pairs.
- [Stream driver](../streams.mjs): `SERVERS=blood ROUNDS=1 BLOOD_THREADS=32
  SERVER_CPUS=0-7`, four clients, fresh driver and server per sample.
  Use `EVENTS=2 SHARDS=1` for SSE and multipart, then `EVENTS=4096` with
  `SHARDS=1` and `SHARDS=8`. The first run used CPUs 8–9 and 4,000 short
  or 32 long operations. The repeat used CPUs 8–11 and 12,000 or 96.
  Short SSE and multipart rates were about 1% lower on repeat. Blood
  0.0.25 still closes each HTTP pull connection.
- [SSE allocation probe](allocations.csv): after one warmup, all 32 requests
  on each build used 17 allocations (8,896 bytes) for the first event and
  five (2,984 bytes) for the second, including SSE framing.
- [WebSocket samples](websocket.csv): the [live client](../../scripts/realtime.mjs)
  ran with `TRIALS=2000 NESTED_TRIALS=800 CHURN=10 BLOOD_THREADS=16
  BLOOD_RT_LOCKDEP=1` on CPUs 0–7. Event throughput was essentially flat
  (16,296 to 16,288/s). Nested queries rose from 7,286 to 7,332.5/s.
  Median time for a ping round across 32 connections rose from 0.505 to
  0.535 ms. Peak RSS through this phase fell from 4,810 to 4,628 KiB.

Run `python3 -B benchmarks/concurrency.py` from the repository root to
verify the archived rounds, operation counts and SQL accounting offline.
