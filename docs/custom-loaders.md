# Bring your own DataLoader

Use the [two package dependencies](guide.md#use-as-a-package) at the same revision.
In a typed API, give a field a key type `K` and name a source taking
`mut batch: dataloader.Batch<K,T,E,L>`. Blood checks the key and loader types.
The GraphQL field returns `T`. Neither the key nor the source appears in the schema.

```blood
@derive(graphql.Api)
pub service Blog {
    @graphql.query
    fn posts() -> Vec<Post>

    @graphql.field
    @dataloader.using(source:"users")
    fn author(parent: Post) -> AccountKey fails { Denied }

    fn users(mut batch: dataloader.Batch<AccountKey,Option<User>,LookupError,Directory>)
}

pub layer Blog.Live: Blog needs { Posts, Policy, Users } {
    fn posts() -> Vec<Post> { Posts.list() }
    fn author(parent: Post) -> AccountKey fails { Denied } {
        Policy.author_key(parent)?
    }
    fn users(mut batch: dataloader.Batch<AccountKey,Option<User>,LookupError,Directory>) {
        Users.dispatch(mut batch.loader)
    }
}
```

Here `Policy.author_key` checks access and returns a tenant and user ID. `Denied`
and `LookupError` implement `graphql.Error`. Install the application layers with
`Posts.Live, Policy.Live, Users.Live, Blog.Live, Blog.Runner` in the [HTTP app](../README.md#one-http-server).
The `Users` layer can choose the backend, split a batch, retry, or cache externally.
`Directory` is the concrete request state, selected at compile time. Changing
its type also changes the source signature. No runtime registry is involved.

See the [independent implementation](../graphql/custom_loader_tests.blood) for a
small composite-key loader that dispatches in pairs. The [external consumer](../scripts/consumer-tests.txt)
uses `dataloader.Cache` through the same interface. The original
[`Load<T>` API](guide.md#automatic-loader-batching) still supports early `.Ready`
values and string keys. Arbitrary resolver bodies calling a synchronous repository
are outside the automatic grouping supported by this API.

## Contract

Implement `std.Default` and [`dataloader.Loader<K,T,E>`](../dataloader/loader.blood).
`Batch` contains the loader itself. GraphQL records response positions and local
errors, leaving key indexing and result storage to the loader.

| Method | Required behavior |
|---|---|
| `default()` | Return fresh, empty, inexpensive state. Keep I/O in the dispatch layer. |
| `admit(mut state, key, allow_new)` | Return `(slot, fresh)` with a stable index below `std.u64.MAX`. Duplicates and cached hits return their original slot and `false`. A first admission costs one credit. When `allow_new` is false, accept hits and fail `NotFound` on misses without inserting them. |
| `pending_count(state)` | Count distinct admitted keys still awaiting dispatch. No side effects. |
| `read(state, slot)` | Return `.Ok(view T)` or `.Err(view E)` backed by the state. Signal `dataloader.Invalid.Missing` or `.Duplicate` for invalid results. Use `.Ok(.None)` for normal absence with `T = Option<User>`. |

For a service with [lazy lists](realtime.md#lazy-lists), also implement
`dataloader.StreamLoader.discard_pending(mut state: Self)`. Null propagation
can abandon a group after gathering its keys. Remove only unsettled keys,
preserving slot numbers and cached successes and errors. The built-in
`Cache` does this automatically. The [external reactor example](../scripts/reactor-driver.txt)
shows the equivalent for a custom loader.

The hidden operation is infallible and must settle every pending slot before
returning. Represent a backend outage as an error for each pending key, e.g.
`batch.loader.reject(.Offline)` on a `Cache`. A source may be called again for
new keys discovered in later selections. Preserve previous slots and errors.
Source code is trusted: GraphQL cannot independently verify key equality or
backend completeness without maintaining a second index.

Check policy before returning a key. Include all relevant tenant, visibility
and locale inputs in key identity, including in shared caches. A skipped field
does no lookup. Sibling aliases may share results while retaining independent
response paths. The executor checks cancellation before dispatch and charges
`max_loader_keys` across the operation. A blocking dispatch must cooperate with
[in-flight cancellation](backend.md) itself. One GraphQL batch may issue several
backend requests; diagnostics count the dispatch.

State lives in the typed execution frame, separately for each named source.
Compiled operations get fresh state on each run, subscription events start fresh,
and root mutations clear loader state without refunding credits. A standalone
caller [owns the batch lifetime](../dataloader/README.md#bring-your-own-loader).

See the [performance review](../benchmarks/loaders/README.md) for timing,
allocation counts and raw samples for existing applications.
