# A paginated feed behind an HTTPS reverse proxy

[Runner](proxy.py) · [Raw samples](proxy.csv) · [Database seed](postgres/seed.sql)

## Results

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

Blood 0.0.23 already provides
[`BoundServer.run_tls`](https://github.com/anomalyco/blood/blob/f3fc22cb0beab5bef698feaf274a7d472deb61af/pkg/http/server/server.blood#L934-L947)
for HTTP/1.1 over TLS 1.3. The configured GraphQL listener currently drives
the HTTP reactor directly. A shared-loop integration can let Blood own TLS,
use `WorkerLane` for requests and responses, and use
[`PipeLane`](https://github.com/anomalyco/blood/blob/f3fc22cb0beab5bef698feaf274a7d472deb61af/pkg/http/server/pipe.blood#L73-L119)
to register upstream sockets and deadlines. That lane also serves HTTP
proxy streams and uses a [private event tag](https://github.com/anomalyco/blood/blob/f3fc22cb0beab5bef698feaf274a7d472deb61af/pkg/http/server/exchange.blood#L1551-L1579).
A stable integration needs to address both constraints, cancellation and
graceful drain. Blood TLS is unaudited. All four applications
in the comparison below use the same external TLS termination.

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

Use Linux with Blood 0.0.23, Go 1.27.4, Node 22.24.0, npm, Rust 1.99.1,
PostgreSQL 18.7 with `pg_stat_statements`, nginx 1.30.8 with the HTTP SSL
module, OpenSSL and Python 3.11+. The runner creates a temporary local
database, certificate and private key. Run as an unprivileged user.

```sh
python3 -B benchmarks/proxy.py --check
python3 -B benchmarks/proxy.py --out local-proxy.csv
python3 -B benchmarks/proxy.py --report benchmarks/proxy.csv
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
