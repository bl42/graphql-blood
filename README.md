# graphql-blood

A native [Blood](https://github.com/anomalyco/blood) GraphQL server inspired by Apollo Server. Write a schema in Blood, provide a resolver layer, and run the same operation in a test or over HTTP. No Node.js runtime.

**Experimental.** Since [0.0.1](https://github.com/bl42/graphql-blood/tree/v0.0.1), the development branch has added typed services, validated schema construction and request-scoped `Context` in place of the old `context` fields. See [compatibility and testing](COMPATIBILITY.md) for the supported GraphQL subset. The example listens on loopback over plain HTTP. Keep it off the public internet. Blood is pre-alpha and its TLS and cryptography are unaudited.

On `main`: [WebSockets, SSE, Redis PubSub and incremental queries](docs/realtime.md) · [Configured HTTP workers](docs/plugins.md#configured-http-workers) · [Apollo Federation 2 subgraphs](docs/federation.md).

[Interruptible HTTP and PostgreSQL reads](docs/backend.md) · [Verified PostgreSQL TLS](docs/backend.md#verified-postgresql-tls) · [PostgreSQL pipelines](docs/backend.md#scheduling-independent-postgresql-reads) · [Compiled operations](docs/compiled.md) · [Multipart HTTP](docs/multipart.md) · [Code-first Federation](docs/federation.md#code-first-services).

[Configured reactor and asynchronous DataLoader](docs/reactor.md#configured-listener) · [Native HTTPS](docs/reactor.md#native-https) · [Typed HTTP reactor](docs/reactor.md#typed-http-reactor) · [Saturation, tail latency and disabled-feature checks](benchmarks/concurrency.md) · [Two dependent service reads](design/loader-lowering/README.md).

## Performance

### Application-owned HTTP server · 26 December 2026

The [shared HTTP server](#one-http-server) lets GraphQL, REST and health checks
use the same listener. With 16 clients, switching to Blood's `http.BoundServer`
and scoped schema storage added **0.40 µs of server CPU per greeting** and
**1.07 µs per DataLoader request** in this loopback run.

| In-memory query | Previous CPU/request | Mounted CPU/request | Change | Mounted requests/s |
|---|---:|---:|---:|---:|
| `{hello}` | 4.40 µs | 4.80 µs | +9.1% | 128,313 |
| 100 posts, ten authors, DataLoader | 12.94 µs | 14.01 µs | +8.2% | 52,928 |

Medians over 12 rounds on one application CPU. A repeat measured **+9.6%**
for greetings and **+4.4%** for DataLoader. The two runs checked 11,565,338
timed responses across six configurations. Only GraphQL received traffic.
Host load varied between runs. [Method and controls](benchmarks/mount.md) ·
[First run](benchmarks/mount.csv) · [Repeat](benchmarks/mount-repeat.csv)

### PostgreSQL and other workloads

The [paginated feed comparison](benchmarks/proxy.md) runs Blood, Apollo Server,
Juniper and async-graphql directly and behind the same nginx TLS endpoint.
It mixes title-only pages with nested DataLoader reads from PostgreSQL.
The [mounted server results](benchmarks/proxy.md#mounted-server) cover
direct HTTP, nginx and native HTTPS on the same Blood application.
With 64 clients, the mounted server handled 15,543 requests/s over HTTP,
12,399 through nginx and 12,930 over native HTTPS. Host load varied
considerably, especially with one client.
The earlier HTTP tables below predate the switch to `BoundServer`.

The [PostgreSQL p99 comparison](benchmarks/postgres.md#configured-reactor-and-p99)
uses four connection tasks and one application CPU. With 64 clients reading
100 posts by ten authors, the configured Blood reactor served 19,120
requests/s at 5.519 ms p99. Blood workers served 20,093 at 3.425 ms p99.
The [socket adapter comparison](benchmarks/postgres.md#pooled-socket-adapter)
measures the same queries with a single Blood thread, bounded admission
and a verified session reset after each read.

The [earlier comparison](benchmarks/roadmap/README.md) includes compiled operations, the ordinary query path with optional features disabled, four-server engine and HTTP results, PostgreSQL reads, and instructions for verifying the raw samples.

[Realtime and Federation measurements](benchmarks/realtime.md) include 32 alternating rounds of ordinary query execution with those features disabled, allocation counts and checked loopback results for all six additions.

### PostgreSQL pipelining: Blood and Rust · 25 December 2026

For `{ posts { title author { name } } }` with 100 posts by ten authors,
**async-graphql led direct reads. Blood led with pipelining and DataLoader.**
This fixture uses a benchmark-specific connection pool. Applications can opt
into [bounded PostgreSQL read schedules](docs/backend.md#scheduling-independent-postgresql-reads) explicitly.

Median **µs per operation**, including database calls and checked JSON,
excluding HTTP. Lower is better. Five rounds, four PostgreSQL connections
and one application CPU, with each engine running separately.

| Strategy | SQL calls | Blood | Juniper | async-graphql |
|---|---:|---:|---:|---:|
| Direct reads | 101 | 1,156.27 | 1,012.07 | **945.88** |
| Pipeline, depth 1 | 101 | 1,180.40 | 999.20 | **930.39** |
| Pipeline, depth 8 | 101 | **282.52** | 957.17 | 897.53 |
| DataLoader | 2 | **83.63** | 572.69 | 1,213.55 |

Blood's depth-eight pipeline reduced direct-read time by 76%.
At depth eight, each fixture allows up to eight outstanding reads per connection.
Blood groups statements behind one PostgreSQL `Sync`; the Rust fixtures
use concurrent `tokio-postgres` queries. DataLoader combines author keys
into one lookup, eliminating 99 SQL calls.

```sh
python3 -B benchmarks/pipelines.py --out local-pipelines.csv
python3 -B benchmarks/pipelines.py --report local-pipelines.csv
```

[Setup, CPU selection and 100-author results](benchmarks/pipelines.md) · [Saved comparison](benchmarks/pipelines.py) · [Raw samples](benchmarks/pipelines.csv)

### PostgreSQL over HTTP · 24 December 2026

100 posts by ten authors, 64 HTTP clients and a four-connection database pool.
Each server ran separately against the same warm local database. Blood used
16 HTTP workers. Rates are median requests per second over three runs.

| Metric | Blood | Juniper | async-graphql | Apollo Server |
|---|---:|---:|---:|---:|
| Direct reads, requests/s | 870 | 863 | **951** | 290 |
| DataLoader, requests/s | **20,169** | 1,504 | 3,146 | 643 |
| DataLoader, p95 latency | **3.31 ms** | 45.92 ms | 23.04 ms | 131.33 ms |
| DataLoader, peak server memory | **10.9 MiB** | 33.3 MiB | 29.1 MiB | 276.4 MiB |

[Full PostgreSQL results, SQL counts and reproduction](benchmarks/postgres.md) · [Raw samples](benchmarks/postgres.csv)

### In-memory GraphQL engines · 24 December 2026

Median microseconds per operation from query text through checked JSON, excluding HTTP. Lower is better.

| Query | Blood | Juniper | async-graphql | Apollo Server |
|---|---:|---:|---:|---:|
| Greeting | **0.58** | 1.44 | 2.40 | 10.90 |
| 100 titles | **5.02** | 61.18 | 45.43 | 59.54 |
| 100 posts, ten authors | **8.10** | 135.84 | 88.94 | 162.96 |
| Same query with DataLoader | **8.59** | 430.37 | 1,120.05 | 369.51 |

async-graphql's default 1 ms batching delay dominates its single-operation loader time.
[Full four-server comparison, simulated waits and reproduction](benchmarks/four.md) · [Raw samples](benchmarks/engines.csv)

### Earlier Apollo HTTP comparison

For `{ posts { title author { name } } }` with 100 posts sharing 10 authors in memory, Blood served **11.0×** as many requests per second as Apollo Server with direct resolvers and **15.4×** as many with both servers using DataLoader.

**Median HTTP requests per second** · 7 runs · 16 concurrent clients unless noted · 23 December 2026

| Query | Apollo | Blood | Apollo + DataLoader.js | Blood + DataLoader |
| --- | ---: | ---: | ---: | ---: |
| Greeting | 29,880 | 265,245 **(+787.7%)** | 30,012 | 261,072 **(+769.9%)** |
| 1 post, 1 author | 27,079 | 213,344 **(+687.8%)** | 17,837 | 192,660 **(+980.1%)** |
| 100 posts, 10 authors | 6,088 | 66,829 **(+997.7%)** | 2,462 | 37,834 **(+1,436.5%)** |
| 100 posts, 100 authors | 6,092 | 66,741 **(+995.5%)** | 2,563 | 31,279 **(+1,120.5%)** |
| 100 posts, 10 authors, 25 µs/call | 358 | 396 **(+10.5%)** | 2,333 | 19,598 **(+739.9%)** |
| 100 posts, 10 authors, 1 client | 5,778 | 32,989 **(+470.9%)** | 2,566 | 23,669 **(+822.2%)** |

Percentages show Blood’s throughput gain over the Apollo configuration immediately to its left, using unrounded medians.

**When does batching help?** Direct resolvers won on cheap in-memory lookups. Both loaders turned 100 calls into one batch of 10 keys for the repeated-author query. With **25 µs of simulated synchronous work per call**, batching increased throughput **6.5× on Apollo** and **49.5× on Blood**. That row models fixed overhead; no database was involved.

Both standalone servers ran on the same logical CPU of an AMD Ryzen AI MAX+ 395, one at a time, over loopback HTTP. Apollo Server 6.0.1 used Node.js 22.24.0 and DataLoader.js 2.2.3. The Blood 0.0.19 release build used the public `Load<T>` API. The client checked all 28,186,544 timed responses.

[Latency, ranges and reproduction steps](benchmarks/README.md) · [Raw measurements](benchmarks/results.csv) · [Apollo fixture](benchmarks/apollo.mjs) · [Blood fixture](benchmarks/native/main.blood)

## Try the example

Install [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23) and Clang 16+. From this checkout:

```sh
blood pkg fetch
blood test
blood run greetings.main
```

In another terminal:

```sh
curl http://127.0.0.1:4000/health
curl http://127.0.0.1:4000/posts/42
curl http://127.0.0.1:4000/api/graphql \
  -H 'Content-Type: application/json' \
  -d '{"query":"query Hello($who: String!) { msg: hello(name: $who) }","variables":{"who":"Blood"}}'
```

```json
{"data":{"msg":"Hello, Blood!"}}
```

GET accepts URL-encoded queries with a nonempty `Apollo-Require-Preflight` or `X-Apollo-Operation-Name` header, or `Content-Type: application/json`. A supplied GET content type must be JSON. Send mutations by POST. See [the greetings package](examples/greetings/main.blood) for the complete app.

The endpoint returns `application/json` by default and supports `Accept: application/graphql-response+json`. If neither representation is acceptable, it returns 406 before calling the application. GraphQL responses use `Cache-Control: no-store`. See [the Apollo Server comparison](docs/apollo-server.md) for remaining gaps.

### One HTTP server

Your application binds one `http.BoundServer`. Blood owns the sockets, TLS, connection limits and shutdown. GraphQL supplies a route table and a handler. The [greetings example](examples/greetings/main.blood) mounts GraphQL between two ordinary routes:

```blood
@derive(http.Api)
priv service Site {
    @http.get(path:"/health")
    fn health() -> str
    @http.mount(path:"/api/graphql")
    fn graph(mut r: http.At<graphql.Routes>) -> http.Response
    @http.get(path:"/posts/{id}")
    fn post(id: str) -> str
}

priv layer Site.Live: Site needs { graphql.HttpHandler, graphql.ResponsePolicy } {
    fn health() -> str { "ok" }
    fn graph(mut r: http.At<graphql.Routes>) -> http.Response { graphql.handle(mut r) }
    fn post(id: str) -> str { "post $id" }
}

pub fn main() needs { std.sys.Net, std.sys.Poll, std.sys.Clock }
    fails { std.sys.IoError, http.RouteConflict, graphql.SchemaError } {
    provide { Greetings.Live, Greetings.Runner, graphql.Development, graphql.Execution.Scoped,
              graphql.HttpHandler.Configured, graphql.ResponsePolicy.Default, Site.Live, Site.Http.App,
              http.Exchange.FromApp, http.WorkerLane.None, http.PipeLane.None, http.Ticker.None, http.SseHub.None } {
        let (server,handle) = http.BoundServer.bind(http.ServerConfig {port:4000})?
        defer handle.release()
        server.run()?
    }
}
```

Use the [direct HTTP dependencies](#request-scoped-http) and the [Greetings service](#typed-services), replacing its `main` with the one above. `Greetings.execute(request)` remains available without a socket. The derives no longer generate listener methods. To let other requests run while a loader waits, [install the reactor exchange](docs/reactor.md#configured-listener) over your existing `http.Exchange`. The host still calls `server.run()` behind a trusted reverse proxy, or [`server.run_tls(move secure)`](docs/reactor.md#native-https) for native HTTPS.

### Settings and plugins

For an app with just `/graphql`, `TypedServer` supplies the `http.App` and `AppExchange` installs Blood's exchange and lifecycle providers:

```blood
provide { Blog.Live, Blog.Runner, graphql.Production, graphql.TypedServer,
          graphql.Cors.Allow(["https://app.example"], true),
          graphql.PersistedQueries.Memory(128), graphql.PersistedQueries.Automatic,
          graphql.Metrics.Prometheus, graphql.AppExchange } {
    let (server,handle) = http.BoundServer.bind(http.ServerConfig {port:4000})?
    defer handle.release()
    server.run()?
}
```

`Production` disables `__schema` and `__type`, keeps `__typename`, masks internal field errors and limits each operation to depth 20 and 256 expanded fields. `Development` enables discovery with limits of 64 and 512. Both omit stack frames. `graphql.Plugins, graphql.Settings.Fixed(graphql.Settings { max_depth: 8 })` supplies custom settings in place of a preset.

Add `graphql.Limits.Execution(graphql.Budget { max_list_items: 1000, timeout_ms: 500 })` to bound work after validation. [Execution budgets](docs/plugins.md#execution-budgets) can also cap resolver calls, unique loader keys and response bytes. All five limits are opt-in.

Use `graphql.Cancellation.OnDisconnect([.Query])` with `WatchSockets` and `WatchedExchange` to stop scheduling query work after a client disconnects. [Disconnect handling](docs/plugins.md#client-disconnects) explains the local socket checks, transaction implications and subscription hook.

Add `graphql.DocumentCache.Memory(128)` to [reuse validated documents](docs/plugins.md#document-cache) across requests. Variables, permission checks, resolver results and loader rows stay local to each request.

For clients that return a handle to an in-flight read, [return `graphql.Async<T,S>`](docs/plugins.md#overlap-pending-reads) to overlap query siblings, nested fields and list items automatically. `Settings.max_pending` bounds outstanding reads. [HTTP workers](docs/plugins.md#concurrent-http-requests) keep blocking waits off the listener. For synchronous backends, [bounded query concurrency](docs/plugins.md#concurrent-query-roots) lets a `shareable service` run multiple query roots at once with `@derive(graphql.ConcurrentApi)` and `Blog.Concurrent(3)`. Top-level mutations stay serial.

[Settings and plugin guide](docs/plugins.md) · [Runnable server with Redis, console and OpenTelemetry](examples/configured/main.blood) · [Request-scoped HTTP](#request-scoped-http)

For [execution diagnostics](docs/plugins.md#execution-diagnostics), install `graphql_otel.Diagnostics.OpenTelemetry`, `graphql_studio.Diagnostics.Studio`, `graphql_console.Diagnostics.Console`, or a custom `graphql.Diagnostics` layer. They share phase timings, selection groups and DataLoader counters. Collection is off by default. The [offline example](examples/diagnostics/main.blood) moves formatting and span construction to a bounded worker and captures both network exports locally.

### Fragments and merged fields

Named and inline fragments can target objects, interfaces and unions. Try this query with the greetings server:

```graphql
query Feed($showAuthor: Boolean! = true) {
  posts {
    ...Details
    ... on Post @include(if: $showAuthor) {
      author { name }
    }
  }
}

fragment Details on Post {
  title
  author { __typename }
}
```

The server resolves `author` once per post and combines the requested fields. With `showAuthor: false`, only `__typename` remains under `author`. Give fields distinct aliases when they need different arguments. A conflict under the same response key rejects the request before any resolver runs, even when one occurrence is skipped.

## Use as a package

**Upgrading from the root package:** add `path: "graphql"` to the Git source.
The [standalone DataLoader package](dataloader/README.md) lives in `dataloader/`.
Include its direct dependency when naming `dataloader` types in your code.

Add these entries to `Package` in `package.blood`, merging with existing dependencies and grants. Run `blood pkg lock` and commit the lockfile. These permissions cover Blood's HTTP dependency tree, including unused client and TLS code. `execute` itself requires only `Resolver`.

```blood
deps: [
    Dep { name: "dataloader", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "dataloader" } }
    Dep { name: "graphql", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "graphql" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
]
grants: [
    Grant { via: ["graphql", "http"], caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    Grant { via: ["graphql", "http", "schedule"], caps: [.Clock] }
    Grant { via: ["graphql", "http", "tls"], caps: [.Fs] }
    Grant { via: ["graphql", "http", "tls.io"], caps: [.Fs, .Net] }
]
```

### Typed services

`Greetings.execute` automatically pairs the generated schema and resolver. This complete consumer executes without a listener:

```blood
namespace consumer

@derive(graphql.Api)
pub service Greetings {
    @graphql.query
    fn hello(name: Option<str>) -> str
}

pub layer Greetings.Live: Greetings {
    fn hello(name: Option<str>) -> str {
        let who = name ?? "world"
        "Hello, $who!"
    }
}

pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    provide { Greetings.Live } {
        let response = Greetings.execute(graphql.Request { query: r#"{hello(name:"Blood")}"# })
        std.sys.Stdio.write_out(response.body)?
    }
}
```

`str`, `bool`, `i32`, `f64` and `graphql.ID` map to `String!`, `Boolean!`, `Int!`, `Float!` and `ID!`. Use `Option<T>` for nullable values and `Vec<T>` for lists. Results may include `@derive(graphql.Output)` structs. Public fields are included automatically and `priv` fields are excluded. GraphQL preserves Blood output field names and empty values independently of `std.Json` policies.

Mark roots with `@graphql.query`, `@graphql.mutation` or [`@graphql.subscription`](#subscription-streams). Include at least one query. Unmarked helpers stay hidden. `schema`, `execute` and `subscribe` are reserved. An operation may fail with `graphql.FieldError` or one domain error type implementing `graphql.Error.public_error`. Use an enum for multiple failure cases. See [typed object and mutation examples](graphql/api_tests.blood).

### Input objects, enums and unions

Use a dedicated `@derive(std.Json)` struct for an input object. Keep public field and enum names identical to their JSON names. A unit enum can serve as both an argument and a result:

```blood
@derive(Copy, std.Json, graphql.Output)
pub enum Visibility { Public, Private }

@derive(std.Json)
pub struct Options { pub visibility: Visibility, pub id: graphql.ID }

@derive(graphql.Api)
pub service Library {
    @graphql.query
    fn lookup(options: Options) -> Visibility
}
```

`{lookup(options:{visibility:Public id:3})}` passes the string `"3"` in `options.id.value`. Enum literals are unquoted; enum values in JSON variables are strings.

### Typed unions and interfaces

Derive `graphql.Output` on an enum whose variants each wrap one distinct output struct. This gives you a union. Add `@graphql.interface(fields: "id")` to expose a shared field directly. For several fields, use a comma-separated string such as `"id, label"`.

```blood
@derive(graphql.Output)
pub struct Post { pub id: graphql.ID, pub title: str, priv author_id: str }
@derive(graphql.Output)
pub struct Author { pub id: graphql.ID, pub name: str }

@derive(graphql.Output)
pub enum SearchResult { Post(Post), Author(Author) }

@derive(graphql.Output)
@graphql.interface(fields: "id")
pub enum Node { Post(Post), Author(Author) }

@derive(graphql.Api)
pub service Directory {
    @graphql.query
    fn search() -> Vec<SearchResult>
    @graphql.query
    fn nodes() -> Vec<Node>
    @graphql.field
    fn author(parent: Post) -> Author
}
```

When decoding a database row, your repository chooses `.Post(post)` or `.Author(author)` using the row's discriminator. The payload struct supplies `__typename`. `Directory` can return mixed lists in database order. Only matching fragments run, and a selected `Post.author` receives the original post with its private key.

If your database layer returns owned rows, consume each row to reuse its string buffers:

```blood
pub struct SearchRow {
    pub kind: str
    pub id: str
    pub label: str
    pub author_id: Option<str>
}

pub fn into_result(move row: SearchRow) -> SearchResult fails { graphql.FieldError } {
    let id = graphql.ID { value: move row.id }
    match row.kind {
        "post" => {
            let .Some(author_id) = move row.author_id else {
                fail graphql.FieldError { message: "Missing post author" }
            }
            .Post(Post { id, title: move row.label, author_id })
        },
        "author" => .Author(Author { id, name: move row.label }),
        _ => fail graphql.FieldError { message: "Unknown search result type" },
    }
}
```

For a materialized `Vec<SearchRow>`, reserve `Vec.with_capacity<SearchResult>(rows.len())` and iterate `for row in move rows { results.push(into_result(move row)?) }`. This allocates the destination vector once. Database decoding and GraphQL execution have their own allocations. With Blood's `sql` package you can also [decode directly into `Vec<SearchResult>`](docs/typed-fields.md#decoding-mixed-sql-results).

```graphql
{
  search { __typename ... on Post { title author { name } } ... on Author { name } }
  nodes { id ... on Post { title } }
}
```

Both `Post` and `Author` implement `Node`. A type can occur in multiple reachable interface enums. Shared fields may be stored, computed or loaded in batches. The derive checks names and signatures and infers nullability from all members. See the [typed contract](docs/typed-fields.md#derive-contract) and [working examples](graphql/abstract_tests.blood).

### Nested field resolvers

The first parameter of `@graphql.field` receives the actual parent. For `{ posts { author { name } } }`, each call receives its own `Post`, including the private key. Clients cannot select `author_id` or supply `parent`.

```blood
@derive(graphql.Output)
pub struct Post { pub title: str, priv author_id: str }
@derive(graphql.Output)
pub struct Author { pub name: str }

@derive(graphql.Api)
pub service Blog {
    @graphql.query
    fn posts() -> Vec<Post>
    @graphql.field
    fn author(parent: Post) -> Author fails { graphql.FieldError }
}

pub layer Blog.Live: Blog needs { Posts, Authors } {
    fn posts() -> Vec<Post> { Posts.list() }
    fn author(parent: Post) -> Author fails { graphql.FieldError } {
        Authors.require(parent.author_id)?
    }
}
```

`Posts` and `Authors` are application services. Bind them alongside `Blog.Live` and any request-specific viewer. Additional parameters after the parent become GraphQL arguments. Only selected relationships execute. See the [runnable example](examples/greetings/main.blood).

### Automatic loader batching

**Optional compiler experiment:** [compile ordinary terminal reads](design/loader-lowering/README.md)
with a custom loader or the built-in cache. The source frontend runs separately
from ordinary package builds.

To [bring your own DataLoader](docs/custom-loaders.md), let a field return a typed key
and point `@dataloader.using` at a hidden `dataloader.Batch<K,T,E,L>` operation.
GraphQL exposes `T` and groups the selected keys. Your implementation `L` controls
identity, caching and dispatch. This also works with the built-in `dataloader.Cache`.

For a bulk repository, keep the single-parent resolver and return `dataloader.Load<T>`.
The executor collects keys from sibling fields and list items. An unmarked service
method forwards those keys to a separately provided source. Clients see only
`Post.author: Author!`. Here `AuthorError` implements `graphql.Error`.

```blood
@derive(graphql.Api)
pub service Blog {
    @graphql.query
    fn posts() -> Vec<Post>

    @graphql.field
    fn author(parent: Post) -> dataloader.Load<Author>

    fn authors(keys: Vec<str>) -> Vec<dataloader.Row<Author,AuthorError>>
}

pub layer Blog.Live: Blog needs { Posts, Authors } {
    fn posts() -> Vec<Post> { Posts.list() }

    fn author(parent: Post) -> dataloader.Load<Author> {
        .Key(parent.author_id.clone())
    }

    fn authors(keys: Vec<str>) -> Vec<dataloader.Row<Author,AuthorError>> {
        Authors.by_id(keys)
    }
}
```

`Authors.by_id` returns `dataloader.Row { key: id, result: .Ok(author) }` or a
domain error for each key. The same service works outside GraphQL.
The repository can return rows in any order. For IDs `A, B, A`, it receives
`A, B` once. Results and errors are cached per execution and cleared between
root mutations. A resolver can also return `.Ready(value)` or fail before
queuing a key. Use `Load<Option<Author>>` and `.Ok(.None)` for normal absence.

When multiple sources return the same type, add `@dataloader.using(source: "authors")`
to the field alongside `@graphql.field`. Each source has its own cache.
Include every input affecting the
lookup in its string key and authorize access before returning a key or in the
bulk operation. See [loader semantics](docs/typed-fields.md#loaders).

### Explicit parent batches

For specialized operations needing the whole parent group, use this signature in both the service and its layer (the annotation goes on the service only):

```blood
@graphql.field(name: "author", batch: true)
fn authors(parents: Vec<Post>) -> Vec<Result<Author, graphql.FieldError>> fails { graphql.FieldError }
```

Return one result per input in order, preserving duplicates. A selected field batches across nested lists under the same root. Separate aliases get separate calls. A wrong result count fails the entire group. See the [field contract](docs/typed-fields.md) and [tests](graphql/fields_tests.blood).

Use `Blog.execute` or the generated `Blog.Runner` for computed graphs. `Blog.schema()` supports inspection; JSON-only execution rejects computed schemas.

### Serving typed requests while a field waits

Choose `@derive(graphql.ReactorApi)` to [overlap DataLoader sources](docs/reactor.md#typed-dataloader-on-the-reactor) on your HTTP server.
The field returns a key or `dataloader.Load<T>` synchronously. Supply
`poll_<source>` and `cancel_<source>` on the provider. The reactor retains
private parents, response positions and caches while it serves other requests.
Direct execution still uses the synchronous source. See the [live HTTP and
PostgreSQL example](examples/backend/batches.blood) and the separate
[explicit handle API](docs/reactor.md#typed-http-reactor).

For per-request authentication, use the [configured reactor](docs/reactor.md#configured-listener)
with `Blog.Turns`. Install the authenticated services together on each turn.
Configure [provider notifications](docs/reactor.md#waking-a-configured-operation)
to wake only operations with ready sockets, completed work or due timers.
Unsignalled providers can keep the 1 ms fallback.
The [inbox application](examples/inbox/README.md) shows two authenticated
mailboxes, cursor pagination, pooled PostgreSQL reads and graceful shutdown.

### Request-scoped HTTP

For fixed dependencies the [mounted example](examples/greetings/main.blood) uses `Execution.Scoped` to validate the schema once at startup. `Greetings.execute` builds a fresh schema per call. For services without computed fields, you can also obtain `Greetings.schema()?` once and provide `Greetings.Resolver` around `graphql.execute`.

To use `http` directly, **replace** the `deps` and `grants` above with this set. Blood requires a single grant path per dependency.

```blood
deps: [
    Dep { name: "dataloader", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "dataloader" } }
    Dep { name: "graphql", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "graphql" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
]
grants: [
    Grant { via: ["http", "schedule"], caps: [.Clock] }
    Grant { via: ["http", "tls"], caps: [.Fs] }
    Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
]
```

Provide request-specific services and dependent layers together inside `HttpHandler.run`. Blood binds dependencies when each layer is provided. Here a client may choose a display name; never use a client-supplied header as proof of identity.

```blood
@derive(graphql.Api)
pub service Profile {
    @graphql.query
    fn name() -> str
}

pub layer Profile.Live: Profile needs { graphql.Context } {
    fn name() -> str {
        (graphql.Context.get("name") ?? .Null).as_str() ?? "anonymous"
    }
}

pub layer Profiles: graphql.HttpHandler {
    fn run(req: http.Request, operation: graphql.Request) -> graphql.Response {
        let fields = std.json.object()
        fields.push("name", .Str(req.header("x-name") ?? "anonymous"))
        let values = fields.finish()
        provide { graphql.Context.Fixed(values), Profile.Live } {
            Profile.execute(operation)
        }
    }
}
```

Use `Profiles` as the `HttpHandler` in the [mounted app](#one-http-server). Use `graphql.Response.error(401, "Sign in", "UNAUTHENTICATED")` to reject a request. [HTTP tests](graphql/http_tests.blood) demonstrate isolation across requests.

### Manual schemas and effects

- `graphql.Schema.new([graphql.Definition { name: "hello", type_name: "String!" }])?` validates before serving. Reuse the resulting schema with `graphql.execute(schema, request)` or install `graphql.HttpHandler.Manual(move schema)` with your `Resolver` on one HTTP loop. For function-valued scalar codecs, construct the schema and register the codecs inside `HttpHandler.run` before calling `graphql.execute`. Blood 0.0.23 cannot capture those functions in `BoundServer.run`'s service environment.
- Implement `graphql.Resolver.resolve(call)` to access `parent` (type name), `name`, `args` and `source` (parent result). Declare database or other services on your layer with `needs`. Supply a deterministic layer in tests. [Execution tests](graphql/execute_tests.blood) show nested fields, lists, errors and variables.
- Return a JSON value or fail with `graphql.FieldError { message: "Access denied", code: "FORBIDDEN" }`. Both strings are public. Keep diagnostics and credentials out of errors.

### SDL and introspection

`Library.schema()?.sdl()` prints the generated schema. Manual servers can load a schema with `graphql.Schema.parse(source)?` and provide a `graphql.Resolver` layer. Both paths support `__schema`, `__type(name: ...)` and `__typename`. Introspection is enabled by default.

Use `schema.validate(document)?` to check a complete document without choosing an operation, supplying variables or invoking resolvers. `schema.coordinate("Query.search(limit:)")?` returns the argument metadata, `.None` for a missing argument, or a schema error for an invalid path.

```graphql
interface Node { id: ID! }
type Book implements Node { id: ID! title: String! }
type Author implements Node { id: ID! name: String! }
union Hit = Book | Author
input SearchBy @oneOf { title: String author: String }
type Query { search(by: SearchBy!, limit: Int = 10): [Hit!]! }
```

Return a JSON object with a concrete `__typename` for each interface or union result. Field directives on the schema and the request appear in `call.directives` with coerced arguments. SDL scalars use strings by default. Register pure conversion functions with `schema.scalar("Email", parse_email, serialize_email)?`; each takes `std.json.Value` and returns `Option<std.json.Value>`. Return `.None` to reject a value. See [SDL examples](graphql/sdl_tests.blood).

If the schema itself uses a custom scalar in defaults or annotations, register the codec during parsing: `graphql.Schema.parse(source, [graphql.ScalarCodec { name: "Email", parse_value: parse_email, serialize: serialize_email }])?`. Later registration only affects future coercion.

To inspect custom SDL directives, use `schema.annotations_at("Query.search")` for a field, `schema.annotations_at("Query.search(limit:)")` for an argument, or `schema.annotations_at("")` for the schema. Extensions contribute directives in source order. `schema.sdl()` prints the merged definitions. Your application supplies the behavior of custom directives.

### Subscription streams

Declare the event type on the service. `Stream<Post>` exposes `postCreated: Post!` on the GraphQL `Subscription` type. Both `Api` and `ConcurrentApi` generate `Blog.subscribe(request)`.

```blood
@derive(graphql.Api)
pub service Blog {
    @graphql.query
    fn online() -> bool
    @graphql.mutation
    fn createPost(title: str) -> Post
    @graphql.subscription
    fn postCreated() -> graphql.Stream<Post>
}
```

The resolver opens once, after validation and argument coercion. Its implementation can simply return `PostEvents.subscribe()` from an application service. For a filtered source, use `fn postCreated(authorId: graphql.ID) -> graphql.Stream<Post> fails { graphql.FieldError }` and authorize access before registering the subscriber.

The host provides `graphql.Subscriber`. Its `send(response: graphql.Response) -> bool` method receives one complete JSON response per event. Return `false` to stop. `Blog.subscribe` blocks until completion, cancellation or failure, so run long-lived subscriptions off the HTTP reactor.

```blood
provide { PostEvents.Memory(listeners,ready), Blog.Live, Print, graphql.Cancellation.Disabled } {
    Blog.subscribe(graphql.Request {query:"subscription{postCreated{title author}}"})?
}
```

Run `blood run subscriptions.main` from this checkout. The [complete example](examples/subscriptions/main.blood) registers a listener, runs two mutations on another task and prints:

```jsonl
{"data":{"postCreated":{"title":"First","author":"Ada"}}}
{"data":{"postCreated":{"title":"Second","author":"Ada"}}}
```

- For a finite source, return `graphql.Stream.from_values<Post>([first, second])`. For live events, create `graphql.Stream.new<Post>(64)` per subscriber and retain `stream.sink()` in the producer before returning the stream. Payloads must be portable across threads. Capacity defaults to 64 and is at least one.
- Send `move Result.Ok(post)` through the sink. `try_send` reports full and closed queues; the example removes slow readers. Release each sink when finished. Releasing the last sink closes the source after queued events. Sending `Result.Err` terminates the subscription with `graphql.SubscriptionError`, as does a resolver setup failure.
- Each event gets fresh typed stores, DataLoaders and [execution budgets](docs/plugins.md#execution-budgets). Nested field errors affect that response alone. `Stream<Option<Post>>` can emit a null event. The executor closes the receiver on every exit, including a limit error or `send` returning `false`.
- For a custom host, [disconnect checks](docs/plugins.md#client-disconnects) are opt-in. To wake a blocked reader, close its producer sink. See [WebSockets, SSE, Redis PubSub and incremental query delivery](docs/realtime.md) and [configured HTTP workers](docs/plugins.md#configured-http-workers).

#### Manual subscriptions

For a source that owns resources, provide `graphql.SourceStream` and call `graphql.open_subscription(move schema, request)?`. Its `open` method receives the unaliased field and coerced arguments and returns a handle. Each `stream.next()?` reads one root value and executes the selection with your `graphql.Resolver` layer. The stream closes on exhaustion or source failure. Call `stream.cancel()` when a client disconnects early. Keep the same source provider active throughout the stream.

Declare a `Subscription` root in SDL. Call `graphql.subscribe(move schema, request)?` once, then call `stream.next()` under request-scoped `graphql.EventSource` and `graphql.Resolver` layers. `EventSource.next(call, index)` returns `.Some(value)` for an event and `.None` to finish. Each event produces a separate response with its own errors. Drop the stream to stop reading. This synchronous API leaves transport and event delivery to the host. The built-in HTTP endpoint handles queries and mutations. See [subscription tests](graphql/subscription_tests.blood).

### Request context

Resolvers opt in by declaring `needs { graphql.Context }`. `get` returns `Option<std.json.Value>`: `.None` means absent and `.Some(.Null)` means explicitly null.

```blood
pub layer Viewer: graphql.Resolver needs { graphql.Context } {
    fn resolve(call: graphql.Call) -> std.json.Value {
        graphql.Context.get("viewer") ?? .Null
    }
}
```

Use `graphql.Context.Empty` for anonymous callers or `graphql.Context.Fixed(values)` for a JSON object. Resolvers without this dependency need neither layer. For application-specific identities and repositories, declare typed services on your implementation layer with `needs`.

MIT licensed. Independent project, unaffiliated with Apollo GraphQL.
