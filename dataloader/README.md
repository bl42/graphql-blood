# dataloader

Request-local bulk reads for Blood 0.0.19. This package has no dependencies.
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

For callers that schedule work in stages, call `request(key)` for each key,
read `pending()` once, then `resolve(move rows)` or `reject(error)` for the
whole pending group. `get(key)?` reads one result. Replace the cache after a
write or change of identity. Bound key counts and chunk large backend reads.

`Load<T>` describes a deferred `.Key(str)` or immediate `.Ready(T)` for an
executor that can gather decisions before fetching. `@dataloader.using`
identifies a source when an adapter needs to distinguish multiple sources.
See the [GraphQL adapter](../README.md#automatic-loader-batching).
