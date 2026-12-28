# Interruptible backend reads

## Typed DataLoader providers

The [typed example](../examples/backend/batches.blood) uses
`graphql.Reactor` on an application-owned `http.BoundServer`, a custom HTTP title loader and a built-in
PostgreSQL author loader. Its test-only header selects a delay. The direct
source methods deliberately return errors in this reactor-only fixture.
Applications supporting direct execution should provide synchronous
implementations as well. See [the source contract](reactor.md#typed-dataloader-on-the-reactor).

* Allocate `graphql.HttpBatches.new(capacity,max_bytes)` per listener.
  `pool.poll(job,config,prepare)` runs `prepare` once on admission and
  returns `None` until a complete UTF-8 response is available. Supply
  a pre-resolved `http.PreparedOpen`. Keep URL generation and destination
  policy under application control. The fixture uses fixed loopback addresses
  and a fixed set of URL-safe keys.
* `graphql_pg.ReadBatches.new(capacity)` accepts `pool.poll(job,config,sql,bind)`.
  Build parameters in `bind` once, using the pending keys. By default each
  batch opens a new connection. Use `ReadBatches.new(capacity,true)` to
  reuse connections on a single listener. `new` and `queued` accept only
  `127.0.0.1` with `.Disable`. For [verified TLS](#verified-postgresql-tls)
  use `ReadBatches.verified`. In all modes, use a read-only PostgreSQL role,
  a server-side statement timeout and trusted, parameterized reads.
* Reuse pins the first connection's host, port, database, user, password
  and TLS policy. Use separate pools for different database identities.
  Close and recreate the pool to rotate credentials. A successful read
  waits for an idle transaction, `DISCARD ALL` and a second idle response.
  This clears session settings and prepared statements. A failed read,
  cancellation or incomplete reset closes the connection. A stale socket
  can fail one request; the adapter never replays a query. Idle connections
  stay open until used again or until the pool closes.
* By default both return `OVERLOADED` before submitting excess work.
  `ReadBatches.queued(4,16,true)` allows four reusable leases and up to sixteen waiting
  batch IDs in arrival order. The operation retains its keys, deadline and
  policy. Supply the same SQL, configuration and parameter builder on each
  poll. `bind` runs once when a lease becomes available. Cancelling a waiting
  batch removes its ID without opening a socket or sending a query. The queue
  uses ordered removal, so keep the limit small.
  `pool.notifications(mut ready)` wakes queued operations in order as
  leases become available. Other sources in the same operation can independently
  wake it while the database batch is queued.
* Map errors to
  the affected keys, call `pool.cancel(id)` from the source's cancellation
  method and close the pools after the listener stops. PostgreSQL cancellation
  uses a second socket: call `pool.tick()` in `ReactorHandler.tick()` so
  cleanup continues after the client leaves. Retiring reads count against
  capacity. The typed scheduler owns operation deadlines and disconnects.
  Forward `ReactorHandler.waiting(operation,mut wait)` to both pools and
  `ReactorHandler.notifications(mut ready)` to the database pool. The
  [fixture](../examples/backend/batches.blood) shows how to combine them.
  Connections, TLS and query I/O use read and write readiness. Buffered
  rows get another turn immediately. See [provider notifications](reactor.md#waking-a-configured-operation).
* `blood build backend.main --release -o /tmp/backend` followed by
  `python3 -B scripts/backend.py /tmp/backend --batches-only` runs the
  live test with one Blood thread and a private PostgreSQL cluster. It
  checks overlapping reads, duplicate keys, reordered SQL rows, overload,
  selective disconnect, timeout, subsequent admission, session reset,
  changed credentials and database termination. At shutdown the test holds
  four PostgreSQL leases, two queued reads and a stalled HTTP request.
  It checks that a reader cannot stop the service, an operator can, the
  upstream socket closes and no reader sessions remain in PostgreSQL.
  The fixture's `shutdown` mutation and viewer
  header are test controls; keep them out of deployed schemas.
  Set `BATCH_ABORTS=1000` for a longer disconnect run. On PostgreSQL 18.7,
  a query for 1,024 distinct authors exceeded its 500 ms deadline with
  one message per turn. Bounded draining completed the same query in
  26 ms in one local release run, including connection setup.
  Add `--https` to run the same checks with a verified TLS 1.3 client.
  `python3 -B scripts/backend.py /tmp/backend --https --tls` also verifies
  the PostgreSQL connection, including encrypted cancellation. The two
  hops use independent test identities. See [native HTTPS](reactor.md#native-https).

### Recovery under load

The [live driver](../scripts/backend.py) terminates one active PostgreSQL
session with all four leases occupied and both queue positions taken.
The interrupted request must report a read failure. A queued request
changes `search_path` on the replacement connection. A second queued
request with a different database role or password must be rejected.
The next reader must see the normal author rows on that same replacement
connection. PostgreSQL must count exactly two author queries. The driver
then disconnects the three remaining clients and checks that their slow
queries stop before the next round.

CI runs three rounds per configuration. To repeat against a private,
temporary PostgreSQL cluster with lock checking and AddressSanitizer:

```sh
blood build backend.main --release --asan -o /tmp/backend-asan
BLOOD_RT_LOCKDEP=1 RECOVERY_ROUNDS=100 BATCH_SAMPLES=1000 \
  python3 -B scripts/backend.py /tmp/backend-asan --batches-only
BLOOD_RT_LOCKDEP=1 RECOVERY_ROUNDS=30 \
  python3 -B scripts/backend.py /tmp/backend-asan --https --tls
```

## Verified PostgreSQL TLS

Before starting the listener, resolve a trusted database address and read the
PEM CA bundle. Use the certificate's DNS name for `config.host`, even when
dialing a local address. For example, given a `pg.Config` with credentials,
a `std.sys.SocketAddr` named `addr` and a byte slice `ca_pem`:

```blood
config.host = "db.example.org"
config.sslmode = .VerifyFull
let db = graphql_pg.ReadBatches.verified(config,addr,ca_pem,4,16)?
```

This creates up to four reusable sessions and allows sixteen waiting batches
(default zero). The port must equal `config.port`. The pool pins the address,
DNS name, trust roots and connection identity. Recreate it to rotate any of
them. `ReadBatches.poll`, `tick` and `close` now require `std.sys.Clock`
along with the network, poll, randomness and disconnect layers, including
for local pools. `PollRead.local` and its standalone `poll` retain their
previous effect requirements. The resolver declarations are unchanged.

The server must accept PostgreSQL's SSLRequest. Startup and cancellation
both wait for a verified TLS handshake, with no plaintext fallback. Each
cancel uses a new connection to the same endpoint and keeps the old socket
until the packet is sent or cleanup fails. Allow up to 250 ms for best-effort
TLS cancellation (25 ms on local TCP). Closing the original connection alone
can leave SQL running. Certificate verification and SCRAM use the listener
thread. Blood's native TLS and cryptography are unaudited; this feature is
for alpha testing. It covers the database connection only. The example's
HTTP listener still uses plain loopback HTTP.

With OpenSSL and PostgreSQL tools on `PATH`, run
`python3 -B scripts/backend.py /tmp/backend --tls`. The driver generates
temporary certificates, verifies TLS 1.3 through `pg_stat_ssl`, rejects a
refused upgrade, wrong DNS name and unrelated issuer, and checks that a
stalled handshake allows other requests to finish before timing out. It
also exercises the same reuse, reset, cancellation and shutdown cases as
local TCP, including shutdown with four active queries.

## Worker cancellation

Create one `graphql.InFlight.begin(kind, request.settings.budget, [.Query])` after selecting the operation and installing trusted settings. Pass this value to the resolver layer and all batches in that operation. Its monotonic deadline starts at construction and never restarts between calls. Use the same operation kinds as your GraphQL cancellation layer. Omitted kinds disable disconnect detection; timeouts remain independent. A selected mutation can stop midway through execution. Cancellation cannot undo a committed write.

Provide `graphql.WorkerPeer.Signal(peer)` in a configured worker or `graphql.Delivery.Signal(output)` in a realtime operation. `graphql.Disconnect.Flag(flag)` accepts an application-owned atomic disconnect flag, and `graphql.Disconnect.Never` supports deadlines alone. These shareable signals avoid passing a raw descriptor to a background task. `InFlight.reason()` is available to other backend adapters.

Use native `std.tasks.PoolTasks` with spare capacity for a watcher per concurrently monitored read. Set finite client and server timeouts even with disconnect monitoring. `work.fetch(request, config)?` uses Blood's `http.ClientRequest`, `http.StreamConfig` and streaming cancellation token. The default policy denies cleartext and private IPs. The [loopback fixture](../examples/backend/main.blood) deliberately permits both. DNS and setup phases have their own timeout boundaries. The watcher checks every 2 ms; the HTTP client can wait up to a further 50 ms per cancellation slice.

The optional `graphql_pg` package at `plugins/postgres` exposes `graphql_pg.query(mut conn, config, work, sql, params, statement)?`. Exclusively lease a direct PostgreSQL connection and use the same server, database and role for `config`. The watcher connects only on cancellation and invokes `pg_cancel_backend` for the active statement. The caller drains the protocol and joins the watcher before returning the lease. Avoid transaction-pooling proxies. Configure `statement_timeout` on the database role: loss of control connectivity, insufficient privileges or a signal arriving before dispatch can leave the original query running. Discard a damaged connection and roll back failed transactions before reuse.

Unmonitored reads dispatch directly. The ordinary GraphQL listener installs none of these layers. If the scheduler tries to run a watcher inline on the caller, the adapter returns `OVERLOADED` before starting the read. Run `blood build backend.main --release -o /tmp/backend` then `python3 -B scripts/backend.py /tmp/backend` with PostgreSQL tools on PATH. The driver starts a private database and a stalled HTTP server, checks both deadline and disconnect paths and reuses the database connection after interruption.

## Scheduling independent PostgreSQL reads

```blood
let reads = graphql_pg.Schedule.new(8,128)?
for key in keys {
    let _ = reads.add("SELECT name FROM authors WHERE id=$1",[pg.Param.text(key)],1)?
}
let results = graphql_pg.run(mut conn,config,work,move reads)?
```

Use this inside a batch resolver with one exclusively leased connection. The first limit is statements per Sync (1–256), the second is reads per queue (1–65,536). `add` returns a stable zero-based result position. The optional last argument identifies a prepared statement. Overflow returns `OVERLOADED` before dispatch. Repeated keys retain separate positions; deduplicate in the loader if appropriate. Each result is a `pg.PipelineResult`; map `Error` and `Aborted` to safe field errors. A statement error aborts the rest of its chunk. Subsequent independent chunks proceed in autocommit mode. Use separate schedules per operation and mutation subtree. Only enqueue trusted, independent read statements; the adapter does not parse SQL or enforce read-only permissions. Use a read-only database role.

The live driver checks mid-pipeline errors, recovery, ordering and a shared deadline across two chunks. In one PostgreSQL 17.12 loopback run, 10,000 checked `SELECT $1::text` reads took 87.9 ms at depth 1, 22.6 ms at depth 8 and 15.7 ms at depth 32. The 75 ms interruption tests closed the stalled HTTP socket in about 100 ms and cancelled `pg_sleep(3)` in 80–83 ms. These are local adapter measurements and exclude GraphQL parsing.
