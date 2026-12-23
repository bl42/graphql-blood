# Automatic batching for Blood services

**Design for review · 23 December 2026** · [Current API](https://github.com/bl42/graphql-blood/blob/3f7022eecf0e6ba0eb1121feed3fcdf51159b11e/docs/typed-fields.md) · [Behavior](contract.md) · [Compiler requirements](compiler.md) · [Experiments](evidence.md)

```blood
fn author(parent: Post) -> User fails { UserError } {
    Users.by_id(parent.author_id)?
}
```

That is the entire resolver. It reads the private key from the borrowed parent, calls the installed service and returns a real `User`. An ordinary `?`, early return, denial, dependent lookup or recovery has its usual meaning. The resolver does not yield a promise, describe a key, select a loader or implement a second bulk method.

**Where does batching happen?** The repository marks a shareable read with `dataloader.load`. GraphQL supplies the group and schedules independent fields automatically. That is all the example below needs.

Two more operations cover work GraphQL cannot see. A helper can use `dataloader.map` to declare the items of a list independent. A CLI or a command can use `dataloader.group` to set the cache lifetime and limits. The same domain service works in all three contexts.

**Availability:** proposed breaking change. Keep the current public API until the compiler and package can ship together. [Run this exact example](evidence.md#the-opening-query) on stock Blood 0.0.19 with singleton reads, or use the experimental compiler to group them. In a larger experiment, grouping [cut backend calls by 81.95% on 2,048 documents](evidence.md#differential-execution). Nested lists, mutation phases and cleanup use hand-written continuations in the experiments. A library or derive alone cannot supply the [required compiler support](compiler.md#release-gate).

## Follow one request

```graphql
{ feed: posts { by: author { name } again: author { name } } }
```

For five posts with author IDs `[1, 2, 1, 7, 9]`, the viewer may read every ID except `7`. ID `9` is missing.

| At the boundary | Observed result |
| --- | --- |
| GraphQL | One root resolver and 10 `author` occurrences across two aliases. |
| Authorization | 10 checks. Neither denied occurrence sends `7` to the source. |
| Repository | One call with `[1, 2, 9]` in this window. Rows may come back in any order. |
| Response | Both aliases succeed on posts 0–2. Posts 3 and 4 are null. Four errors preserve the alias and list index, e.g. `["feed", 4, "again"]`. |
| Next request | A different viewer gets a new group. Even an identical request reads again. Omit or skip `author` and there are zero user lookups. |

This example has `posts: [Post]!` and `Post.author: User!`. Each evaluated failure gets its own path, even if another failure already nulled the same parent. Compare the [eight singleton reads](../first-query/matched.log) with [one grouped read](../first-query/one.log). Both responses are byte-identical. The [tests](../first-query/forum/query_tests.blood) also verify that skipping `author` avoids all policy and database calls.

## The application surface

Here are the relevant parts of the [complete application](../first-query/forum/main.blood). `Users` is an ordinary Blood service; changing the storage implementation leaves the resolver and schema alone.

```blood
@derive(Copy, Eq, std.Ord)
pub struct UserId { pub value: i32 }

@derive(graphql.Output)
pub struct Post { pub title: str, priv author_id: UserId }

@derive(graphql.Output)
pub struct User { pub name: str }

pub service Users {
    fn by_id(id: UserId) -> User fails { UserError }
}

@derive(graphql.Api)
pub service Blog {
    @graphql.query
    fn posts() -> Vec<Option<Post>>

    @graphql.field
    fn author(parent: Post) -> User fails { UserError }
}
```

`Blog.Live` declares `needs { Users }` and implements `author` as shown above. `graphql.Error` on the application error determines what the client may see. The public schema contains neither `author_id` nor a `parent` argument.

### The one place that opts into shared reads

```blood
pub service Database {
    fn find_users(ids: Vec<UserId>) -> Vec<(UserId, Result<User, UserError>)>
        fails { StoreError }
}

pub layer Users.Live: Users needs { Database } {
    fn by_id(id: UserId) -> User fails { UserError } {
        dataloader.load(id) { ids => try Database.find_users(ids) }
            .map_err(UserError.from_read)?
    }
}

priv fn UserError.from_read(
    move reason: dataloader.Failure<UserError, StoreError>
) -> UserError {
    match move reason {
        .Item(e) => e,
        .Malformed(_) => .BadRows,
        .Outage(_) => .Unavailable,
    }
}
```

The repository supplies an actual bulk operation. Outside a group this same method fetches one key. A fake, a preloaded in-memory implementation or a read requiring a fresh value can simply return its answer without calling `load`. The [compiled example](../owner-stop/forum/model.blood) includes an authorization decorator, two sources returning the same type, an explicit batch and a mutation.

The [opening program](../first-query/forum/main.blood) provides the database, repository, authorization layer and resolvers together. Blood sorts their dependencies:

```blood
provide { Sample, Users.Live, Users.Policy, Blog.Live } {
    let reply = feed()?
    // Inspect the response and recorded reads here.
}
```

`Sample` supplies the in-memory database and counters. `Users.Policy` checks each occurrence before calling the `Users` implementation already in scope. `Blog.Live` sees the checked service. `feed` executes the query with a limit of 11 resolver calls and three distinct keys.

If you add a second wrapper, use nested `provide` blocks to make the order explicit. [Blood 0.0.19](../tooling/docs/guide/effects.md) gives bare wrappers in one block a fixed order independent of their position in the list.

**Driver support:** the initial compiler contract requires a closed, checkable call graph for grouped work. The [native Blood SQLite example](../sqlite-stop/fixture/tenant.blood) passed. A reachable application C call anywhere in a grouped specialization is refused, even in a helper with no `load` and no callbacks. Choose a checkable Blood adapter, supply an authorized snapshot prepared before the group when the inputs are known, or keep the current release for that workload. [Driver boundary and diagnostic](compiler.md#foreign-drivers).

`Database.find_users` returns **one keyed result per distinct ID**. A normal “no such user” is `(id, .Err(.Missing))` or, for an optional service, `(id, .Ok(.None))`. Omitting a requested ID means a broken reply. Failure of the outer operation means every pending ID in that dispatch was affected. The repository translates those cases once. Each caller may still handle its own error differently.

**A group remembers its first answer, including failure.** Choose `load` only when the answer can be shared for that lifetime. Put policy checks outside the callback and all varying inputs in the key. For read → write → read, use separate groups around the write or ordinary calls outside a group.

For example, `current(42)` and `archived(42)` must be able to return different balances even through the same helper. The compiler distinguishes the read expression, its specialization, the actual fetch function and the installed provider. Forwarding the same read shares the answer. If the compiler cannot establish that identity it reports the read site and a repair. No source names or IDs appear in application code. [Sharing rules and example](contract.md#when-a-helper-accepts-a-fetch-function).

### Separate packages

For an independent [domain package](../application/domain/users.blood), keep `domain.User`, `domain.UserError`, `domain.Users` and authorization free of imports from GraphQL and DataLoader. The [data package](../application/data/users.blood) depends on the domain and DataLoader. The [web package](../application/web/blog.blood) depends on GraphQL and the application contracts. The [executable](../application/app/main.blood) installs implementations.

```blood
// domain
pub layer Authorize: Users needs { Viewer, Users } {
    fn by_id(id: UserId) -> User fails { UserError } {
        if !Viewer.allows(id) { fail .Denied }
        Users.by_id(id)?
    }
}

// web.Live: Blog needs { domain.Users }
fn author(parent: Post) -> User fails { LookupError } {
    present(move try domain.Users.by_id(parent.author_id))?
}
```

`present` maps a foreign user to a web-owned `User` and wraps the domain error in a web-owned `LookupError`. Blood requires a local type or trait for an implementation. This mapping also keeps private diagnostics and nonpublic fields out of the response.

### One post, 200 reviewers

GraphQL sees one `reviewers` invocation. Only the application knows that all 200 lookups can start independently. A `for` loop retains its sequential meaning, including early exits. In the [directory helper](../application/directory/reviewers.blood), make that independence explicit once:

```blood
pub fn reviewers(ids: Vec<domain.UserId>) -> Vec<Option<domain.User>>
    needs { domain.Users } fails { domain.UserError } {
    let replies = dataloader.map(ids) { id => try domain.Users.by_id(id) }
    let visible: Vec<Option<domain.User>> = []
    for reply in move replies {
        match move reply {
            .Ok(user) => visible.push(.Some(user.clone())),
            .Err(.Denied) => visible.push(.None),
            .Err(problem) => fail problem,
        }
    }
    visible
}
```

This helper owns a business rule: preserve positions, hide a denial as null and propagate the first other failure in input order. All independent calls may run before the caller inspects their results. The web resolver only converts types:

```blood
fn reviewers(parent: Post) -> Vec<Option<User>> fails { LookupError } {
    let people = directory.reviewers(parent.reviewer_ids) catch {
        reason => fail LookupError { reason }
    }
    [p.clone().map { move u => User { name: u.name } } for p in people]
}
```

The [CLI](../application/report/main.blood) can call the same helper on several posts. Only the outer boundary handles a stop:

```blood
pub fn reviewers(posts: Vec<Vec<domain.UserId>>, limits: dataloader.Limits)
    -> Vec<Result<Vec<Option<domain.User>>, domain.UserError>>
    needs { domain.Users } fails { dataloader.Stopped } {
    dataloader.group(limits) {
        dataloader.map(posts) { ids => try directory.reviewers(ids) }
    }?
}
```

`map` returns an ordinary, ordered vector. It joins the current group, including its cache, limits and cancellation. Outside a group it runs sequentially and each `load` fetches afresh. Neither resolver nor helper needs a second version. In the [nested scheduling experiment](evidence.md#independent-lists), 200 distinct reviewers took one fetch at the default width and seven at width 32.

### Check the reviewers, then write

A root mutation runs synchronously outside any read group. Its application command can open a group for a set of stable reads, use the same `reviewers` helper, then write. Here the command keeps only visible IDs and rejects an empty assignment.

```blood
// directory.assign, abridged
let checked = dataloader.group() { try reviewers(ids) } ?? fail .Unavailable
let visible = checked?
let accepted: Vec<domain.UserId> = []
for i in 0..visible.len() {
    if visible[i].is_some() { accepted.push(ids[i]) }
}
if accepted.is_empty() { fail .Denied }
domain.Assignments.replace(accepted)?
let saved = domain.Users.by_id(accepted[0])?
```

The group has closed by the time `replace` runs. The last read is fresh. A second explicit group would also start empty. The [web mutation](../application/web/assign.blood) only converts input IDs, calls the [application command](../application/directory/assign.blood) and maps its error. Neither `Users` nor the mutation signature gains a loader parameter.

The first line handles a **stop** and exits before the write. The second handles a **domain failure**, such as a missing user. Both matter here: the command requires a checked assignment.

### If the lookup is optional

Suppose a command also wants display labels for a receipt. It can use at most ten distinct keys for that extra work and omit the labels if its own allowance runs out. Permission to write must be established independently.

```blood
// Inside directory.hints
let limits = dataloader.Limits { max_keys: .Some(10) }
let checked = dataloader.group(limits) { try reviewers(ids) } catch {
    dataloader.Stopped.Limit(.Keys) => return [],
    _ => fail .Unavailable,
}
let people = checked?
```

The [helper](../application/directory/hints.blood) recovers **only its own key cap**. A missing user still reaches `checked?`. Cancellation and a refusal by the enclosing operation (`.OuterLimit`) fail the command. A blanket `?? return []` would also swallow cancellation and could let the current command write.

Omit a bound to inherit the caller's remaining capacity. Outside an operation, omitted bounds use the package defaults. A command can tighten any bound; it cannot raise the server's limit. When the local cap alone refuses work, the command can try another phase, save its changes and return a normal receipt. Previously admitted work still counts. If the operation would also refuse this demand, including a tie, its stop persists even if the command catches it. [Decision table and worked example](contract.md#which-limit-refused-the-work).

### If the write must be atomic

Install the transaction before constructing the services that use it. Keep the read group **inside** the command. This [native SQLite example](../transaction/demo/store.blood) reuses the assignment command above:

```blood
sql.tx_write(|mut tx: sql.Tx| -> str {
    provide { sql.InTx(tx.id()) } {
        provide { Tenant(tenant), data.Live, domain.Authorize } {
            directory.assign(keys)?
        }
    }
}) catch {
    domain.UserError.Denied => fail .Denied,
    domain.UserError.Missing => fail .Missing,
    domain.UserError.InvalidRows => fail .InvalidRows,
    _ => fail .Unavailable,
}
```

An error escaping the transaction body requests rollback. The outer `catch` preserves domain errors and maps infrastructure failures to `.Unavailable`. The final singleton read sees the command's own changes. A normal return allows a commit, even if the command deliberately caught a stop. The scheduler never rolls back a write. With a failing insert after a deletion, the [transaction tests](../transaction/demo/transaction_tests.blood) kept both the old assignment and the old name.

In a [grouped SQLite experiment](evidence.md#grouped-reads-in-a-transaction), validation saw an earlier uncommitted update. For 200 distinct users it issued one `SELECT` before the write and one fresh `SELECT` afterward. Cancellation during validation prevented replacement and rolled back the update. Cancellation during the final successful synchronous read allowed the transaction to commit. The experiment uses a hand-adapted group boundary.

### Compile once, install providers per operation

```blood
// At listener startup:
let api = web.Blog.compile(graphql.Limits { max_items: 11, max_keys: 3 })?

// Inside HttpHandler.run, after verifying the tenant:
provide { fixture.Tenant(tenant), data.Live, domain.Authorize, web.Live } {
    api.execute(operation)
}
```

`Blog.Compiled` owns only the validated schema and trusted limits. Execution still `needs { Blog }`. Use `api.serve(port)?` for fixed providers or an [application-owned handler](../http-stop/app/main.blood) that installs the viewer, repository and API in dependency order for every request. Installing a new viewer after binding the resolver cannot rewire captured services. `fixture.Tenant` is a test stand-in. Neither identity nor limits come from GraphQL arguments, variables, extensions or request JSON.

`Blog.execute(request)` and `Blog.serve(port)?` retain defaults. The first compiles per call; the second compiles at startup. The handle is reusable within one worker. On Blood 0.0.19 callable scalar codecs make the schema and handle non-`Shareable`. Construct a handle inside each worker or [batch of requests](../owner-stop/forum/random.blood) when using `par_map`.

## What disappears on migration

| Existing API | Proposed API |
| --- | --- |
| `fn author(…) -> dataloader.Load<User>` | `fn author(…) -> User` with its normal failure row |
| `.Ready(user)` or `.Key(id)` | `return user` or `Users.by_id(id)?` |
| `@dataloader.using(source: "by_email")` | `Users.by_email(address)?` |
| Hidden `authors(keys)` returning `Vec<dataloader.Row<…>>` on the GraphQL service | Move keyed reads to the repository layer, then remove the forwarding operation. |
| `provide { Blog.Resolver } { graphql.execute(schema, request) }` on root-only APIs | `let api = Blog.compile(graphql.Limits {})?` once, then `api.execute(request)` with the selected `Blog` installed. |
| An intentional bulk resolver over entire parents | Keep `@graphql.field(name: "author", batch: true)` and the existing ordered result contract. |

Migrate all exposed methods on an API together. A legacy marker or deferred return gets a compile-time diagnostic with the operation name and replacement. `Blog.schema()?` remains available for validation, inspection and SDL. Manual execution, serving and subscription entry points reject every derived schema, including root-only APIs. Manual schemas and the independent `Cache.load_many` API keep their own contracts.

Existing consumers can pin `3f7022eecf0e6ba0eb1121feed3fcdf51159b11e` until ready. Git package paths are `graphql` and `dataloader`. Preserve field names, arguments, nullability and public error mapping; no client-side loader changes are required.

## Six design checks

| Lens | Decision and test |
| --- | --- |
| Single source of truth | The installed service decides what to read. Switching live to fake changes no schema, loader registry or field declaration. |
| Functional core, imperative shell | Key admission, row reconciliation, scheduling and null propagation have explicit inputs and outcomes. Only the original application code performs authorization, effects and I/O. |
| Illegal states | Distinguish success, optional absence, per-key errors, malformed replies, source outages and group stops. Compiler-owned state prevents a second resume or an application-supplied source ID. |
| Declarative replacement | Each step consumes its previous state and yields one successor. A dispatch publishes a reconciled set of results; cancellation discards unpublished values. |
| Orthogonality | Projection, authorization, read sharing, explicit whole-parent batching and operation budgets vary independently. A change to the window never changes a method signature. |
| Encapsulation | GraphQL owns selections, parents, paths and completion. DataLoader owns grouped reads. The compiler owns safe suspension and installed-provider evidence. Database chunking stays in the data package. |

**Approval scope:** the call sites, behavior and compiler contract. The experiments establish feasibility for concrete programs. A general, checked compiler transformation and release integration are separate work.
