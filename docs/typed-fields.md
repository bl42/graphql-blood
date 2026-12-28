# Typed field resolvers

Development branch, Blood 0.0.25. Scope: typed computed fields for the existing query/mutation subset, including lists and request-scoped effects. See the [working example](../examples/greetings/main.blood).

## Start with the application

```blood
@derive(graphql.Output)
pub struct Post {
    pub id: str
    pub title: str
    priv author_id: str
}

@derive(graphql.Output)
pub struct Author { pub name: str }

@derive(graphql.Output)
pub struct Comment { pub text: str, priv author_id: str }

@derive(graphql.Api)
pub service Blog {
    @graphql.query
    fn posts() -> Vec<Option<Post>>

    @graphql.field
    fn author(parent: Post) -> Author fails { BlogError }

    @graphql.field
    fn comments(parent: Post, limit: Option<i32>) -> Vec<Comment> fails { BlogError }

    @graphql.field(name: "author")
    fn comment_author(parent: Comment) -> Option<Author> fails { BlogError }
}
```

```graphql
type Query { posts: [Post]! }
type Post { id: String!, title: String!, author: Author!, comments(limit: Int): [Comment!]! }
type Comment { text: String!, author: Author }
type Author { name: String! }
```

One service declares the graph. Applications split the work across ordinary services. For example, `Posts`, `Authors`, `Comments` and `Viewer` are application dependencies. `BlogError` is an application enum implementing `graphql.Error`; each operation may declare one mapped error type. The following layer assumes matching repository signatures.

```blood
pub layer Blog.Live: Blog needs { Posts, Authors, Comments } {
    fn posts() -> Vec<Option<Post>> { Posts.list() }
    fn author(parent: Post) -> Author fails { BlogError } {
        Authors.require(parent.author_id)?
    }
    fn comments(parent: Post, limit: Option<i32>) -> Vec<Comment> fails { BlogError } {
        Comments.for_post(parent.id, limit)?
    }
    fn comment_author(parent: Comment) -> Option<Author> fails { BlogError } {
        Authors.find(parent.author_id)?
    }
}
```

`Authors.Live` may itself need `Viewer`, permissions or a request-local cache. Inside `HttpHandler.run`, authenticate the request first, then `provide { Viewer.Fixed(user), Authors.Live, Posts.Live, Comments.Live, Blog.Live } { Blog.execute(operation) }`. Bind any `graphql.Context` provider its consumers need in that same scope. The viewer is shared within a request; the parent is the particular object being completed. Construct a `Post` in its home namespace or supply a constructor there.

