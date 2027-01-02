# Using graphql-blood

[Install the package](#use-as-a-package) · [HTTP batching](#http-operation-batching) · [Typed services](#typed-services) · [DataLoader](#automatic-loader-batching) · [Request context](#request-context) · [Subscriptions](#subscription-streams)

## Serving GraphQL

Use the [HTTP dependencies](#request-scoped-http) and the [Greetings service](#typed-services).
Add the [`Site` routes and handler](../README.md#one-http-server) after `Greetings.Live`,
then replace `main` with:

```blood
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

Use `Greetings.execute(request)` for in-process calls. To let other requests run while a loader waits, [install the reactor exchange](reactor.md#configured-listener) over the host's `http.Exchange`. Use `server.run()` behind a trusted reverse proxy or [`server.run_tls(move secure)`](reactor.md#native-https) for native HTTPS.

GET accepts URL-encoded queries with a nonempty `Apollo-Require-Preflight` or `X-Apollo-Operation-Name` header, or `Content-Type: application/json`. A supplied GET content type must be JSON. Send mutations by POST. See [the greetings package](../examples/greetings/main.blood) for the complete app.

The endpoint returns `application/json` by default and supports `Accept: application/graphql-response+json`. If neither representation is acceptable, it returns 406 before calling the application. GraphQL responses use `Cache-Control: no-store` unless you opt into [public GET caching](plugins.md#response-cache). See [the Apollo Server comparison](apollo-server.md) for remaining gaps.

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

`Production` disables `__schema` and `__type`, keeps `__typename`, masks internal field errors and limits each operation to depth 20 and 256 expanded fields. `Development` enables discovery with limits of 64 and 512. Both allow 512 source selections per document and omit stack frames. See [validation limits](plugins.md#validation-limits) to choose settings per caller.

Add `graphql.Limits.Execution(graphql.Budget { max_list_items: 1000, timeout_ms: 500 })` to bound work after validation. [Execution budgets](plugins.md#execution-budgets) can also cap resolver calls, unique loader keys and response bytes. All five limits are opt-in.

Use `graphql.Cancellation.OnDisconnect([.Query])` with `WatchSockets` and `WatchedExchange` to stop scheduling query work after a client disconnects. [Disconnect handling](plugins.md#client-disconnects) explains the local socket checks, transaction implications and subscription hook.

Add `graphql.DocumentCache.Memory(128)` to [reuse validated documents](plugins.md#document-cache) across requests. Variables, permission checks, resolver results and loader rows stay local to each request.

For clients that return a handle to an in-flight read, [return `graphql.Async<T,S>`](plugins.md#overlap-pending-reads) to overlap query siblings, nested fields and list items automatically. `Settings.max_pending` bounds outstanding reads. [HTTP workers](plugins.md#concurrent-http-requests) keep blocking waits off the listener. For synchronous backends, [bounded query concurrency](plugins.md#concurrent-query-roots) lets a `shareable service` run multiple query roots at once with `@derive(graphql.ConcurrentApi)` and `Blog.Concurrent(3)`. Top-level mutations stay serial.

[Settings and plugin guide](plugins.md) · [Runnable server with Redis, console and OpenTelemetry](../examples/configured/main.blood) · [Request-scoped HTTP](#request-scoped-http)

For [execution diagnostics](plugins.md#execution-diagnostics), install `graphql_otel.Diagnostics.OpenTelemetry`, `graphql_studio.Diagnostics.Studio`, `graphql_console.Diagnostics.Console`, or a custom `graphql.Diagnostics` layer. They share phase timings, selection groups and DataLoader counters. Collection is off by default. The [offline example](../examples/diagnostics/main.blood) moves formatting and span construction to a bounded worker and captures both network exports locally.

### HTTP operation batching

Add `graphql.HttpBatching(10)` to accept up to ten operations in one JSON
POST. The default is off. Set the client's `batchMax` at or below the
server limit. A single object still gets a single response.

```blood
provide { Blog.Live, Blog.Runner, graphql.Production, graphql.TypedServer,
          graphql.HttpBatching(10), graphql.AppExchange } {
    let (server,handle) = http.BoundServer.bind(http.ServerConfig {port:4000})?
    defer handle.release()
    server.run()?
}
```

Install the layer in the same `provide` as `graphql.Server`,
`graphql.TypedServer` or `graphql.Transport`. On a [mounted route](#serving-graphql),
add it after `graphql.ResponsePolicy.Default` alongside `Site.Live`. On a
[reactor](reactor.md#configured-listener), add it after `graphql.ReactorDefaults`.
The layer wraps `ResponsePolicy`; put it after custom response policies.
The minimal `HttpHandler.App`, `Worker.Dispatch` and `Polled` adapters
accept single operations only.

Try the [configured example](../examples/configured/main.blood) with
`GRAPHQL_BATCH_MAX=10 blood run configured.main -- 4001 0 reactor`:

```sh
curl -sS http://127.0.0.1:4001/graphql \
  -H 'Content-Type: application/json' \
  -d '[{"query":"{hello}"},{"query":"{hello(name:\"Ada\")}"}]'
```

```json
[{"data":{"hello":"Hello, world!"}},{"data":{"hello":"Hello, Ada!"}}]
```

**Order and isolation.** The server checks all envelopes before dispatch,
then completes each operation in array order. Later reads can observe
earlier writes. Each operation gets its own authorization decision,
variables, errors, execution budget, trace and [DataLoader](#automatic-loader-batching)
cache. The HTTP credentials are shared. A reactor authenticates once and
reinstalls the identity on each turn. Configured synchronous handlers receive
one decoded operation per call. Check access for that operation, including
on document cache hits.

**Failures and retries.** An array of one still gets an array response.
If a document fails validation, the other operations can still run. A batch
has no transaction or rollback. **Avoid retrying a whole batch containing
mutations** after an HTTP error or lost connection. A detected disconnect
stops remaining work; a write may already have committed.

| Condition | HTTP response |
| --- | --- |
| Disabled, empty, nested, malformed JSON or invalid envelope | 400, one error object; no operations run |
| More entries than the configured maximum | 413, one error object; no operations run |
| Non-JSON POST or no acceptable JSON response type | 415 or 406 respectively, before execution |
| Valid envelopes, including field errors or partial data | Ordered array; 200 unless an operation sets a different status |
| GraphQL parse, validation or variable coercion failure | Error in its own position, normally 400 for the HTTP response |

The last non-200 status in request order wins. The server negotiates
`application/json` or `application/graphql-response+json` once, sets
`Vary: Accept` and `Cache-Control: no-store`, then applies the host's
response policy once. Apollo Client 4's `BatchHttpLink` prefers
`application/graphql-response+json`; keep that preference so it can read
individual results on a 400. See the [Apollo comparison](apollo-server.md#http-operation-batches).

Only complete JSON results are supported. Send subscriptions and incremental
`@defer` or `@stream` operations through their [streaming transports](realtime.md)
separately. A finite `graphql.Stream<T>` list can finish as ordinary JSON.
One slow operation delays the array. Set HTTP body limits and
[per-operation budgets](plugins.md#execution-budgets) with the batch size in
mind: the server buffers all results, and each operation gets its own timeout
and byte allowance. Count operations when rate limiting.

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

The manifests below follow `main`. To install v0.8.0, use Blood 0.0.25
and replace `branch: "main"` with `tag: "v0.8.0"` in every graphql-blood
Git dependency. Run `blood pkg lock` and rebuild your application.
If you're staying on Blood 0.0.23, use `tag: "v0.1.0"` instead.
The [external consumer test](../scripts/consumer.sh) checks the packages
together at the local repository's committed `HEAD`.

**Upgrading from v0.7.0:** existing applications keep their current wiring.
To customize [scalar coercion](#scalar-coercion) on a manual schema, supply
codecs to `Schema.parse` or use `Execution.Sdl` with a derived provider.
Reinstall the document cache and version any shared response cache when
changing a policy.

**Upgrading from v0.6.1:** existing callers need no changes. To add
[operation middleware](plugins.md#operation-middleware), use
`graphql.Production.WithMiddleware` with one `ExecutionScope` base and your
layers. Keep using `ResponseCache.Typed` on its own or install `ResponseCache.Scope`
inside your authorization layer. See [migration by executor](../design/operation-middleware/README.md#wiring).

**Upgrading from v0.6.0:** no application changes are required. Reuse the
schema across requests to benefit from [indexed validation](../benchmarks/validation.md).
SDL, code-first and federated schemas build the indexes automatically.

**Upgrading from v0.5.0:** keep using `call.name` for schema dispatch.
Use [`call.response_name`](#manual-schemas-and-effects) to distinguish
aliases of the same field. Existing `Call` literals can omit the new field.

**Upgrading from v0.4.0:** move `Settings.max_depth` to `Settings.validation.max_depth`
and replace `Settings.max_complexity` with `Settings.validation.max_expanded_fields`.
Both old fields have been removed. For example:

```blood
let policy = graphql.Settings {
    validation: graphql.ValidationLimits {
        max_selections: 512,
        max_expanded_fields: 256,
        max_depth: 20,
    },
    introspection: false,
    mask_internal_errors: true,
}
```

Review any previous value above 512: the old clamp is gone. Interface
implementations no longer multiply the field count, so the same numeric
limits can admit more operations. Recheck your documents with
`schema.validate(text, policy)` and test representative variables and
responses. `Settings.budget` is unchanged. See [counting rules and
request-specific policies](plugins.md#validation-limits).

**Upgrading from v0.3.0:** existing errors keep their response shape.
Add [field error extensions](#field-error-extensions) where clients need more detail.

**Upgrading from v0.2.0:** migrate [code-first interfaces](#typed-unions-and-interfaces)
to field traits registered on the API service. HTTP batching stays off
unless you install [`graphql.HttpBatching`](#http-operation-batching).

**Upgrading from the root package:** add `path: "graphql"` to the Git source.
The [standalone DataLoader package](../dataloader/README.md) lives in `dataloader/`.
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

Mark roots with `@graphql.query`, `@graphql.mutation` or [`@graphql.subscription`](#subscription-streams). Include at least one query. Unmarked helpers stay hidden. `schema`, `execute` and `subscribe` are reserved. An operation may fail with `graphql.FieldError` or one domain error type implementing `graphql.Error.public_error`. Use an enum for multiple failure cases. See [typed object and mutation examples](../graphql/api_tests.blood).

For an authorization example, see [Resolver policy with Blood services and effects](services-and-effects.md). It tests the same mutation with two viewers, verifies that a denied write leaves the draft unchanged, and checks the GraphQL error path separately.

### Field error extensions

Use `graphql.FieldError.extensions` to send public metadata with one error.
For example, a current client can use `code` to decide when to refresh while
an older client reads `exception.stale`. Put the conversion in
`graphql.Error.public_error` so every resolver can just `fail .Stale`.

```blood
pub enum ScoreError { Stale }

impl graphql.Error for ScoreError {
    fn public_error(e: Self) -> graphql.FieldError {
        let exception = std.json.object()
        exception.push("stale", .Bool(true))
        let metadata = std.json.object()
        metadata.push("exception", exception.finish())
        graphql.FieldError {
            message: "Please refresh your app.",
            code: "STALE_CLIENT_STATE",
            extensions: metadata.finish()
        }
    }
}
```

For `mutation { save }`, the error's `extensions` object is:

```json
{"code":"STALE_CLIENT_STATE","exception":{"stale":true}}
```

You can also set `extensions` directly when failing with `graphql.FieldError`.
It accepts a `std.json.Value` and defaults to `.Null`. Only a JSON object
contributes fields. The executor merges its top-level keys into that error
alone, keeping the last value for duplicate keys. Nested objects and arrays
pass through unchanged. The executor reserves `code` and `stacktrace` at
the top level, even when stack traces are disabled.

Only include information the client may see. [Production masking](plugins.md)
removes custom metadata from `INTERNAL_SERVER_ERROR` along with the original
message and stack frames. Public error metadata counts toward the response
byte budget. Request extensions are separate and never copied automatically.

### Code-first scalars

Use `graphql.Scalar` to project a domain value through its `std.Json`
implementation. List the scalar names on the service so the schema
generator treats the same type as a leaf in arguments and results.

```blood
@derive(std.Json, graphql.Scalar)
@std.Json(transparent)
pub struct StockCode { pub value: str }

@derive(graphql.Api)
@graphql.scalars(types:"StockCode, Decimal")
pub service Catalogue {
    @graphql.query
    fn price(code: StockCode) -> graphql.Decimal
}
```

`StockCode` accepts a JSON string. For stricter input, implement `std.Json`
with domain validation or wrap a refined type. The built-in `graphql.Date`
accepts calendar dates, `graphql.UUID` wraps `std.Uuid`, `graphql.Decimal`
retains digits and scale as a decimal string without an exponent, and
`graphql.JSON` wraps `std.json.Value`. See [the codecs](../graphql/wire_scalars.blood).
For mounted HTTP, `Execution.Scoped` and `ResponseCache.Typed` reuse the
validated schema and reattach generated codec functions on checkout.
Overlapping requests can build a separate schema while the slot is busy.
See [reactor bindings](reactor.md#configured-listener) for `ReactorApi`.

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

Derive `graphql.Output` on an enum of distinct output structs for a union. To expose shared fields, define their signatures in a trait and bind the enum to that trait on the service. Nesting `Content` inside `Node` makes `Content` inherit `Node.id`.

```blood
@derive(graphql.Output)
pub struct Post { pub id: graphql.ID, pub title: str, priv author_id: str }
@derive(graphql.Output)
pub struct Author { pub id: graphql.ID, pub name: str }

@derive(graphql.Output)
pub enum SearchResult { Post(Post), Author(Author) }

pub trait Node.Fields { fn id() -> graphql.ID }
pub trait Content.Fields { fn title() -> str }
@derive(graphql.Output)
pub enum Node { Content(Content), Author(Author) }
@derive(graphql.Output)
pub enum Content { Post(Post) }

@derive(graphql.Api)
@graphql.interface(Node: Node.Fields, Content: Content.Fields)
pub service Directory {
    @graphql.query
    fn search() -> Vec<SearchResult>
    @graphql.query
    fn nodes() -> Vec<Node>
    @graphql.field
    fn author(parent: Post) -> Author
}
```

`search()` returns `.Post(post)` or `.Author(author)`. For `nodes()`, return `.Content(.Post(post))` or `.Author(author)`. In both lists the concrete struct supplies `__typename`. Only matching fragments run, and a selected `Post.author` receives the original post with its private key.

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

For a materialized `Vec<SearchRow>`, reserve `Vec.with_capacity<SearchResult>(rows.len())` and iterate `for row in move rows { results.push(into_result(move row)?) }`. This allocates the destination vector once. Database decoding and GraphQL execution have their own allocations. With Blood's `sql` package you can also [decode directly into `Vec<SearchResult>`](typed-fields.md#decoding-mixed-sql-results).

```graphql
{
  search { __typename ... on Post { title author { name } } ... on Author { name } }
  nodes { id ... on Content { title } }
}
```

`Post` implements both `Node` and `Content`. `Author` implements only `Node`. A trait describes the GraphQL signature; the concrete struct and its resolvers supply the values. No Blood `impl` is required. For a computed field such as `fn label(prefix: str) -> Option<str>`, omit the resolver's parent parameter, loader wrapper and error type.

**Migrating from v0.2:** remove `@graphql.interface(fields: "id")` from the enum. Keep `@derive(graphql.Output)`, declare the field trait, and register it on each API that exposes the interface. State nullability explicitly with `Option`. An unregistered enum of objects remains a union. See the [typed contract](typed-fields.md#derive-contract) and [inheritance examples](../graphql/inheritance_tests.blood).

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

`Posts` and `Authors` are application services. Bind them alongside `Blog.Live` and any request-specific viewer. Additional parameters after the parent become GraphQL arguments. Only selected relationships execute. See the [runnable example](../examples/greetings/main.blood).

### Automatic loader batching

Outside GraphQL, [derive a standalone provider](../dataloader/README.md#generated-provider).
For pending I/O, [return typed rows from reactor providers](reactor.md#typed-dataloader-on-the-reactor).

**Optional compiler experiment:** [compile ordinary terminal reads](../design/loader-lowering/README.md)
with a custom loader or the built-in cache. The source frontend runs separately
from ordinary package builds.

To [bring your own DataLoader](custom-loaders.md), let a field return a typed key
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
bulk operation. See [loader semantics](typed-fields.md#loaders).

### Explicit parent batches

For specialized operations needing the whole parent group, use this signature in both the service and its layer (the annotation goes on the service only):

```blood
@graphql.field(name: "author", batch: true)
fn authors(parents: Vec<Post>) -> Vec<Result<Author, graphql.FieldError>> fails { graphql.FieldError }
```

Return one result per input in order, preserving duplicates. A selected field batches across nested lists under the same root. Separate aliases get separate calls. A wrong result count fails the entire group. See the [field contract](typed-fields.md) and [tests](../graphql/fields_tests.blood).

Use `Blog.execute` or the generated `Blog.Runner` for computed graphs. `Blog.schema()` supports inspection; JSON-only execution rejects computed schemas.

### Serving typed requests while a field waits

Choose `@derive(graphql.ReactorApi)` to [overlap DataLoader sources](reactor.md#typed-dataloader-on-the-reactor) on your HTTP server.
The field returns a key or `dataloader.Load<T>` synchronously. Supply
`poll_<source>` and `cancel_<source>` on the provider. The reactor retains
private parents, response positions and caches while it serves other requests.
Direct execution still uses the synchronous source. See the [live HTTP and
PostgreSQL example](../examples/backend/batches.blood) and the separate
[explicit handle API](reactor.md#typed-http-reactor).

For per-request authentication, use the [configured reactor](reactor.md#configured-listener)
with `Blog.Turns`. Install the authenticated services together on each turn.
Configure [provider notifications](reactor.md#waking-a-configured-operation)
to wake only operations with ready sockets, completed work or due timers.
Unsignalled providers can keep the 1 ms fallback.
The [inbox application](../examples/inbox/README.md) shows two authenticated
mailboxes, cursor pagination, pooled PostgreSQL reads and graceful shutdown.

### Request-scoped HTTP

For fixed dependencies the [mounted example](../examples/greetings/main.blood) uses `Execution.Scoped` to validate the schema once at startup. `Greetings.execute` builds a fresh schema per call. For services without computed fields, you can also obtain `Greetings.schema()?` once and provide `Greetings.Resolver` around `graphql.execute`.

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

Use `Profiles` as the `HttpHandler` in the [mounted app](#serving-graphql). Use `graphql.Response.error(401, "Sign in", "UNAUTHENTICATED")` to reject a request. [HTTP tests](../graphql/http_tests.blood) demonstrate isolation across requests.

### Manual schemas and effects

- `graphql.Schema.new([graphql.Definition { name: "hello", type_name: "String!" }])?` validates before serving. Reuse the resulting schema with `graphql.execute(schema, request)` or install `graphql.HttpHandler.Manual(move schema)` with your `Resolver` on one HTTP loop. For function-valued scalar codecs, construct the schema and register the codecs inside `HttpHandler.run` before calling `graphql.execute`. This keeps those functions out of `BoundServer.run`'s service environment.
- Implement `graphql.Resolver.resolve(call)` to access `parent` (type name), `name` (schema field), `response_name` (the key in the response), `args` and `source` (parent result). Declare database or other services on your layer with `needs`. Supply a deterministic layer in tests. [Execution tests](../graphql/execute_tests.blood) show nested fields, lists, errors and variables.
- Return a JSON value or fail with `graphql.FieldError { message: "Access denied", code: "FORBIDDEN" }`. Both strings are public. Keep diagnostics and credentials out of errors.

Use `call.parent` and `call.name` for dispatch and authorization. The client chooses `call.response_name` by aliasing the field:

```graphql
mutation {
  first: releaseMatch(ids: ["1", "2"]) { matches { id } }
  second: releaseMatch(ids: ["3"]) { matches { id } }
}
```

Both root calls have `call.name == "releaseMatch"`. Their `call.response_name` values are `"first"` and `"second"`, respectively. Each nested field has its own response name: the unaliased `matches` field receives `"matches"` in both calls. Compatible selections with the same response name merge into one call per parent.

If you construct `graphql.Call` directly in a test, set `response_name` to the alias or the field name. Existing literals that omit it default to `""`. The executor always supplies a response name.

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

Return a JSON object with a concrete `__typename` for each interface or union result. Field directives on the schema and the request appear in `call.directives` with coerced arguments.

To inspect custom SDL directives, use `schema.annotations_at("Query.search")` for a field, `schema.annotations_at("Query.search(limit:)")` for an argument, or `schema.annotations_at("")` for the schema. Extensions contribute directives in source order. `schema.sdl()` prints the merged definitions. Your application supplies the behavior of custom directives.

### Scalar coercion

On a manual schema, register a codec by GraphQL type name. For example, trim `String` variables and resolver results while preserving spaces in query literals and defaults:

```blood
priv fn trim_text(value: std.json.Value) -> Option<std.json.Value> {
    let text = value.as_str() ?? return .None
    .Some(.Str(text.trim()))
}

@derive(graphql.ScalarCodecs)
priv fn store_scalars() -> Vec<graphql.ScalarCodec> {
    [graphql.ScalarCodec { name: "String", parse_value: trim_text, serialize: trim_text }]
}
```

For direct execution, pass `store_scalars()` to `graphql.Schema.parse(sdl, store_scalars())?` and use `graphql.execute` as usual. The derive is optional for this path.

With `{"text":"  desk  "}`, a resolver that counts characters receives `"desk"` for `length(text: $text)` and `"  desk  "` for `length(text: "  desk  ")`. A `label` result of `"  desk  "` becomes `"desk"`. `ID` keeps its own rules.

For synchronous HTTP, provide the generated layer alongside your resolver (`Fields` here). `Execution.Sdl` parses and validates SDL once, before the listener binds. See the [complete server and query](../design/scalar-coercion/README.md#one-declaration-two-call-sites).

```blood
provide { Fields, store_scalars.Provider, graphql.Production,
          graphql.Execution.Sdl(sdl), graphql.DocumentCache.Memory(128),
          graphql.Server, graphql.AppExchange } {
    let (server, handle) = http.BoundServer.bind(http.ServerConfig { port: 4000 })?
    defer handle.release()
    server.run()?
}
```

With [operation middleware](plugins.md#operation-middleware), use `graphql.Production.WithMiddleware` and `graphql.ExecutionScope.Sdl(sdl)`. Both presets also have `Development` variants. Choose exactly one provider for the SDL layer: `store_scalars.Provider` or `graphql.ScalarCodecs.Standard` for ordinary coercion. The declaration must be deterministic, take no arguments and have no `needs` or `fails`. The server rebuilds the callback list on each operation.

For `String`, `ID`, `Int`, `Float` and `Boolean`, set any combination of these fields:

| Field | When it runs |
| --- | --- |
| `parse_value` | Once per supplied non-null scalar when binding variables, including leaves of input objects and lists. Reusing a variable reuses its parsed value. |
| `parse_literal` | On inline literals, operation and SDL defaults, and application directive arguments. `.Default` preserves standard built-in behavior. `.SameAsValue` reuses `parse_value`; `.Use(f)` chooses a separate parser. |
| `serialize` | On each non-null resolver result of this scalar type, including list items. |

Hooks receive a `std.json.Value` and return `Option<std.json.Value>`. They must be pure and bounded. A literal can be checked more than once or reused from a cached plan. Nulls bypass the hooks. Introspection, `__typename`, `@skip` and `@include` always use GraphQL rules, even when a variable also supplies an application argument.

Built-ins apply standard coercion **before** calling the hook. For example, integer `ID` input `42` reaches the parser as `"42"`. The hook must return a string for `String` or `ID`, a boolean for `Boolean`, a signed 32-bit JSON integer for `Int`, or a finite number for `Float`. Use `std.json.Value.from_i64` for integer results.

`.None`, `.Some(.Null)` or a wrong built-in result type rejects a value. A rejected variable produces `BAD_USER_INPUT`, a rejected query literal fails validation, and a rejected result produces a field error with its response path. Invalid SDL defaults, unknown names and duplicate registrations fail installation with `SchemaError`.

Custom SDL scalars use strings by default. Existing `schema.scalar("Email", parse_email, serialize_email)?` calls still work on custom-only schemas. `.Default` on a custom codec sends literals through `parse_value`. Register all codecs together in `Schema.parse` to affect defaults and annotations. Adding a built-in codec or selecting an explicit literal parser freezes the whole list. Build a new schema to change it.

Install a fresh `DocumentCache.Memory` with each executor. A response cache stores serialized bodies. Give every policy version its own `ResponseCache.Scope` in any shared or reused store, including memory (for example `store:v3:trim-v1` and `store:v3:standard`). Supply the same scope to `invalidate_response`.

The new policies cover manual single-result queries and mutations, including `Compiled.Manual`. Generated typed servers, reactors, workers, subscriptions, incremental delivery and federation retain their existing scalar APIs. See [built-in](../graphql/builtin_scalar_tests.blood) and [custom scalar examples](../graphql/sdl_tests.blood).

### Why no custom directives in the code-first API?

Use Blood services to enforce business rules and test their effects directly. [Directives and resolver policy](directives.md) follows a publishing mutation from an `@ownerOnly` declaration to a working ownership check, then tests it with two viewers and a fresh in-memory draft.

### Streaming query results

`fn posts() -> graphql.Stream<Post>` on a query or nested field exposes a
list (`[Post!]!`). `Blog.Incremental` delivers it in windows when the client
requests `@stream`. Each window can batch computed fields using private
parent data and the same request-local DataLoader. See [lazy lists](realtime.md#lazy-lists)
for producer ownership, cancellation and limits. `ReactorApi` also supports
[resumable delivery](realtime.md#resumable-delivery) on the listener.

### Subscription streams

Declare the event type on the service. `Stream<Post>` exposes `postCreated: Post!` on the GraphQL `Subscription` type. `Api`, `ConcurrentApi` and `ReactorApi` generate `Blog.subscribe(request)`. For idle subscribers on the reactor, use [resumable delivery](realtime.md#resumable-delivery).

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

Run `blood run subscriptions.main` from this checkout. The [complete example](../examples/subscriptions/main.blood) registers a listener, runs two mutations on another task and prints:

```jsonl
{"data":{"postCreated":{"title":"First","author":"Ada"}}}
{"data":{"postCreated":{"title":"Second","author":"Ada"}}}
```

- For a small finite source, return `graphql.Stream.from_values<Post>([first, second])`. For live events, create `let (stream,writer) = graphql.Stream.pair<Post>(64)` per subscriber and retain the publisher in the producer. This lets the reactor wake on publication or closure. `Stream.new` and `stream.sink()` also work with timed checks. Payloads must be portable across threads. Capacity defaults to 64 and is at least one.
- Send `move Result.Ok(post)` through the sink. `try_send` reports full and closed queues; the example removes slow readers. Release each sink when finished. Releasing the last sink closes the source after queued events. Sending `Result.Err` terminates the subscription with `graphql.SubscriptionError`, as does a resolver setup failure.
- Each event gets fresh typed stores, DataLoaders and [execution budgets](plugins.md#execution-budgets). Its deadline covers waiting for the event and resolving its fields. Nested field errors affect that response alone. `Stream<Option<Post>>` can emit a null event. The executor closes the receiver on every exit, including a limit error or `send` returning `false`.
- For a custom host, [disconnect checks](plugins.md#client-disconnects) are opt-in. To wake a blocked reader, close its producer sink. See [WebSockets, SSE, Redis PubSub and incremental query delivery](realtime.md) and [configured HTTP workers](plugins.md#configured-http-workers).

#### Manual subscriptions

Both `SourceStream.open` and `EventSource.next` receive a `graphql.Call` with the root field's schema name, response name and coerced arguments. For `subscription { latest: message }`, `call.name` is `"message"` and `call.response_name` is `"latest"`.

For a source that owns resources, provide `graphql.SourceStream` and call `graphql.open_subscription(move schema, request)?`. Its `open` method returns a handle. Each `stream.next()?` reads one root value and executes the selection with your `graphql.Resolver` layer. The stream closes on exhaustion or source failure. Call `stream.cancel()` when a client disconnects early. Keep the same source provider active throughout the stream.

Declare a `Subscription` root in SDL. Call `graphql.subscribe(move schema, request)?` once, then call `stream.next()` under request-scoped `graphql.EventSource` and `graphql.Resolver` layers. `EventSource.next(call, index)` returns `.Some(value)` for an event and `.None` to finish. Each event produces a separate response with its own errors. Drop the stream to stop reading. This synchronous API leaves transport and event delivery to the host. The built-in HTTP endpoint handles queries and mutations. See [subscription tests](../graphql/subscription_tests.blood).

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
