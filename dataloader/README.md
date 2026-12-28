# dataloader

Request-local bulk reads for Blood 0.0.25. This package has no dependencies.
Add just this entry to `deps` and run `blood pkg lock`:

```blood
Dep { name: "dataloader", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main", path: "dataloader" } }
```

Create a cache per request and per source. A repository can return rows in
any order. For example, a service returning `Vec<dataloader.Row<User,LookupError>>`
can be used like this:

```blood
let users = dataloader.Cache.new<User,LookupError>()
let results = users.load_many(["A","B","A"]) { keys => UserRepo.by_id(keys) }?
```

The callback receives `["A","B"]`. Results are `Vec<Result<User,LookupError>>`
in the original order, including duplicates. Repeat reads reuse both successes
and per-key errors. Missing and duplicate rows fail with `dataloader.Invalid`;
extra rows are ignored. Represent ordinary absence with `Option<User>`.

### Generated provider

For a single bulk source, derive the typed cache constructor and dispatch
function from its service. Supply the repository through a Blood layer.

```blood
@derive(dataloader.Api)
pub service Users {
    fn fetch(keys: Vec<str>) -> Vec<dataloader.Row<User,LookupError>>
}

pub fn page(ids: Vec<str>) -> Vec<Result<User,LookupError>>
    needs { Users } fails { dataloader.Invalid } {
    let users = Users.cache()
    Users.load_many(mut users,ids)?
}
```

Each `cache()` starts a fresh read phase. The generated adapter passes
unique misses to `fetch`, then returns results in caller order. Reuse the
same cache for further reads in the phase. Use a fresh one after a write
or a change of principal. Separate services can have separate layers.
For GraphQL's nonblocking dispatch see [typed reactor providers](../docs/reactor.md#typed-dataloader-on-the-reactor).

For callers that schedule work in stages, call `request(key)` for each key,
read `pending()` once, then `resolve(move rows)` or `reject(error)` for the
whole pending group. `get(key)?` reads one result. Replace the cache after a
write or change of identity. Bound key counts and chunk large backend reads.

If the repository and cache use different error types, `resolve_with` consumes
the repository rows and converts failures as it stores them. For example,
with a `Cache<User,str>` and `Vec<Row<User,LookupError>>`:

```blood
users.resolve_with(move rows, |move e: LookupError| { e.message })
```

Here `LookupError` has a `message: str` field. The converter should be pure:
the cache ignores unsolicited keys and a later duplicate invalidates the first
row. Ordered and out-of-order replies have the same semantics.

`Load<T>` describes a lookup by `.Key(str)` or an immediate `.Ready(T)` for an
executor that can gather decisions before fetching. `@dataloader.using`
identifies a source when an adapter needs to distinguish multiple sources.
See the [GraphQL adapter](../docs/guide.md#automatic-loader-batching).

## Independent reads with Blood tasks

Collect the keys for a batch before starting the fetch. Use Blood's `all`
when another read can run independently. This dashboard loads names in one
batch while the same provider counts online users:

```blood
namespace standalone

priv shareable service Directory {
    fn names(keys: Vec<str>) -> Vec<dataloader.Row<str,str>>
    fn online_count() -> u64
}

priv fn load_names(ids: Vec<str>) -> Vec<Result<str,str>>
    needs { Directory } fails { dataloader.Invalid } {
    let names = dataloader.Cache.new<str,str>()
    names.load_many(ids) { keys => Directory.names(keys) }?
}

priv fn dashboard(ids: Vec<str>) -> (Vec<Result<str,str>>,u64)
    needs { Directory, std.tasks.Tasks } fails { dataloader.Invalid } {
    all { load_names(ids)?, Directory.online_count() }
}
```

Provide `std.tasks.PoolTasks` and a `Directory` layer in the application.
For `["A","B","A"]`, a denied `B` can return `.Err("denied")` alongside
both `A` results and the online count. A missing or duplicate row instead
fails `load_names` with `dataloader.Invalid`, so `all` cancels and joins
its sibling. Use `all` where this shared failure policy makes sense.

If one batch supplies keys for the next, run those calls in sequence.
For GraphQL fields, the [reactor](../docs/reactor.md#typed-dataloader-on-the-reactor)
can schedule dependent batches while other sources are pending.

## Bring your own loader

`Loader<K,T,E>` defines key admission, pending work and borrowed results.
`Batch<K,T,E,L>` carries one implementation `L`. For example:

```blood
let batch = dataloader.Batch.new<str,User,LookupError,dataloader.Cache<User,LookupError>>()
let slots = batch.gather(["A","B","A"]) { mut cache =>
    let rows = UserRepo.by_id(cache.pending())
    cache.resolve(move rows)
}?
for slot in slots {
    match batch.read(slot)? {
        .Ok(user) => show_user(user),
        .Err(error) => show_error(error),
    }
}
```

`gather` returns one stable slot per input in order, including duplicates.
The callback runs only when there are pending keys. `read` borrows its
result; finish using it before the next mutation of the batch. Implement
`std.Default` and [the three loader operations](loader.blood) to replace the
store. The [adapter guide](../docs/custom-loaders.md) specifies their laws.