For fixed dependencies install `Blog.Runner` and `graphql.Execution.Scoped` in the [HTTP app](../README.md#one-http-server). Layers outside the handler live across requests. Never bind a request identity there. A plain `PostFields` service can own field logic; delegate to it from `Blog.Live`. There is no global discovery or merging of separately derived services. Blood reflects only the target service's operations.

## Derive contract

- Exactly one of `@graphql.query`, `@graphql.mutation`, `@graphql.field` marks each exposed operation. Helpers stay hidden. Reserve generated names even for helpers. Require a query root. `field` accepts only a literal string `name:` and a literal boolean `batch:` (both optional; batching defaults to false). Reject duplicate keys even when values agree, unknown keys, positional arguments, wrong literal types, repeated markers and conflicting markers.
- For an ordinary field the first parameter, by position, must be a borrowed, concrete struct with `@derive(graphql.Output)`. Reject missing, mutable, moved, optional, scalar, list and generic parents. The parent is never a client argument. Remaining arguments and return wrappers follow the existing scalar, `Option` and `Vec` rules. Do not infer a field by parameter name.
- Resolve by `(parent type identity, GraphQL field name)`. Check GraphQL names and reserved `__` prefixes, duplicate type names, duplicate bindings and collisions with stored fields. Never let a computed field reuse a private key's name. Reject two methods targeting the same coordinate even if their arguments differ. Alias syntax in the query is independent of `name:`.
- Starting from root results, walk public stored fields and computed results, unwrapping lists and optionals. Iterate to a fixed point by type identity; cycles are legal, disconnected field parents are errors. A type can have just computed fields. Reject empty reachable objects. Diagnostics identify the operation, parameter or coordinate.
- A payload enum exposes a union by default. Bind [typed field traits](guide.md#typed-unions-and-interfaces) in one service annotation, e.g. `@graphql.interface(Node: Node.Fields, Content: Content.Fields)`. The keys must name reachable payload enums. The values are Blood traits with field signatures. A variant wrapping another registered interface makes that child implement the enclosing interface and its ancestors. Only interfaces may nest this way. Direct variants must be distinct. Multiple paths to the same concrete type share one possible type and one dispatch index.
- Field traits specify names, arguments and result types, including nullability. Use the concrete struct as the parent of computed fields; `@graphql.field(name: "label")` lets different methods expose the same field name. Stored fields and resolvers must satisfy the contract after unwrapping loader and batch results. Results may narrow to a subtype or strengthen nullability, including inside lists. Arguments must agree by name and type. Extra arguments must be optional and are selectable on the type declaring them.
- `@derive(graphql.Output)` emits the usual projection and an internal marker implementation for typed traversal. Require the marker via generated trait bounds on each computed parent and every stored object ancestor leading to one. A handwritten `Output` alone lacks that marker; refuse it there rather than bypass custom redaction. Manually implementing the internal marker is unsupported. Subtrees without computed descendants still use their `Output` implementations, including custom ones. Private fields participate in neither schema nor projection. Use dedicated output types.

## Decoding mixed SQL results

With Blood's optional `sql` package, add `@derive(sql.Row)` to the [guide's `SearchRow`](guide.md#typed-unions-and-interfaces). Use its column mapping to implement `sql.Row` for the enum. The query returns one vector of typed results and keeps the discriminator out of the public schema.

```blood
impl sql.Row for SearchResult {
    fn columns() -> Vec<str> { SearchRow.columns() }
    fn from_indexed(r: sql.Record, map: [u32]) -> SearchResult fails { sql.Error } {
        let row = SearchRow.from_indexed(r, map)?
        into_result(move row) catch { graphql.FieldError { .. } => fail sql.Error.Decode }
    }
}

pub fn search_rows() -> Vec<SearchResult> needs { sql.Db } fails { sql.Error } {
    sql.query_as<SearchResult>(
        "SELECT 'post' AS kind,id,title AS label,author_id FROM posts UNION ALL SELECT 'author',id,name,NULL FROM authors",
        [],
    )?
}
```

This example assumes text IDs. Use an explicit `ORDER BY` when clients require a particular order. `sql.Row` reads a borrowed `sql.Record`, so decoding long text into an owned `str` can allocate. Moving the decoded fields into the variant avoids a second string copy. The application layer chooses how to map `sql.Error` into a public GraphQL error.

## Execution contract

1. Reuse the validated schema and `prepare` plan. Validate the entire selected operation, including skipped fields, before any resolver effects. Preserve existing size limits, duplicate response-key rejection, directive filtering, context and error mapping.
2. The derive emits a runner with one local store per traversed type. The execution frame tracks indices into those stores, the response tree and a stack of pending selections. A single-parent method borrows the corresponding value. No private keys enter the projected JSON or request context. Owned parents stay alive until the operation finishes. Only the finite selection plan is traversed, even for cyclic schema relationships.
3. Complete `Option` and `Vec` recursively. Null parents and empty lists have no child work. `__typename` needs no user call. Read selected stored fields from typed parents. Only selected computed occurrences invoke application methods. Independent aliases get independent coerced arguments, paths and results. Preserve response order and list indices. Finish each top-level mutation and its children before starting the next. No promise of sibling evaluation order. Do not run a later mutation if non-null failure already nullified the root.
4. `Option<Author>.None` is successful absence. A failed lookup for `Author!` needs a mapped domain failure. Emit each failure once at its aliased path, bubble null through non-null wrappers to the nearest nullable slot and retain unaffected siblings. A missing projected key remains an internal field error. Never send raw domain diagnostics or parent contents to clients.
5. For a graph with computed fields, `Blog.execute` and `Blog.Runner` are the execution entry points. Both use the same typed completion path. `Execution.Scoped` builds once at startup; `Blog.execute` builds per call. Keep `Blog.schema()` for inspection and mark its sealed result as requiring typed execution. Keep the required generated `Blog.Resolver` symbol, but its JSON-only `resolve` always fails with an internal `FieldError` before touching application services.
6. Passing a computed schema to manual `graphql.execute` returns HTTP 500 with `INTERNAL_SERVER_ERROR` before parsing or effects. `HttpHandler.Manual` rejects it with `SchemaError` before dispatch. Manual schemas and derived APIs without `@graphql.field` retain their existing execution behavior, including JSON resolver composition.

## Batching when a list would cause N+1

### Loaders

`dataloader.Load<T>` on a query, mutation or computed field defers completion until the executor has collected keys. The resolver runs once per live parent. Return `.Key(str)` for a lookup, `.Ready(T)` for an immediate value or use `fails` for a local failure. A synchronous repository call inside an ordinary resolver still runs immediately.

An unmarked service operation taking `Vec<str>` and returning `Vec<dataloader.Row<T,E>>` connects the generated runner to a source. Its layer can delegate to any service in `needs`. Bind a field to a specific operation with `@dataloader.using(source: "by_email")` when multiple sources return `T`. Each source has an independent cache. Each row contains `key` and `result: Result<T,E>`; implement `graphql.Error` for `E` at the application boundary. Missing and duplicate rows produce errors at the affected paths. Extra rows are ignored. A whole-call failure affects all pending keys. Values and errors are cached for this execution, including duplicate keys across selections. Use compact, cloneable values.

Each alias projects its own selection from the cached row. For objects without computed descendants, the executor borrows the row during projection, including when the object is optional. Objects needed as parents for later computed fields still enter the typed store. Failed keys keep their own response paths, even when several keys share a whole-call error.

Sibling loader selections, including query aliases, gather keys before completion. Nested fields can add new batches after their parents resolve. Root mutations run serially and reset all loader caches before each step. Keep key selection free of writes: it may run before a sibling's failure bubbles. Keys must distinguish arguments and authorization scopes that change a result. Bound list sizes and chunk large reads in the repository. The synchronous executor does not suspend arbitrary calls or merge across requests.

### Explicit batches

For a bulk backend that needs entire parents replace the single `author` declaration with:

```blood
@graphql.field(name: "author", batch: true)
fn authors(parents: Vec<Post>) -> Vec<Result<Author, BlogError>> fails { BlogError }
```

The schema stays `Post.author: Author!`. The outer vectors and `Result` are execution details. Require a borrowed `Vec<P>` and a `Vec<Result<R,E>>`, with `E: graphql.Error`; an optional whole-call failure must use the same `E`. `R` follows ordinary output rules, including `Option` for absence. Reject malformed envelopes. No inferred batching for ordinary list returns.

For each selected occurrence within one root field, collect all live non-null parents across list boundaries. An occurrence is one node of the validated selection plan with one set of coerced arguments, independent of runtime indices. Resolve its ancestors first. Call the batch method once for the entire nonempty group, even for a singleton. Never merge different plan nodes, aliases, requests or mutation steps. No call for an empty group.

Keep an ordered path per input, traversing lists in index order and skipping null slots. Keep duplicates. The application may deduplicate authorized keys and chunk repository reads internally, then restore input order. Return exactly one result per parent. Check length before consuming any result; on mismatch discard the vector and report a generic internal error at every affected path. No process-wide loader or cache is implied.

For example, with a batch declaration for `Comment.author`, `posts { comments { by: author { name } } }` over two posts with two comments and one comment makes **one** author call. Its three slots map back to `posts[0].comments[0].by`, `posts[0].comments[1].by`, and `posts[1].comments[0].by`.

Record every already-returned item failure at its original response path before bubbling any nulls. A whole-call failure maps to every affected path. Keep those errors even if bubbling subsequently nulls the whole list. For `[Post!]!`, a batch with failures at indices 0 and 2 returns `data: null` and both paths. A sequential resolver may stop after index 0. Never invent errors for work that did not run. Equivalence requires identical data and equivalent mapped errors for evaluated occurrences, independent of error ordering or additional occurrences evaluated in the batch.

## Verification

- Compile and run as an external Blood dependency, including a stored wrapper containing `Vec<Option<Post>>`, a nested computed `Comment.author`, and two posts with different private keys sharing a viewer. Repeat with another viewer. Querying `author_id` or passing `parent:` must fail validation before any lookup.
- For `feed: posts { by: author { name } }`, a denial at index 1 yields path `["feed",1,"by"]`, nulls only that post for `[Post]!`, and nulls `data` for `[Post!]!`. Verify nullable absence, nested lists, null parents, empty lists, partial errors and mutation ordering.
- Omitted and skipped relationships make zero lookups. Two aliases of `comments` with different limits preserve separate results. `Post.author` and `Comment.author` dispatch independently. A cyclic relationship completes only the selected depth.
- Compare single and batch results under the equivalence rule above. Prove one bulk call across the two nested comment lists above, including duplicate IDs and gaps, and correct indexed paths. Test wrong lengths, multiple errors under `[Post!]!`, per-item and whole-call failure, and no reuse across identities.
- Compile refusals for every invalid signature, duplicate marker argument, name collision, unreachable parent, unmapped error and missing traversal marker. Exercise `Blog.execute`, real HTTP, request-scoped handlers, all three manual wiring failures and manual execution.

See [native execution tests](../graphql/fields_tests.blood), [external package tests](../scripts/consumer-tests.txt), [compiler refusal cases](../scripts/consumer.sh) and the [HTTP smoke test](../.github/workflows/test.yml). The default executor is synchronous. [Concurrent query roots](plugins.md#concurrent-query-roots) keep operations with multiple loader-bearing roots on one frame. A batch borrows the parent store when it covers every entry in order. Otherwise the executor copies the selected parents in occurrence order. Stores retain values for the whole operation, so bound list sizes and use compact output types.
