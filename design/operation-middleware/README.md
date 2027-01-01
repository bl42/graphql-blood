# Operation middleware for Blood

[Issue #3](https://github.com/bl42/graphql-blood/issues/3) · [Plugin guide](../../docs/plugins.md#operation-middleware) · [Competitive review](competition.md) · [Measurements](#performance)

One service wraps prepared, single-response queries and mutations:

```blood
pub service ExecutionScope {
    fn run(move call: Invocation) -> Completion
}
```

The executor selects the operation, validates the document and binds this request's variables before entering the first scope. The linear `Invocation` gives a layer one choice: reject, serve a checked cache hit, or forward once. Each entered layer can inspect the completion on the way out. The existing `Handler` still covers the entire decoded request, including preparation failures.

## Wiring

Given a generated `Shop` service with a `stock` query and cache hints:

```blood
let metrics = graphql.OperationMetrics.new()
defer metrics.close()
provide {
    Shop.Live, Shop.Runner, graphql.Production.WithMiddleware,
    graphql.ResponseCache.Memory(128),
    graphql.ExecutionScope.Typed,
    graphql.ResponseCache.Scope("catalog-v1",Shop.cache_hints(),"alice"),
    graphql.ExecutionScope.AllowRoots(["stock"],[]),
    graphql.Metrics.Operations(metrics),
    graphql.DocumentCache.Memory(128),
} {
    graphql.Handler.run(graphql.Request {query:"{stock}"})
}
```

This example needs `std.sys.Clock` and can raise `graphql.SchemaError` at installation. In an application, supply the grants and cache identity from trusted viewer state. Keep shared stores and metrics outside the per-request binding. See the [compiled benchmark consumer](../../benchmarks/scopes.blood).

**The last parameterized wrapper enters first.** The example runs as follows:

```text
Handler → Documents → Validation → prepare or reuse plan, bind variables
  Metrics.Operations
    ExecutionScope.AllowRoots       deny → 403, no cache lookup
      ResponseCache.Scope           hit → return to the outer layers
        application resource scope  optional, installed before ResponseCache.Scope
          executor → loaders → serialization → final limits
        commit or roll back
      store eligible successful queries
    return
  count outcome
persisted registration when eligible → Errors.format → HTTP response policy
```

Blood orders bare wrappers independently of their spelling order. Use parameterized wrappers when order matters. Putting a permission check **inside** a response cache lets a hit skip it. The [revocation test](../../graphql/operation_tests.blood) exercises this ordering with persisted requests, plan hits and an HTTP batch.

| Existing setup | To opt in |
|---|---|
| `Execution.Typed` or `Execution.Scoped` | Keep the generated runner and install `ExecutionScope.Typed` with your wrappers. The typed base reuses the HTTP schema slot and binds codecs before planning. |
| `TypedServer` | Use the above typed setup and `Server`. `TypedServer` already provides an executor. |
| `Execution.Manual(schema)` | Keep `Resolver`; use `ExecutionScope.Manual(schema)` with your wrappers. |
| `Execution.Federated(move graph)` | Bind `Resolver` and `Entities` alongside `ExecutionScope.Federated(graph)` and your wrappers. For a listener see [federation](#federation). |
| `ResponseCache.Typed(scope,hints,identity)` | Existing calls use the same cache middleware internally. To compose more scopes, use `ResponseCache.Scope(scope,hints,identity)` with the typed setup above. |

Existing installations need no changes. For each migration above, replace `Production` with `Production.WithMiddleware`. It combines the usual production defaults with the `Execution.WithMiddleware` adapter. With `Development` or custom settings, add the adapter directly.

## What a policy sees

```graphql
mutation Update($hide: Boolean!) {
  first: renameProduct(id: 1, name: "Desk") { id }
  ...AdminFields
}
fragment AdminFields on Mutation {
  deleteProduct(id: 2) @skip(if: $hide) { id }
}
```

With `hide: true`, `call.declared_roots()` contains `renameProduct` and `deleteProduct`. The built-in `AllowRoots` rejects an editor lacking delete permission. For an authorized caller, `included_roots()` returns just `renameProduct` under response key `first`, with `{"id":"1","name":"Desk"}` for an `ID!` input. With `hide: false` the route must account for both writes.

| [API](../../graphql/operation.blood) | Contract |
|---|---|
| `call.kind()` | `OperationKind.Query` or `.Mutation`. |
| `call.declared_roots()` | `[str]` of distinct schema names in first-declaration order. Includes skipped fields and spreads; excludes nested selections and other operations. |
| `call.included_roots()` | `Vec<RootField>` in first-included response order. Compatible repeats merge by response key. Distinct aliases remain distinct. Each entry exposes borrowed `name`, `response_name`, `args`, `output_type` and one-based `line` and `column`. |
| `call.next()` | Consume the invocation and return the next layer's `Completion`. Finish using borrowed root views before forwarding. |
| `call.reject(OperationError {message,code,status})` | Consume the call and return an errors-only response. Status defaults to 400; values outside 400–599 become 400. The message and code are public. |
| `done.outcome()` | `Success`, `Rejected`, `FieldError`, `Limited` or `Cancelled`, independent of diagnostic sampling. Parsing and validation failures occur before the first scope. |
| `done.response()` | Borrow the response before the outer error formatter and HTTP transport. |
| `done.abort(code)` | Consume the completion and suppress uncommitted data. An otherwise successful result becomes `Rejected`. Field errors retain their outcome and paths, with an additional public abort error. A rejection, limit or disconnect keeps its original response. |

An explicitly null variable at a defaulted non-null argument can produce a [field error with HTTP 200](../../graphql/execute_tests.blood#L69-L81). `included_roots()` fails with `OperationError` if **any** included root lacks usable arguments. Routing can therefore reject before the first write. Applications that only inspect declared names retain ordinary GraphQL partial results. Nested fields can still fail later.

## Transactions

The application supplies `Db` and the routing rule. Here is the shape of a database-backed layer; the [executable tests](../../graphql/operation_tests.blood) use an in-memory history to verify ordering, cancellation, rollback and cleanup.

```blood
priv layer AtomicCatalog(database: str): graphql.ExecutionScope
    needs { graphql.ExecutionScope, Db } {
    fn run(move call: graphql.Invocation) -> graphql.Completion {
        if call.kind() != .Mutation { return call.next() }
        let roots = call.included_roots() catch { e => return call.reject(move e) }
        if roots.is_empty() { return call.next() }
        let shard = route(database,roots) catch { e => return call.reject(move e) }
        Db.begin(shard) catch { e => return call.reject(unavailable(e)) }
        defer Db.release()

        let done = call.next()
        if done.outcome() != .Success || Db.rollback_only() {
            Db.rollback() catch { e => return done.abort(rollback_failed(e)) }
            return done.abort("TRANSACTION_ROLLED_BACK")
        }
        Db.commit() catch { e => return done.abort(commit_failed(e)) }
        move done
    }
}
```

Bind a fresh, idle database session to both the layer and resolvers in the same `provide`. A later binding cannot change an already constructed resolver. Route all included writes before acquisition and reject unsupported combinations. Protect mutable ownership checks inside the write. The driver owns deadlines, serialization on a single connection, failed acquisition cleanup and disposal of uncertain connections. An ambiguous commit may already be durable; never retry it automatically.

The executor checks watched cancellation before entering the chain and again at completion. A disconnect racing with commit cannot guarantee rollback. GraphQL [serial mutation execution](https://spec.graphql.org/September2026/#sec-Normal-and-Serial-Execution) cannot reverse an email, a remote service call or a separate commit. Use a domain veto when business failure is expressed as ordinary GraphQL data.

## Built-in plugins

- [Authorization](../../graphql/operation.blood): `ExecutionScope.AllowRoots(queries,mutations)` takes exact schema names. Include federation and introspection roots explicitly where allowed. The [publication example](../../examples/greetings/publishing_tests.blood) implements an application write quota using the same service.
- [Response caching](../../graphql/response_cache.blood): `call.cache_policy(scope,hints,identity)` checks the entire selected tree. `policy.lookup()` yields an opaque `CacheHit` for `call.cached(move hit)`. On a miss, `policy.save(mut done)` stores only eligible successes. Version private identities by viewer and permissions and the scope by schema, tenant and other output-affecting inputs. Follow the [public HTTP cache rules](../../docs/plugins.md#response-cache).
- [Operation metrics](../../graphql/observability.blood): `Metrics.Operations(metrics)` counts completions by operation kind and outcome. `metrics.render()` exports Prometheus text. Place it outside authorization to count denials or inside the cache to count executions. `Metrics.Prometheus` keeps its existing request-level counters.

## Federation

`Subgraph.for_requests()` consumes a parsed graph and returns a shareable `SubgraphTemplate`. Call `defer template.close()` at the owner. `template.with_codecs(codecs) { graph => ... }` installs `_Any` and application codecs for the duration of the callback. The [server example](../../examples/federation/main.blood) binds middleware there. One idle copy of parsed data is reused; overlapping requests may clone the original. No lock spans user code.

Custom federated codecs disable response caching. Keep a document cache tied to one immutable binding. An SDL default or applied directive can contain values decoded at startup; the template rejects rebinding a scalar reachable from those inputs. See [federation setup](../../docs/federation.md) for fixed codecs. A subgraph can authorize only the operation received from its router. Independently authorize entity representations.

## Boundaries

The middleware path covers configured single-result execution, including borrowed and owned requests, sampled diagnostics, fixed and variable plan hits, and each prepared HTTP batch element. Direct execution, compiled operations, suspended reactor turns, subscriptions and incremental delivery retain their existing behavior. The API exposes root metadata only. `graphql.Call` is unchanged.

## Performance

See [benchmark results and reproduction](performance.md).
