# Apollo Federation 2 subgraphs

Run `blood run federation.main -- 4001 catalog` and `blood run federation.main -- 4002 shipping` in separate terminals. The [example](../examples/federation/main.blood) exposes `/graphql` on loopback. Point a gateway at both addresses and query `{ products { id name shippingCost } }`. The catalog owns `weight`; the gateway passes it to shipping because `shippingCost` declares `@requires(fields:"weight")`.

```blood
let g = graphql.Subgraph.parse(r#"type Product @key(fields:"id") {
    id: ID!
    weight: Int! @external
    shippingCost: Int! @requires(fields:"weight")
}"#)?
```

For a single event loop with fixed services, provide `graphql.Resolver` and `graphql.Entities`, then `graphql.Production`, `graphql.Execution.Federated(move g)`, `graphql.Server` and `graphql.AppExchange` around the application's `http.BoundServer`. This reuses the validated SDL and reinstalls `_Any` for each request.

The [example](../examples/federation/main.blood) uses [operation middleware](plugins.md#operation-middleware). It builds `let template = g.for_requests()?` at startup and calls `defer template.close()`. Inside `HttpHandler`, `template.with_codecs(codecs) { graph => ... }` lends an independent subgraph to the callback. Bind the caller, resolver, entity provider, `Production.WithMiddleware`, `ExecutionScope.Federated(graph)` and policies together there. The callback returns a `graphql.Response`. A failed binding raises `SchemaError` before entering it.

The template stores parsed data and reuses one idle copy. Overlapping calls can clone the parsed data. Pass `[]` for the built-in `_Any` codec alone. Custom codecs belong to each binding and disable response caching on this path. A scalar reachable from an SDL default or an applied directive argument may already have decoded values. Bind those codecs at `Subgraph.parse` and use the resulting graph directly in a request-local `ExecutionScope.Federated(graph)`. `for_requests()` accepts only the built-in codec.

The runtime adds `_service` even to a subgraph without application query fields. `_service.sdl` preserves your source and adds a Federation v2.9 `@link` unless already supplied. Execution-only definitions stay out of composition.

SDL accepts `@cost(weight:2)` and `@listSize(assumedSize:3)` for router demand control. Code-first references also accept `@graphql.cost(field:"name",weight:2)` and `@graphql.tag(field:"name",name:"catalog")`. These annotations inform composition and routing. Configure local execution budgets independently.

`_entities` is present only for resolvable object keys. `Entities.resolve` gets one ordered batch of up to 4,096 representations with `__typename` and a matching key. Return the same number of rows, preserving order, duplicates and types. Include `__typename` on each object and use null for a missing row. Keys may be repeated, compound or nested. `resolvable:false` keys cannot trigger a lookup. Use `Entities.None` for a subgraph with no lookups.

**Trust boundary:** restrict the endpoint to authenticated gateway traffic. Discovery restrictions do not hide `_service`. Authorize each representation, validate any extra fields and enforce your own access rules. The router interprets composition and policy directives; a direct caller can supply external values. The native server validates key shapes and delegates lookups to application code.

Use unaliased directive imports. The gateway owns composition, query planning and routing. Verify composition in CI when the schema changes.

## Code-first services

Append `typed` to each command above to run the generated [catalog](../examples/federation/catalog.blood) and [shipping](../examples/federation/shipping.blood) instead. Each is an ordinary Blood service with root operations and hidden reference methods:

```blood
@derive(graphql.Federated)
priv service Store {
    @graphql.query
    fn products() -> Vec<Product>
    @graphql.key(fields:"id")
    @graphql.reference(source:"lookup")
    fn product(id: graphql.ID) -> dataloader.Load<Option<Product>>
    fn lookup(keys: Vec<str>) -> Vec<dataloader.Row<Option<Product>,graphql.FieldError>>
}
```

Use `@derive(graphql.Output)` on `Product`. Provide your service layer and pair `Store.subgraph()?`, `Store.Resolver` and `Store.Entities` with the federation layer above. `Store.execute` keeps federation endpoints hidden.

`@graphql.reference` can also return `Option<Product>` directly. A reference and its source can fail with `graphql.FieldError`. A missing entity returns `.None`; a failed batch fails `_entities`. Each entity type has one reference and one space-separated key of public scalar fields. Parameter names and types must match the key and any required external inputs. Loader batches deduplicate per type and restore representation order, including duplicates. Return a row for each requested key.

Place field directives on the reference, naming a public output field with `field:`. The supported annotations are `@graphql.external`, `@graphql.r#requires(fields:...)`, `@graphql.provides(fields:...)`, `@graphql.r#shareable`, `@graphql.inaccessible`, `@graphql.cost(weight:...)`, `@graphql.tag(name:...)` and `@graphql.override(from:...)`. `r#` escapes Blood keywords. Composition checks cross-service constraints. This derive supports root queries and mutations returning projected data, with at least one query. Use SDL for nested or repeated keys, entity-only subgraphs or more complex directive sets.

## Verification

The [CI driver](../scripts/federation.mjs) starts two native processes and composes their actual SDL with Apollo Gateway 2.14.5. Its test-only Apollo Server 5.5.1 uses GraphQL.js 16.15.0 for gateway compatibility. The core GraphQL.js 17 and Apollo Server 6 reference tests run separately.

With `TRIALS=1000` one local run measured 106 ms from process startup through composition, 670 checked cross-subgraph operations/s and 132,980 checked entities/s directly against shipping (100 per request). The serial loopback driver checks JSON on each operation. The endpoint uses in-memory data; these rates include client work and exclude production database latency.

A separate 500-trial code-first run measured 82 ms through composition, 1,008 gateway operations/s and 194,438 direct entities/s. The matching SDL run measured 94 ms, 1,069 operations/s and 180,530 entities/s. Single runs are sensitive to scheduling and warmup.
