# Apollo Federation 2 subgraphs

Run `blood run federation.main -- 4001 catalog` and `blood run federation.main -- 4002 shipping` in separate terminals. The [example](../examples/federation/main.blood) exposes `/graphql` on loopback. Point a gateway at both addresses and query `{ products { id name shippingCost } }`. The catalog owns `weight`; the gateway passes it to shipping because `shippingCost` declares `@requires(fields:"weight")`.

```blood
let g = graphql.Subgraph.parse(r#"type Product @key(fields:"id") {
    id: ID!
    weight: Int! @external
    shippingCost: Int! @requires(fields:"weight")
}"#)?
```

Pass the parsed subgraph by borrow to the listener. Provide your `graphql.Resolver` and `graphql.Entities` layers, then `graphql.Federation(g)`, `graphql.Production`, `graphql.Execution.Manual(g.schema)` and `graphql.Server`. `graphql.listen(port)?` serves the resulting subgraph. The runtime adds `_service` even to a subgraph without application query fields. `_service.sdl` preserves your source and adds a Federation v2.7 `@link` unless already supplied. Execution-only definitions stay out of composition.

`_entities` is present only for resolvable object keys. `Entities.resolve` gets one ordered batch of up to 4,096 representations with `__typename` and a matching key. Return the same number of rows, preserving order, duplicates and types. Include `__typename` on each object and use null for a missing row. Keys may be repeated, compound or nested. `resolvable:false` keys cannot trigger a lookup. Use `Entities.None` for a subgraph with no lookups.

**Trust boundary:** restrict the endpoint to authenticated gateway traffic. Discovery restrictions do not hide `_service`. Authorize each representation, validate any extra fields and enforce your own access rules. The router interprets composition and policy directives; a direct caller can supply external values. The native server validates key shapes and delegates lookups to application code.

This is SDL-first subgraph support. Use unaliased directive imports; `@link` import objects, arbitrary namespaced directives and automatic code-first entity derivation are outside this API. The gateway owns composition, query planning and routing. Verify composition in CI when the schema changes.

## Verification

The [CI driver](../scripts/federation.mjs) starts two native processes and composes their actual SDL with Apollo Gateway 2.14.5. Its test-only Apollo Server 5.5.1 uses GraphQL.js 16.15.0 for gateway compatibility. The core GraphQL.js 17 and Apollo Server 6 reference tests run separately.

With `TRIALS=1000` one local run measured 106 ms from process startup through composition, 670 checked cross-subgraph operations/s and 132,980 checked entities/s directly against shipping (100 per request). The serial loopback driver checks JSON on each operation. The endpoint uses in-memory data; these rates include client work and exclude production database latency.
