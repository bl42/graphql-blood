# Cost of mounting GraphQL on Blood HTTP

[Raw samples](mount.csv) · [Runner and offline report](mount.py) · [Server fixture](mount.blood) · [Application example](../examples/greetings/main.blood)

The application now owns the listener and can mount GraphQL alongside
other HTTP routes. To measure that change, we held the GraphQL query,
resolvers and response bytes constant. Only `/graphql` received requests.
The comparison includes the change in schema storage needed by `BoundServer`.
It does not estimate the cost of adding individual routes.

## Results · 26 December 2026

Each cell shows median **server CPU µs/request (requests/s)** over 12 rounds.
The first and last rows represent the previous and current configurations.
The middle rows isolate changes in HTTP dispatch and schema storage.

| Revision | HTTP path | Execution | `{hello}` | 100 posts, ten authors, DataLoader |
|---|---|---|---:|---:|
| `a2ba639` | `serve_with` | Typed | 4.3990 (129,872) | 12.9447 (58,903) |
| `a2ba639` | `serve_with` | Scoped | 4.3440 (131,522) | 13.4535 (58,186) |
| `a2ba639` | `BoundServer` | Scoped | 5.1103 (117,421) | 13.8355 (54,313) |
| `293b226` | `serve_with` | Typed | 4.3420 (133,515) | 12.8315 (63,563) |
| `293b226` | `serve_with` | Scoped | 4.4780 (128,053) | 13.7030 (56,948) |
| `293b226` | `BoundServer` | Scoped | 4.7996 (128,313) | 14.0117 (52,928) |

The full change raised median CPU per request **9.1%** for greetings and
**8.2%** for the nested query. Holding `Execution.Scoped` and `293b226`
constant, switching HTTP paths added 0.32 and 0.31 µs respectively.
`BoundServer` tracks requests across header and body processing and builds
mutable response headers for exchange middleware. `Execution.Scoped` takes
the validated schema from a mutex-protected slot and returns it after execution.
Validation and resolver code run outside the lock.

These are short samples on a shared Linux host. Mounted greetings ranged
from 4.59 to 5.80 µs of server CPU per request; the nested query ranged
from 13.49 to 17.82 µs. The medians describe this run. They are unsuitable
as fixed performance thresholds. For a workload with database reads and
TLS, see the [mounted PostgreSQL feed](proxy.md#mounted-server).

### Repeat

A [second run](mount-repeat.csv) of the same schedule checked 4,870,220 timed
responses and 1,315,009 warmups. Median greeting CPU rose from 4.8786 to
5.3483 µs (+9.6%); DataLoader rose from 15.7150 to 16.4103 µs (+4.4%).
Mounted throughput was 97,916 and 24,586 requests/s respectively. The
different rates on the same host are why we report the two runs separately.

## Execution without HTTP

The [synchronous fixture](compare_native.py) built byte-identical executables
from `a2ba639` and `293b226` in both build modes. Across five queries the
allocation counts and allocated bytes matched, with zero buffer copies.
This check excludes the HTTP listener and reactor.

| Build | Bytes | SHA-256 for both revisions |
|---|---:|---|
| Release | 847,120 | `3fb8cb866e96951849debb9bbad31b1f86878432cbf92b8a499dcf24a686d011` |
| Release, full LTO | 867,960 | `cd4f9252ce8ad4abb5c685aedde894dfe8f0658dc54ac52da83cd5f62e2fe717` |

## Method

* Blood 0.0.23, default release build. The runner uses the same resolver
  definitions from `293b226` in all six builds. The `old` and `new` prefixes
  in the CSV refer to `a2ba639` and `293b226`. `typed` and `scoped` use
  `http.serve_with`; `bound` uses `http.Exchange.FromApp` on `BoundServer`.
  All use `graphql.Production` and a single application thread.
* The Go client uses 16 dedicated loopback HTTP/1.1 connections, a 150 ms
  warmup and a 550 ms timed window. Each pair of rounds uses a seeded
  shuffle followed by the reverse order. Only one server receives traffic
  at a time. The client checks status and JSON for every request and refuses
  timed reconnects. A separate two-request check verifies one batch of ten
  keys per nested query.
* CPU time is the change in Linux `/proc/<pid>/task/*/schedstat` runtime
  across the client invocation, divided by **all** requests including
  warmup. Throughput uses timed requests divided by elapsed wall time.
  Both counters are in nanoseconds in the CSV. The first 144 samples cover
  6,695,118 timed requests and 1,792,531 warmups. Percentage changes use
  unrounded medians.

## Reproduce

The first command checks the archived schedule and counters offline.
To run the experiment, use a checkout containing both commits, Linux,
Python 3.12+, Go 1.27.4 and Blood 0.0.23. Adjust CPU affinity for your host.

```sh
python3 -B benchmarks/mount.py --report benchmarks/mount.csv
python3 -B benchmarks/mount.py --report benchmarks/mount-repeat.csv
python3 -B benchmarks/mount.py --cpu 28 --load-cpus 20-23 --out local-mount.csv
python3 -B benchmarks/compare_native.py a2ba639 293b226 --ordinary-only --rounds 2 --csv local-release.csv
python3 -B benchmarks/compare_native.py a2ba639 293b226 --ordinary-only --rounds 2 --lto full --csv local-full.csv
```
