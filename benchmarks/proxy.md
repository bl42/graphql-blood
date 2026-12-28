# A paginated feed behind an HTTPS reverse proxy

[Runner](proxy.py) · [Run 1](blood-025/feed.csv) · [Run 2](blood-025/feed-repeat.csv) · [Database seed](postgres/seed.sql)

## Four-server comparison

28 December 2026, [v0.2.0](https://github.com/bl42/graphql-blood/releases/tag/v0.2.0).
Each cell shows **requests/s (p99 ms)**, taking the median of six rounds
for each metric. The two runs covered 1,417,237 timed responses, 690,307
warmups, 4,010,387 SQL reads and 2,718,494 session resets. The driver
detected no reconnects during measurement.

| Server | Path | 1 client | 16 clients | 64 clients |
|---|---|---:|---:|---:|
| graphql-blood · Blood 0.0.25 | HTTP | 7,137 (0.255) | 18,554 (1.084) | 18,509 (4.079) |
| async-graphql 7.2.1 | HTTP | 947 (1.397) | 4,044 (5.390) | 3,182 (29.420) |
| Juniper 0.18.0 | HTTP | 1,812 (0.733) | 2,074 (10.219) | 1,710 (51.769) |
| Apollo Server 6.0.1 | HTTP | 1,288 (4.158) | 1,271 (37.618) | 708 (144.205) |
| graphql-blood | nginx HTTPS | 5,533 (0.326) | 17,464 (1.154) | 17,409 (4.401) |
| async-graphql | nginx HTTPS | 906 (1.472) | 3,993 (5.573) | 3,095 (28.958) |
| Juniper | nginx HTTPS | 1,700 (0.832) | 2,120 (9.690) | 1,662 (53.608) |
| Apollo Server | nginx HTTPS | 1,234 (4.268) | 1,268 (36.391) | 704 (134.381) |

At 64 clients, the two direct HTTP runs had medians of 18,304 and 18,713
requests/s for Blood. Both runs count equally. See [latency, ranges and
peak RSS](../PERFORMANCE.md) and [reproduction](blood-025/README.md#four-server-comparison).

### Before typed streaming

27 December 2026, `feature/native-providers-cache-stream-scalars`, based on
[`d57423e`](https://github.com/bl42/graphql-blood/commit/d57423e1b39a63efec4f294c030391043dbbb924).
The fixture uses the existing DataLoader implementation. The optional
response cache, lazy streams and scalar codecs are disabled.
Two runs of three rounds each covered 1,368,854 timed requests, 660,444
warmups, 3,875,376 SQL reads and 2,578,373 resets. The [27 December
table](../PERFORMANCE.md#four-graphql-servers-on-the-same-postgresql-feed--27-december-2026)
combines all six rounds for every server.

| Blood HTTP clients | Previous requests/s | Run 1 | Run 2 | Combined p99 (ms) | Combined peak RSS (MiB) |
|---|---:|---:|---:|---:|---:|
| 1 | 6,951 | 5,266 | 7,142 | 0.511 | 5.5 |
| 16 | 17,959 | 17,986 | 17,843 | 1.110 | 6.6 |
| 64 | 17,774 | 17,746 | 17,846 | 4.243 | 9.9 |

At 64 clients, median HTTP throughput across the six rounds changed by
+0.03% and p99 went from 4.271 to 4.243 ms. Both throughput medians fall
within the range of the earlier three rounds. With one client all four
servers slowed in run 1, then returned close to baseline in run 2. The
first run began while package verification was outstanding. Both runs
are included. The shared host and short samples limit conclusions about
small changes or the cost of actually using an optional feature.

### Baseline before optional features

27 December 2026, `d57423e`.
The Blood fixture uses `http.BoundServer` and the single-threaded GraphQL
reactor. All four stacks serve the [same mix of 100-post pages](#workload)
from a warm PostgreSQL database on an AMD Ryzen AI MAX+ 395.

Each cell gives **requests/s (p99 latency in ms)**. Both values are medians
over three rounds. Higher throughput and lower latency are better.

| Server | Path | 1 client | 16 clients | 64 clients |
|---|---|---:|---:|---:|
| graphql-blood · Blood 0.0.23 | HTTP | 6,951 (0.279) | 17,959 (1.104) | 17,774 (4.271) |
| async-graphql 7.2.1 | HTTP | 952 (1.389) | 4,056 (5.336) | 3,480 (25.216) |
| Juniper 0.18.0 | HTTP | 1,801 (0.744) | 2,077 (9.854) | 1,719 (49.295) |
| Apollo Server 6.0.1 | HTTP | 1,339 (3.941) | 1,295 (38.744) | 721 (135.291) |
| graphql-blood | nginx HTTPS | 5,562 (0.323) | 16,924 (1.173) | 16,771 (4.554) |
| async-graphql | nginx HTTPS | 913 (1.470) | 3,972 (5.604) | 3,333 (29.068) |
| Juniper | nginx HTTPS | 1,677 (0.787) | 2,059 (9.907) | 1,650 (52.666) |
| Apollo Server | nginx HTTPS | 1,277 (4.326) | 1,318 (35.536) | 723 (144.151) |

The 72 samples covered 697,339 timed responses and 339,380 warmups.
PostgreSQL recorded 1,976,914 reads and 1,320,813 session resets.
At 64 clients, async-graphql averaged 2.108 author queries per nested
request over HTTP and 2.106 through nginx. Blood, Juniper and Apollo each
issued one. The client checked every response and observed no reconnects.

### Peak application memory

Median peak resident set size (MiB) across three rounds. After the client
finishes, the runner reads Linux `VmHWM` from `/proc/<pid>/status` for the
application process. This includes the runtime, startup and warmup. PostgreSQL,
nginx and the client run in separate processes and are excluded.

| Server | HTTP · 1 client | HTTP · 16 clients | HTTP · 64 clients | nginx HTTPS · 64 clients |
|---|---:|---:|---:|---:|
| graphql-blood | 5.6 | 6.7 | 10.0 | 10.0 |
| async-graphql | 7.9 | 14.2 | 28.9 | 29.1 |
| Juniper | 7.0 | 13.6 | 34.5 | 34.6 |
| Apollo Server | 177.1 | 194.8 | 236.4 | 248.5 |

The [first run](mounted-comparison.csv) recorded throughput and latency
only. The two baseline tables use the [repeat with memory measurements](mounted-memory.csv).

## Mounted server

The [26 December run](mounted-https.csv) at `293b226` uses the application's
`http.BoundServer` and the GraphQL reactor on one thread. This is the mixed
PostgreSQL feed described [below](#workload). For the CPU cost of changing
HTTP dispatch with in-memory resolvers, see the [mount comparison](mount.md).

Each cell shows median **requests/s (p99 ms)** across three rounds. Both
HTTPS paths verified the server certificate. nginx had its own CPU.

| Path | 1 client | 16 clients | 64 clients |
|---|---:|---:|---:|
| Direct HTTP | 1,954 (6.059) | 14,527 (2.072) | 15,543 (6.705) |
| nginx HTTPS | 2,769 (2.490) | 12,103 (4.495) | 12,399 (9.019) |
| Native HTTPS | 3,652 (1.565) | 12,777 (3.055) | 12,930 (8.131) |

All 27 samples passed the response and SQL checks: 495,481 timed requests,
244,560 warmups, 1,332,104 reads and 1,332,104 session resets. Every nested
request issued exactly one author query. The shared host was particularly
variable at low concurrency: one-client native HTTPS ranged from 686 to
4,833 requests/s. Use these figures as a snapshot of the mounted application.
The spread prevents a reliable TLS ranking or a comparison across dates.

## Earlier four-server results

These [earlier samples](proxy.csv) predate the move to `http.BoundServer`.

Blood served **17,680 requests/s at 4.329 ms p99** through nginx with 64
clients. Direct HTTP reached 18,536 requests/s at 4.274 ms p99. Throughput
was 4.6% lower through nginx at that concurrency and 21.8% lower at one
client. The single-client median latency rose from 0.136 to 0.174 ms.

Cells show median **requests/s (p99 ms)** across three runs. The application
had one CPU. nginx ran on a separate CPU for the HTTPS cases.

| Server | Path | 1 client | 16 clients | 64 clients |
|---|---|---:|---:|---:|
| Blood | nginx HTTPS | 5,509 (0.335) | 17,686 (1.137) | 17,680 (4.329) |
| async-graphql 7.2.1 | nginx HTTPS | 908 (1.459) | 3,978 (5.721) | 3,306 (27.766) |
| Juniper 0.18.0 | nginx HTTPS | 1,700 (0.811) | 1,982 (10.643) | 1,661 (53.180) |
| Apollo Server 6.0.1 | nginx HTTPS | 1,211 (4.304) | 1,280 (36.355) | 670 (142.204) |
| Blood | HTTP | 7,044 (0.273) | 18,789 (1.065) | 18,536 (4.274) |
| async-graphql | HTTP | 947 (1.403) | 4,070 (5.186) | 3,493 (25.602) |
| Juniper | HTTP | 1,813 (0.737) | 2,103 (10.348) | 1,562 (87.202) |
| Apollo Server | HTTP | 1,327 (4.341) | 1,294 (36.898) | 707 (145.944) |

The 72 samples cover 701,799 timed requests and 342,246 warmups.
PostgreSQL recorded 1,989,627 reads and 1,337,996 session resets.
With 64 clients behind nginx, async-graphql issued 2.085 author queries
per nested request on average. The other three issued one. This difference
matters when comparing throughput. These short runs on a shared Linux host
measure each stack with the settings below; small differences and tail
latencies can vary. No production traffic was replayed.

## Native HTTPS

The [first run](native-https.csv) and [repeat](native-https-repeat.csv)
compare three transports on the same configured Blood application at
`e448729` with the benchmark fixture in this directory. The table gives
median **requests/s (p99 ms)** across six samples per cell. Each sample
has its own p99. Both encrypted paths verified a temporary certificate.
Native TLS runs on the application's CPU. nginx has an additional CPU.

| Path | 1 client | 16 clients | 64 clients |
|---|---:|---:|---:|
| Direct HTTP | 5,837 (0.624) | 14,716 (4.094) | 11,158 (24.033) |
| nginx HTTPS | 4,666 (0.878) | 13,528 (6.467) | 14,126 (14.877) |
| Native HTTPS | 5,799 (0.445) | 13,681 (3.481) | 10,519 (18.829) |

The 54 samples checked 1,075,205 timed requests, 553,846 warmups,
2,932,350 SQL reads and as many session resets. Native HTTPS accounted
for 348,855 timed requests. Variance was large on this shared host:
at 64 clients native HTTPS ranged from 2,557 to 14,830 requests/s and
direct HTTP from 2,528 to 17,361. Treat these results as evidence of
working concurrent transports. They cannot establish a precise TLS cost
or rank the transports reliably. The earlier four-server measurements
above were collected separately.

In a separate Linux `strace` run with 16 HTTPS clients, 2,676 of 6,746
waits delivered client and PostgreSQL events together from one epoll
descriptor. No wait requested 1 ms. `--native --check` also exercises a
single HTTPS client with the worker-backed provider to check completion
wakeups without other client traffic. [The stall diagnostic](reactor_waits.py)
checks that an unrelated HTTPS operation completes while a backend is
stalled and that the execution deadline closes the backend socket.

### Disabled HTTPS

We built the `1e25598` synchronous fixture (using `ordinary_fixture` in
[compare_native.py](compare_native.py)) and its HTTP-only PostgreSQL
fixture against `1e25598` and `e448729` with Blood 0.0.23. Each executable
was byte-identical across the two revisions. The synchronous binaries
were 847,120 bytes in release and 867,960 with full LTO. The PostgreSQL
binaries were 3,477,752 and 3,381,440 bytes respectively. These checks
cover applications that do not reference the native TLS entry point in those revisions. The
comparison server in this directory includes both modes in one executable.

## Where TLS ends

Terminating TLS in front of an application is a supported deployment model.
[Cloud Run](https://cloud.google.com/run/docs/container-contract)
terminates TLS before delivering requests to the container.
[AWS Application Load Balancers](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/create-https-listener.html)
can terminate HTTPS at the listener. [Kubernetes Gateway API](https://gateway-api.sigs.k8s.io/guides/tls/)
supports termination, passthrough and a separate TLS connection to the
backend. These examples establish deployment options; they don't tell us
what fraction of GraphQL installations choose each one.

For this comparison nginx terminates verified TLS 1.3. The app and database
connections stay on loopback, in plaintext. Don't expose either port to an
untrusted network. Cross-host deployments need a separate decision about
encryption and peer authentication on each hop. Direct HTTP is the control.
The difference includes the extra proxy hop, buffering and connection reuse
as well as encryption.

The [native HTTPS listener](../docs/reactor.md#native-https) uses Blood 0.0.23's
[`BoundServer.run_tls`](https://github.com/anomalyco/blood/blob/f3fc22cb0beab5bef698feaf274a7d472deb61af/pkg/http/server/server.blood#L934-L947)
for HTTP/1.1 over TLS 1.3. Blood TLS is unaudited. All four applications
in the original comparison use the same external TLS termination.

## Workload

The [driver](client.go) rotates through 500 shuffled, nonoverlapping
100-post pages. Clients start at different offsets. For each five requests,
one selects titles, three select titles and ten recurring authors per page,
and one selects titles and 100 distinct authors. The cursor variable
selects a cohort and starting position in the same indexed PostgreSQL table.

```graphql
query Feed($cursor: String!) {
  posts(cursor: $cursor) {
    title
    author { name }
  }
}
```

Each server uses a four-connection pool, parameterized page reads, and
request-local DataLoader batching. Blood uses the single-threaded configured
socket reactor, a validated document cache and `DISCARD ALL` after each
read. Apollo and the Rust servers use their existing drivers and prepared
statement caches. Juniper uses the `dataloader` crate; async-graphql uses
its default batch delay. Both Rust servers use single-thread Tokio and Axum.
Framework validation, caching, scheduling and pool policies affect results.

The client checks status and JSON bytes on every response, including warmup.
PostgreSQL statement counters must match the page and row totals. Each nested
selection must fetch its distinct authors; the checker allows extra batches
and repeated keys when a scheduling window splits a batch. Blood must issue
exactly one author read per nested selection and one reset per read.

## Reproduce

Use Linux with Blood 0.0.25, Go 1.27.4, Node 22.24.0, npm, Rust 1.99.1,
PostgreSQL 18.7 with `pg_stat_statements`, nginx 1.30.8 with the HTTP SSL
module, OpenSSL and Python 3.11+. The runner creates a temporary local
database, certificate and private key. Run as an unprivileged user.

```sh
python3 -B benchmarks/proxy.py --check
python3 -B benchmarks/proxy.py --out local-proxy.csv
python3 -B benchmarks/proxy.py --report benchmarks/blood-025/feed.csv benchmarks/blood-025/feed-repeat.csv
python3 -B benchmarks/proxy.py --report benchmarks/features-memory.csv benchmarks/features-repeat.csv
python3 -B benchmarks/proxy.py --report benchmarks/mounted-memory.csv
python3 -B benchmarks/proxy.py --report benchmarks/mounted-comparison.csv
python3 -B benchmarks/proxy.py --report benchmarks/proxy.csv
python3 -B benchmarks/proxy.py --native --check
python3 -B benchmarks/proxy.py --native --out local-native.csv
python3 -B benchmarks/proxy.py --native --report benchmarks/mounted-https.csv
python3 -B benchmarks/proxy.py --native --report benchmarks/native-https.csv benchmarks/native-https-repeat.csv
```

The full run pins PostgreSQL to CPUs 0–3, nginx to 5, the driver to 8–11
and one application at a time to 13. These are separate physical cores on
the test host. Adjust affinity in the runner for other layouts. The timed
window lasts two seconds after a one-second warmup, with one persistent
HTTP/1.1 connection per closed-loop client. The driver rejects reconnects,
redirects and unverified TLS. The runner randomizes server and transport
order within each of three rounds at each concurrency. The sample includes
warm connections and hot data; it excludes handshake cost, WAN latency,
authentication, writes and cold starts.
