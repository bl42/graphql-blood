# Scalar coercion at server startup

Implemented in v0.8.0 for [#4](https://github.com/bl42/graphql-blood/issues/4). Scope: manual SDL schemas, direct execution and synchronous HTTP. See the [guide](../../docs/guide.md#scalar-coercion) and [measurements](performance.md).

## One declaration, two call sites

The store trims supplied `String` variables and resolver results. It preserves inline text, defaults and `ID`. The declaration is an ordinary function. Derive its provider only when using the server.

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

**Direct execution** uses the same list, with no service dependency for coercion:

```blood
let schema = graphql.Schema.parse(sdl, store_scalars())?
provide { Fields } { graphql.execute(schema, request) }
```

**HTTP startup** chooses the policy in the application bundle. `Execution.Sdl` takes SDL where `Execution.Manual` would take a prebuilt schema. The server needs no user-written adapter or middleware.

```blood
priv layer Fields: graphql.Resolver {
    fn resolve(call: graphql.Call) -> std.json.Value {
        if call.name == "label" { return .Str("  desk  ") }
        let text = (call.args.get("text") ?? .Null).as_str() ?? ""
        std.json.Value.from_u64(text.len())
    }
}

priv bundle Store = {
    Fields, store_scalars.Provider, graphql.Production,
    graphql.Server, graphql.AppExchange
}

pub fn main() needs { std.sys.Net, std.sys.Poll, std.sys.Clock }
    fails { std.sys.IoError, http.RouteConflict, graphql.SchemaError } {
    let sdl = "type Query { length(text: String!): Int! label: String! }"
    provide { Store, graphql.Execution.Sdl(sdl), graphql.DocumentCache.Memory(128) } {
        let (server, handle) = http.BoundServer.bind(http.ServerConfig { port: 4000 })?
        defer handle.release()
        server.run()?
    }
}
```

```graphql
query Compare($text: String!) {
  variable: length(text: $text)
  literal: length(text: "  desk  ")
  label
}
```

| Provider | Variables | Expected data |
| --- | --- | --- |
| `store_scalars.Provider` | `{"text":"  desk  "}` | `{"variable":4,"literal":8,"label":"desk"}` |
| Same server, same query | `{"text":" table "}` | `{"variable":5,"literal":8,"label":"desk"}` |
| `graphql.ScalarCodecs.Standard` | `{"text":"  desk  "}` | `{"variable":8,"literal":8,"label":"  desk  "}` |

`Standard` supplies an empty list. Only the new SDL bases require a provider. Existing `Production`, `Server`, `Execution.Manual(schema)` and typed bundles acquire no new dependencies. A provider alone has no effect on a prebuilt schema.

**With operation middleware**, select `ExecutionScope.Sdl` as the base instead. For example, to limit the store to reads of `length`:

```blood
provide { Fields, store_scalars.Provider, graphql.Production.WithMiddleware,
          graphql.ExecutionScope.Sdl(sdl), graphql.ExecutionScope.AllowRoots(["length"], []),
          graphql.DocumentCache.Memory(128), graphql.Server, graphql.AppExchange } {
    // Same bind and run.
}
```

For development, replace `Production` with `Development`. `Development.WithMiddleware` combines `Development` and `Execution.WithMiddleware`. The server's choice of middleware is independent of the codecs.

## What the hooks mean

| Field on `ScalarCodec` | When it runs | Omitted |
| --- | --- | --- |
| `parse_value: trim_text` | Once per supplied, non-null application scalar leaf at variable binding | Identity |
| `parse_literal: .Use(trim_text)` | Inline arguments, operation variable defaults, SDL defaults and application directive arguments | `.Default` |
| `serialize: trim_text` | Once per completed non-null application result leaf, including list items | Identity |

`parse_literal` takes a `LiteralParser` enum. `.Default` inherits the scalar's existing behavior: standard literal coercion for built-ins, `parse_value` for custom scalars. `.SameAsValue` opts into the variable parser explicitly. `.Use(f)` selects an independent function. A literal callback receives a decoded value; the executor checks GraphQL syntax and token kinds. It has no access to source spelling or the AST. Validation may evaluate a literal more than once; each evaluation starts from the original input. A cached constant can skip evaluation.

For example, `ScalarCodec { name: "String", parse_value: trim_text, parse_literal: .SameAsValue }` trims both input sources and leaves output alone. `ScalarCodec { name: "String", serialize: trim_text }` only trims results.

1. For built-ins, apply the library's normal coercion for that phase first. An `Int` hook cannot rescue `1.5` by doubling it. Integer `ID` input `42` reaches the hook as `"42"`; a `String` result of `true` reaches it as `"true"`. Require the hook to return a canonical JSON value: string for `String` and `ID`, boolean for `Boolean`, signed 32-bit integer for `Int`, finite number for `Float`. Never repeat permissive result conversion: returning `true` from a `String` serializer fails. Preserve the direct path for unconfigured types. Existing custom codecs keep their raw input and output contracts.
2. The binder owns list promotion, recursion, omission, defaults and nullability. Never send an already-bound variable through either input hook again, even when a query uses it twice or embeds it in a literal. Insert stored defaults as values. `null` bypasses callbacks; normal non-null rules still apply.
3. `.None` or `.Some(.Null)` from a hook rejects a non-null value. `Option` keeps input contents out of public errors. Invalid supplied values produce `BAD_USER_INPUT` before resolution. Invalid document literals produce `GRAPHQL_VALIDATION_FAILED`; invalid SDL defaults fail startup. Output failures use field paths, list indices and ordinary null bubbling. Hooks are deterministic, bounded CPU work. Cancellation and budgets remain executor responsibilities; there is no per-hook timeout or retry.

## Keep GraphQL metadata stable

Application policy never rewrites `__typename`, any `__schema`/`__type` subtree, their arguments, or built-in directive arguments such as `@include(if:)` and `@skip(if:)`. Identify them by schema position, even under aliases or fragments. Internal validation and federation keys get no new hooks. Keep built-in codecs out of subgraph registration in this scope, including `_service.sdl`.

Classify variable uses per selected operation, including reachable fragments, before binding. Only schemas with relevant hooks and control positions need this work. A variable used only for introspection or a built-in directive gets standard coercion, even when the application parser would reject it. For mixed use, retain the standard value for the control position and derive one application value from it. Apply the same split to an operation default. If the application use rejects, the operation fails. Keep usage information in the plan or operation template through cache hits and compiled execution; never cache supplied values. Validation must check both kinds of use, including skipped selections.

With a prefixing `String` policy, `query($n:String!){ meta:__type(name:$n){name} app:echo(text:$n) }` for `"Query"` must return `meta.name = "Query"` and `app = "out:V:Query"`. Inverting an application `Boolean` must leave `@skip` and `includeDeprecated` unchanged. Test literal, variable and default forms, including a rejecting control-only case.

Store original SDL expressions for applied directives as well as defaults, including which arguments were omitted. `Schema.sdl()` and introspection print source values; resolvers and `annotations_at` see decoded values. Reparse the printed SDL with a prefixing policy and assert one prefix, including nested input defaults.

## Installation and ownership

- `@derive(graphql.ScalarCodecs)` accepts a zero-argument `fn() -> Vec<graphql.ScalarCodec>` with no `needs` or `fails`. It emits a stateless layer calling that exact function. The underlying service is private. The public extension points are the function, `ScalarCodec` and the derive; first-party policies use the same API. Compose reusable declarations in the function, e.g. `[text_policy(), money_codec()]`. One list makes duplicate registrations an error independent of layer order. `Production` installs no implicit scalar provider.
- Choose one of `Execution.Sdl` or `ExecutionScope.Sdl`. Each requires exactly one provider. Missing or competing providers are wiring errors. Layer installation parses SDL once, validates names, defaults and annotations and finishes indexing before `bind`. Duplicate names, unknown names and non-scalars fail with `SchemaError`. The executor owns the frozen result. No mutable registry, application rebind callback or per-request policy selection.
- Both layers share one private installation and borrowing implementation. The ordinary layer delegates to `Execution.Manual` within that borrow; the middleware base supplies the same borrow to `ScopeSource.with_schema` and reuses manual completion. Both bind before any plan lookup, including observed requests. The existing `AllowRoots` and `ResponseCache.Scope` layers compose unchanged. No additional middleware phase.

## Implementation constraints

### Freeze the declaration

Any built-in registration or explicit literal policy opts the entire list into construction-only binding. Pass all custom codecs alongside it to `Schema.parse(sdl, codecs)`. This avoids reinterpreting pre-coerced defaults and annotations through a different list. To change the list, build a fresh schema.

- Keep the released `schema.scalar(name, parse, serialize)` for legacy custom-only schemas. Return `SchemaError` on a frozen schema or a built-in target, before mutation. No fourth positional argument.
- Guard both public code-generation helpers, `graphql.install_scalars` and `graphql.bind_scalar`, at the same boundary. Their checked preconditions permit only legacy bindings on an unfrozen target. They cannot introduce a built-in or explicit literal policy, append to a frozen list, or clear one with `[]`. Misuse of these low-level helpers is a programmer error. SDL and provider inputs use the fallible constructor and never reach those preconditions. Generated custom scalar installation and restoration keep their signatures.
- The HTTP installation exposes only borrows. Its private restoration path attaches the declared list to a fresh local schema before exposing it. The original frozen status survives storage, copying and restoration. Unsupported mounts such as `for_reactor` and `Subgraph.parse` reject the new policies with `SchemaError` before stripping or rebinding anything.

### Lifetime and caches

- Blood 0.0.25 refused native `BoundServer.run` with a captured `Schema` or function-valued layer parameter. Store portable parsed data and reuse one idle copy, cloning the frozen data on overlap. Build the small callback list locally per operation from the same lexically bound function. Never reparse SDL. No lock spans a callback, validation or execution. Return cleared data on every structured exit. The cost is an extra schema copy at startup and a small list per operation.
- Determinism is a contract, as for the hooks themselves. The derive removes provider state and service dependencies; it cannot prove absence of time-dependent intrinsics. Reject ordered-name drift as an internal configuration error before plan lookup, with no unconfigured fallback. Names alone cannot detect changed behavior.
- Reinstall the executor and its private plan cache together on a policy change. A response cache hit returns an already serialized body. Isolate the response store per installation or use a distinct `ResponseCache.Scope` for every schema and policy version in **any shared or reused store**, including memory. For example, `store:v3:trim-v1` and `store:v3:standard` must differ even for identical SDL and variables. Use the same scope for invalidation. The application owns the version; the response key does not include executor identity.

## Why this shape

| Alternative | Useful precedent | Choice for Blood |
| --- | --- | --- |
| [GraphQL.NET `ReplaceScalar`](https://github.com/graphql-dotnet/graphql-dotnet/blob/master/src/GraphQL/Extensions/SchemaExtensions.cs) | Replace a scalar by name throughout the schema, preserving the public type name. | Keep the name and SDL. Bind the hooks before decoding defaults so every use sees the same policy. |
| [GraphQL.js](https://github.com/graphql/graphql-js/blob/v16.11.0/src/type/definition.ts), [Apollo Server](https://www.apollographql.com/docs/apollo-server/schema/custom-scalars), [GraphQL Tools](https://github.com/ardatan/graphql-tools/blob/master/packages/schema/src/addResolversToSchema.ts) | Three independent functions. GraphQL.js defaults custom literal parsing through `parseValue`; Tools explicitly permits, and discourages, overriding specified scalars. | Keep familiar phase names and custom compatibility. Preserve built-in literal behavior by default and validate both sides of a transform. |
| [graphql-java](https://www.graphql-java.com/documentation/scalars/), [Sangria](https://github.com/sangria-graphql/sangria/blob/main/modules/core/src/main/scala/sangria/schema/Schema.scala), [Hot Chocolate](https://github.com/ChilliCream/graphql-platform/blob/main/src/HotChocolate/Core/src/Types/Types/Scalars/StringType.cs) | Separate runtime input, syntax-tree input and result paths. | Use the current JSON representation and pure, noncapturing Blood functions. The parser retains responsibility for literal syntax. |
| [async-graphql](https://github.com/async-graphql/async-graphql/blob/master/src/resolver_utils/scalar.rs), [gqlgen](https://gqlgen.com/reference/scalars/), [Caliban](https://github.com/ghostdogpr/caliban/blob/series/2.x/core/src/main/scala/caliban/schema/ArgBuilder.scala) | Model conversion with a scalar trait, marshal/unmarshal pair or type class. | Keep `@derive(graphql.Scalar)` for domain types. A single input conversion after binding loses the distinction between variables and literals required here. |
| Open service returning codecs, stacked registration layers, or request middleware | Blood services allow stateful providers and ordered wrappers. | A generated layer binds one declaration for startup and reuse. Order cannot change policy. Operation middleware runs after binding, too late to recover input origin. |

Different variable and literal normalization is an explicit application policy. Clients cannot infer it from SDL. Keep standard coercion as the default and document any opted-in transformation for clients.

## Verification

The [external consumer](../../scripts/consumer.sh) builds the example above with Blood 0.0.25. [Five HTTP listeners](../../scripts/scalars.py) cover production and development with and without `AllowRoots`, plus standard opt-out. Eight concurrent clients send 300 requests: 246 successes, 30 invalid inputs (400) and 24 denied operations (403). An invalid registration must produce `SchemaError` even with the port already occupied.

The [scalar tests](../../graphql/builtin_scalar_tests.blood) use a two-way rendezvous between resolvers to force overlapping requests on a shared installation when at least two workers are available. They also exercise non-idempotent transforms, metadata controls, SDL round trips, cached and compiled operations, rejected inputs, list paths, budgets, observed HTTP batches and scoped invalidation in a shared memory store. If the compiler reports a missing `ScalarCodecsProvider`, supply `store_scalars.Provider` or `graphql.ScalarCodecs.Standard`.

**Deferred:** generated typed servers, reactor, parallel workers, incremental delivery, subscriptions and federation retain their current APIs. No `Apply` decorator. Generated scalar, projected member and list paths currently bypass manual serialization. Require full parity for all of those paths before exposing typed opt-in through a single explicit server entry point. Keep the existing typed fast path when unconfigured.
