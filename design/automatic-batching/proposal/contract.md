# What a caller can rely on

[Design and examples](README.md) · [Compiler contract](compiler.md) · [Measurements](evidence.md)

## Three public operations

```blood
// In an installed repository layer. The callback borrows a nonempty list.
pub fn load<K: std.Ord + std.Clone, V: std.Clone, E: std.Clone, O: std.Clone>(
    key: K, fetch: |Vec<K>| -> Result<Vec<(K, Result<V, E>)>, O>
) -> Result<V, Failure<E, O>>

// The application declares independent work and gets answers in input order.
pub fn map<A, R>(items: Vec<A>, run: |A| -> R) -> Vec<R>

// The outer caller owns the lifetime and is the only one that handles a stop.
pub fn group<R>(limits: Limits = Limits {}, run: || -> R) -> R fails { Stopped }

pub enum Failure<E, O> { Item(E), Malformed(Invalid), Outage(O) }
pub enum Invalid { Missing, Duplicate }
pub enum Stopped { Cancelled, Limit(Limit), OuterLimit(Limit) }
pub enum Limit { Items, Keys, Frames, Window }
pub struct Limits {
    pub window: Option<u64> = .None
    pub max_items: Option<u64> = .None
    pub max_keys: Option<u64> = .None
    pub frame_bytes: Option<u64> = .None
}
```

Signatures omit bodies and compiler-private information. Consider these calls:

```blood
let rows = dataloader.group(dataloader.Limits { window: .Some(32) }) {
    dataloader.map(ids) { id => try Users.by_id(id) }
}?
```

`rows` has one `Result` for every input, including duplicates. `try` turns an ordinary failure into a value. A stopped group publishes no vector. A caller that needs a single domain result can use `dataloader.group(limits) { try report() }?` and then handle the returned `Result`. An ordinary `?` in a resolver still propagates only the declared application failure.

| Inside | `load` | `map` | Who receives a stop |
| --- | --- | --- | --- |
| Direct code, including the ungrouped parts of a mutation body | Fresh synchronous singleton with the same row checks | Sequential, ordered, no new group | No injected stop |
| Explicit `group` | Share across the entire body, including direct reads before and after maps | Join the group; nested maps share its budgets | The `group` caller |
| Explicit `group` inside a root mutation | Fresh cache for this one read phase | Join the phase with operation limits | The command receives `Stopped`; only cancellation and `OuterLimit` also stop the operation |
| Derived query or mutation result subtree | Share through all its execution waves | Join the executor's group, including from an explicit batch | The executor, at the owning response position |

`map([])` invokes no child. Normal loops, `std.Vec.map` and comprehensions retain their normal sequencing. A sequential loop inside a group still benefits from cache hits and may interleave with *other* independent occurrences; it does not discover the next iteration's key before the current iteration finishes. Use a loop when order, fail-fast behavior or effects between iterations matter. Choose `dataloader.map` when running all the independent calls is valid, even if one returns a domain error.

**Key equality.** The index uses `std.BTreeMap`. `std.Ord.cmp(a, b) is Ordering.Equal` must mean that `a` and `b` can receive exactly the same answer. Use the same stable, total ordering for lookups, credits, row matching and duplicate detection, including singletons. For example, an ID comparison that ignores case is safe only if the backend and authorization rules agree. Keys need no string conversion, hash function or global registry.

**Ownership.** `K`, `V`, `E` and `O` must be safe to duplicate as values. Each waiter receives its own result. A shared mutable handle is unsuitable if cloning it would let one occurrence change another's answer. Values must remain valid after the fetch returns. Comparison and cloning must be deterministic, free of observable application effects and unable to re-enter the scheduler. This includes helpers reached from trait implementations.

**Who opts in.** Put `load` in a repository layer installed before the group and alive throughout it. A helper can implement the bulk callback. The call chain to the repository may cross packages and wrappers. The group follows the verified call chain through ordinary helpers without a global or thread-local cache. A new task cannot inherit or escape with pending work. An explicit `group` is an outer boundary: a nested group is a compile error, including one reached through a helper inside an automatic group. An ungrouped root mutation may open successive, non-overlapping groups. Reject re-entry into a derived executor from grouped work or a mutation body. A fetch must be terminal: no reachable `load`, `group` or independently scheduled `map`. The compiler refuses unproved shapes. Use `map` to compose independent work.

**Tasks.** A command's explicit read phases run synchronously in its own task. A `fork`, task pool callback or escaping closure inside the command cannot open a phase with a fresh standalone budget. Reject that call chain at compile time. Move the `group` into the command and use `map` for the independent inputs. Separate requests may run on different tasks, each with its own operation.

## Who can share one answer

The cache address is **group, source, key**:

1. A group belongs to one explicit `group`, one query, or the completion of one root mutation's result. Destroy it on every exit. No global, connection, client, thread or viewer cache. A new execution always gets a new group. A later streaming design would need its own scope per event.
2. A source is the **original `load` expression, concrete specialization, resolved fetch target and installed provider identities**. All four must match. Identify the expression before inlining. Two expressions that call the same function stay separate. Forwarding through several wrappers shares the original read. Reinstalling the layer that owns the read creates a new source, even if it has no state. Shadowing a service does not rebind an already installed layer. The compiler supplies this information; the caller passes no token or source name.
3. Keys include every input that can change an answer *within* one installation and group. For example, use `Key { tenant, id, locale }` if these vary. A tenant fixed by an immutable, authenticated installation need not be repeated. An item-dependent capture in the bulk callback is refused. If per-item authorization changes the data returned, enforce it before sharing, include the visibility partition in the key, or perform the filtering after loading a common, protected value.

**Repository law.** For a stable snapshot and a healthy source, looking up a key in any valid partition, order or window must produce its singleton answer. A `load` author promises that sharing, delaying and deduplicating the callback are valid; the compiler cannot infer this promise from a database function. Immutable identity, repeatable reads and per-key decisions work. Writes, locking reads, metered per-occurrence effects, rotating values, time-sensitive decisions and an implicit changing tenant stay outside the callback. The scheduler supplies no database transaction or consistency across distinct keys. Use an installed snapshot if the application requires one. Split a database parameter limit inside the adapter. Never send an unauthorized key to a backend that relies on caller authorization.

**Read stability applies to the whole group.** Even a write *outside* the callback cannot invalidate a shared answer. In a [deliberately invalid use](../stability/cli/main.blood), reading `10`, writing `20` and reading the same key again produced `10` inside the group and `20` afterward. A changed answer requires a new group, a genuine version in the key, or a direct uncached operation. There is no implicit invalidation or retry. The same rule applies to permission changes: keep credentials and visibility stable, or prevent sharing across that change.

### When a helper accepts a fetch function

Suppose an installed `Balances.Read` implements `one(id, fetch)` with `dataloader.load(id, fetch)`. Two callers ask for account `42`:

```blood
fn current(id: u64) -> u64 { Balances.one(id, current_rows) }
fn archived(id: u64) -> u64 { Balances.one(id, archived_rows) }
```

These calls reach one expression with the same type, key and installation. They still require **two sources**: the first function returns `52` and the second `252`. The order of the calls cannot change either answer. A second reference to `current_rows` at another caller of `one` still names the same target.

| What changed for account 42 in one group? | Distinct key credits |
| --- | ---: |
| New alias or forwarding method, same read and target | 1 |
| Reinstall only `Directory.Live`, forwarding the same capture-free fetch to the original `Balances.Read` | 1 |
| Reinstall `Balances.Read` and keep the old reader reachable | 2 |
| Same `one` expression, `current_rows` and `archived_rows` | 2 |
| Two different `load` expressions, both passed the same `current_rows` value | 2 |

Each row is a separate experiment with both routes exercised. [Installation traces](../sources/variants/installed/one.log) · [Fetch and expression traces](../fetch-target/one.log).

Every possible target must be known, terminal and distinguishable at the read. If one cannot be proved, compilation of the grouped path fails. The straightforward repair is to [put each `load` in its own installed operation](../sources/people/repository.blood) and share the ordinary bulk helper or result mapping. The [compiler experiment](compiler.md#resolving-the-fetch-target) accepts a restricted form of direct, capture-free named references. The example uses scalar balances to make accidental sharing visible; real repositories should translate failures explicitly as in [the user repository](README.md#the-one-place-that-opts-into-shared-reads).

### Reconcile a single dispatch

Pending keys appear once in first-discovery order. A callback returns any row order. Reconcile only this dispatch's pending set; then publish the results together.

| Reply for a pending key | Cached value, before application mapping |
| --- | --- |
| Exactly one `(k, .Ok(v))` | `.Ok(v)` including a deliberate optional `.None` |
| Exactly one `(k, .Err(e))` | `.Err(.Item(e))`, e.g. missing or denied |
| No row | `.Err(.Malformed(.Missing))` |
| Two or more rows | `.Err(.Malformed(.Duplicate))`, regardless of values or order |
| The callback returned `.Err(outage)` | `.Err(.Outage(outage))` for every pending key in **that dispatch** |
| A row for any unrequested or previously completed key | Ignore it. It cannot fill a future key or overwrite a completed answer. |

Cache **all** those outcomes for the life of the group. A later hit runs application code around the read again, including policy and error mapping. It does not call the fetch again. Another source, a later miss for a different key or a new group has no inherited failure. Only use an outage for a shared failure. If one chunk succeeds and another fails, encode the latter as keyed failures. Attempt any permitted bounded retries before returning from the callback. After publication use a different fallback key or source, or start a new operation. Use an explicitly typed helper such as `fn rows(ids: Vec<UserId>) -> Result<Vec<(UserId, Result<User, UserError>)>, ()>` for an infallible source when the compiler cannot infer the outage type.

## Scheduling and application effects

```text
items                      1       2        1        8 (denied)
policy                     ✓       ✓        ✓        ✓
first read                 wait 1  wait 2   wait 1   return denied
dispatch                   fetch [1,2] once
after first read           ✓       ✓        ✓
dependent read             wait 3  hit 2    wait 3
dispatch                   fetch [3] once
return in input order      user3   user2    user3    denied
```

The example assumes `1.manager_id = 3`, `2.manager_id = 2`, one source and a window of at least four. A repeated input has its own occurrence. Each step of a started occurrence runs at most once, in program order. Each normally completed occurrence executes its chosen branch exactly once. Cache hits execute the ordinary continuation. A denial or early return before the read spends no key credit. A fallback runs only after a real failure. Never replay a resolver to discover more keys. The scheduler cannot substitute another implementation for a guard, decorator, fake or repository.

**Dispatch rule.** Run a window of independent occurrences in a stable order. Each advances to completion, a miss or a stop; pending duplicates join the same slot. Once no more work in that pass can advance, send one callback per nonempty source, then run the next pass. A dependent miss can require another pass. Finish a window before starting another; preserve the cache between them. Backend order between independent sources is unspecified. Grouping does not promise parallel I/O. Thread count, timers and background load must not be necessary to batch reads. Deliberately blocking one callback can delay all other work in that group.

**Nested traversal.** Reaching a map parks its caller until all its results are available. Admit the entire input count before starting any child of that map. Children from different waiting parents can share a dispatch with each other and ordinary reads. Work starts in stable parent/index order within a traversal. Store each answer at its input index and resume the parent once with the ordered vector. An empty map returns immediately. A parked parent keeps its frame and lends its execution slot to its children. At width one, run one child to completion, dispatching a pending read when needed, before moving on. The number of ready children never multiplies the window by the number of parents. Independent effects may interleave. No item may wait on another item's application effect for progress.

**GraphQL.** Validate, coerce variables, apply directives, collect and merge fields first. A merged response name is one field per live parent; aliases are distinct. Group selected independent reads in waves as parents become available. A leading sequence of non-suspending ancestors may finish first to expose additional ready keys when only reads follow. Keep interleaved ancestor producers together. Admit a deferred suffix once. The precise partition is a scheduling choice: `{ articles { author { name } } writer(id:"A"){ name } }` fetched `A,B` once in the fixture. Moving a root read before its producers can cause two dispatches. **Each source/key is fetched at most once per group**, even across waves. There is no promise of one database query per document. The result preserves requested field order and list indices.

**Explicit batches.** `batch: true` still receives the ordered live parents of one selection with common arguments. Return one result per parent in order; a wrong length or whole-operation failure is located at the affected parent positions. A batch is one invocation. It can use a DB-specific bulk operation or `dataloader.map` over the parents. The latter spends one additional item per parent, joins the current cache and shares with ordinary resolvers. The compiler must prove that the borrowed parent collection remains valid across suspension.

### Read phases in a mutation

Run root fields serially in collected order. The root **body** starts outside a read group. A plain repository call, even through a helper, performs a fresh singleton read. An ordinary `map` is sequential here. To validate an independent list before writing, the application may use `dataloader.group() { try reviewers(ids) }`. A group is a promise that the shared answers remain stable until it closes. Put the write after it returns. Complete the root's selected **result fields** in another fresh group before the next root starts. Database consistency still determines which writes are visible.

```text
one operation         assign A                                    assign B
root body             group [1,2,1] → write → group [1]            group [1,2,1] → …
result fields                                          A.a, A.b
distinct keys spent        2                      1        1           2
view                       v0                     v1       v1          v1
```

Each group has a new cache. The operation retains the remaining items, remaining keys and first **operation** stop. The root invocation costs one item. An explicit group costs no item by itself; a `map` of three inputs costs three even when one is a duplicate. `A.a` and `A.b` are two aliases of a computed field and cost two items. A plain read between phases spends no grouped key credit. This example spends four keys before B starts, including a repeated key in each fresh group.

1. **Before invoking a root**, check cancellation and admission. Preflight the server's window and minimum frame capacity across selected possible phases and result fields, including later roots, before the first write. A root excluded by a directive contributes nothing. A selected command that might open a phase requires a nonzero server window, even if a branch ends up skipping it or its provider has no loads. Only a possible suspension requires frame bytes. Validation and preflight cannot predict the number of IDs returned by application code.
2. **At phase entry**, return an existing operation stop without invoking the closure. Otherwise check cancellation. Omitted `dataloader.Limits` fields inherit the operation's remaining items and keys and its configured window and frame capacity. Each `.Some(n)` imposes an additional local cap. Use the smaller bound to schedule work. Keep both bounds to decide which one refused it.
3. **On every phase exit**, destroy the cache, release transient frame storage and debit exactly the items and keys admitted. A rejected input set costs no items. A previously admitted set stays fully charged even when some children never start. A pending key stays charged even if cancellation or the next key prevents dispatch. Never debit unused headroom. A domain error returned as data has no effect on the operation's stop state.
4. **On root return or failure**, use the first operation stop, otherwise check cancellation again. A stopped root owns the error at its alias. If it also returned a public field error, preserve that error and put the stop code in `extensions.stopped`. Catching the operation stop or returning success cannot clear it. No result fields or later roots start. With no operation stop, normal GraphQL completion applies, including the next root after a nullable field failure.

### Which limit refused the work?

`Stopped` belongs to DataLoader. It lets the **same command** distinguish a private fallback from a refusal by the enclosing caller, without knowing whether it runs under GraphQL.

| What happened at this check | `group` returns by failure | What can run next |
| --- | --- | --- |
| Only the phase cap refuses the demand | `.Limit(dimension)` | The command may recover, open a fresh phase, write and return normally. Descendants and later roots remain eligible. |
| The enclosing operation would refuse the same demand, including a tie | `.OuterLimit(dimension)` | Record the operation stop before the command handles it. Further phase calls immediately return that same reason. |
| The task scope is cancelled | `.Cancelled` | Record cancellation for the operation. A standalone caller receives the same variant. |

Test the actual demand at the current admission point. For four items, a local allowance of two and an outer remainder of **three** give `.OuterLimit(.Items)`; an outer remainder of **four** gives `.Limit(.Items)`. A single key needs one credit only on a cache miss. A smaller positive window merely splits work. Do not predict a later key, item or frame failure to reclassify an earlier local refusal. Check for an already recorded operation stop first; otherwise cancellation at the same check beats either limit. A handled local refusal cannot hide a later cancellation.

For example, a command caps optional names at one key. With two operation credits, the first pending key spends one, the second triggers a local refusal and neither is dispatched in that pass. The command can save without names. A fresh result field still has one credit. [Scenario 30](../phase-model/mixed/phase_tests.blood) preserves a previous root's write, the command's receipt, its selected descendant and the following root. With only one shared credit, the same demand also fails the outer check; the command exits before writing.

**What is allowed to finish?** An admitted synchronous command runs to return or ordinary failure. Cancellation during a plain singleton read can be followed by a write. An explicit group gives the command an additional cooperative boundary: in the [assignment example](../application/directory/assign.blood), `?? fail .Unavailable` exits before `replace`. A command that deliberately ignores an operation stop may still execute direct effects, but cannot admit another phase. Cancellation can also arrive after a successful phase. Use a [transaction](../transaction/demo/store.blood) for atomic writes and idempotency keys or reconciliation before retrying a possibly committed write. A stop alone never rolls anything back.

## Derived entry points

`Blog.compile(limits)` validates and returns a nominal `Blog.Compiled` or fails with `graphql.SchemaError`. It captures no installed application providers, principal or request state. Its private schema and limits are inseparable at execution. `api.execute(request)` uses the current `Blog`; `api.serve(port)?` uses the `Blog` installed when the handler is wired. `Blog.execute(request)` and `Blog.serve(port)?` use the same paths with defaults. Use the compiled form to handle schema errors at startup and reuse work. Compilation failure in the convenience `execute` returns a generic 500.

`Blog.schema()` is for inspection. A derived schema, even one with only root methods, cannot be executed by the JSON resolver, served by the manual schema server or consumed by the manual subscription API. Return a generic 500 for a mismatched execution, refuse serving before binding the port and fail subscription preparation. There is no generated `.Resolver`, prevalidated operation supplied by a client, or executor taking a replacement schema. A manual schema parsed from SDL has its own resolver contract. Recreating the type system does not recover any typed method.

## Capacity, cancellation and errors

Only the trusted caller configures `graphql.Limits` or `dataloader.Limits`. GraphQL's fields are concrete `u64` values. Their provisional defaults come from DataLoader's `DEFAULT_MAX_ITEMS`, `DEFAULT_MAX_KEYS`, `DEFAULT_WINDOW` and `DEFAULT_FRAME_BYTES`. Every derived entry point enforces admission, including when the selected provider has no reachable reads.

An explicit **standalone** group fills omitted fields from those same defaults. `.Some(n)` replaces that field, including a larger value or zero. A standalone capacity failure is always `.Limit`; there is no enclosing operation. In a **mutation phase** omission inherits the operation. For example, `group()` can admit 70,000 items with 100,000 remaining. `group(dataloader.Limits { max_items: .Some(65536) })` on that same operation refuses them locally. Neither form can raise the server's limit.

| Limit | Default | What it covers |
| --- | ---: | --- |
| `max_items` | 65,536 | Each admitted root or computed resolver occurrence, one per explicit batch, plus each input to every grouped `map` at every depth. Cache hits, denials and immediate providers count. Stored fields, introspection, the `group` body and the `load` call itself cost no items. |
| `max_keys` | 65,536 | First admission of each `(group, source, key)` across the operation. Pending joins and hits are free. Mutation-body singleton reads and unrelated I/O are outside this cache budget. |
| `window` | 1,024 | Maximum active occurrences that can advance in a pass, shared by all nested maps. Zero rejects an explicit group or a selected plan requiring grouped work. |
| `frame_bytes` | 2,097,152 | Maximum concurrent storage for compiler continuation records, including waiting parents, checked for layout, alignment and overflow. Reduce width as necessary. Refuse when even one complete chain cannot fit. |

These are **work and continuation limits**. They exclude the heap behind a retained value, source payloads, index and cache storage, queued work, result lists, key sizes, parsing, response bytes, application loops, raw I/O and concurrency across requests. Enforce those limits separately. Reject arithmetic overflow before allocation.

- An explicit `group` checks cancellation and nonzero window even if its body returns immediately. A grouped map admits its input count before allocating child state. Empty maps need no child frame.
- For GraphQL, check the installed operations reachable after validation, field merging and directive pruning. A selected operation that can enter a grouped `map` needs a window, even with a provider that cannot load. In that case charge the inputs, run them inline and check cancellation; no suspension bytes are required. A skipped field cannot require a window. A plan with no selected grouped reads, grouped maps or explicit phases can use zero window and zero frame bytes. Conditions in application code may still cause conservative preflight of a *selected* path.
- At width one a chain must fit with every suspended ancestor. For fixed-stride layouts use `min(window, floor(frame_bytes / aligned_chain_bytes))` when the stride is nonzero. See [frame accounting](compiler.md#nested-frame-accounting) for heterogeneous plans. `max_keys: 0` permits ready values, denials, no-load maps and ungrouped mutation bodies.
- Example: one `posts` resolver, three `reviewers` resolvers and lists of lengths 4, 2 and 0 cost **10 items**. A denied occurrence still costs an item. If authorized keys are `1,2,1,2,3`, the source costs **three keys**. With nine items the second nonempty map cannot start its children. Its error path names the second post's `reviewers` field.

1. Validate first, then check cancellation and preflight the collected root count, including all root writes. When a selected read is possible, check group capacity before invoking application code. Validation errors take precedence over policy rejections. Preflight checks the lower bound; it cannot predict nested fan-out or reserve capacity for unknown descendants.
2. As work becomes known, charge each admitted occurrence once. For a grouped wave, admit the ready tasks before running them; for immediate execution admit the next selection across live parents. A rejected set does not start. Charge a new key before enqueueing; if that fails, do not flush that pass. A rejected key may have passed a policy check. Already performed effects stand.
3. Cancellation is cooperative. In grouped work check the inherited task scope at admission, between resumable steps, around dispatches, before and after child execution and before publishing a result. Honor cancellation before dispatching more work. At a check with simultaneous cancellation and capacity exhaustion, cancellation wins. Keep the first stop of the affected scope through cleanup. Inside a group a stop bypasses ordinary domain handlers. Only the group boundary receives it; [phase-local refusals](#which-limit-refused-the-work) end there.
4. A deadline requires a caller-provided timeout scope and cancellation-aware I/O or a driver timeout. It cannot preempt a blocking call. An ordinary backend timeout is an outage unless the surrounding scope stopped. For independent work there is no group-wide ordering of unrelated cleanup actions; a child is disposed before its waiting caller.

| When execution stops | GraphQL result on a connected HTTP client |
| --- | --- |
| Before execution | `400` with `OPERATION_LIMIT`, or `503` with `OPERATION_CANCELLED`. `errors` only, no `data` or `path`. |
| During execution, preventing a valid result | `200`, `data: null`, all errors already raised, and a located `OPERATION_LIMIT` or `OPERATION_CANCELLED` at the interrupted response position. |
| A completed error and a stop at the same position | Keep the original error. Set top-level `extensions.stopped` to `OPERATION_CANCELLED` or `OPERATION_LIMIT`, avoiding a second error at that path. |

Admission succeeds after request validation and preflight. A later **operation** stop is an execution error. A local `.Limit` alone never generates an HTTP or GraphQL stop. These HTTP statuses and codes are server policy. The [GraphQL response rules](https://spec.graphql.org/September2026/#sec-Response) govern the envelope.

### Which resolver owns a stop?

- For admission use the first occurrence over budget or the read that requested the refused key. A nested map inherits its calling resolver's position through any number of helpers. Its input index never adds a response path component.
- Cancellation observed **during a step or immediately on return** belongs to that step's resolver, including a step that just parked. An earlier suspended sibling cannot take its place. The [second reviewer list](../phase-model/mixed/step_tests.blood) reports `["p",1,"who"]` while `["p",0,"who"]` is waiting.
- During the checks immediately before and after a shared fetch, use the first live waiter **of that dispatch** in stable scheduling order. A waiter for another source, a cache hit, a denied occurrence or an absent list element cannot own that stop. A callback that returns an outage just as the scope is cancelled has published no results. Report the stop and preserve errors from previously completed work.
- At a check between steps with no active dispatch, use the first unfinished position in stable scheduling order. A completed response wins a later cancellation. Explicit batches use the rule below.

For example, `by: author` waits for current users and `old: reviewer` waits for archived users. The first uncached current user is at `["p","list",4,"by"]`; index 3 is already cached. The first archived user is at `["p","list",3,"old"]`. If the archive fetch cancels, the second path owns the error even when `by` appeared first. [Both selection orders](../dispatch-owner/forum/cancel_tests.blood) must give the same owner.

### Which batch parent owns a stop?

An explicit batch is one invocation. Freeze its owner at **the first live parent in the ordered arguments at entry**, whether interrupted inside a nested map or just after returning. For a rejected batch use the first parent that would have been passed. Skip absent list elements and keep original indices. If the batch has returned, complete its results and retain all individual errors, including wrong-length and whole-batch failures, before reporting the stop. Compare the exact field position, including the response alias and parent. Errors on other parents and deeper projections cannot consume the owner's position.

For `[null, P, null, Q]` and `{ p: page { list: picks { value: badge } } }`, the owner is `["p","list",1,"value"]` and Q's index is `3`. These are the outcomes when cancellation is observed on return:

| Returned results for P, Q | Errors at index 1 | Errors at index 3 | Top-level `extensions.stopped` |
| --- | --- | --- | --- |
| success, denied | `OPERATION_CANCELLED` | `FORBIDDEN` | absent |
| denied, success | `FORBIDDEN` | none | `OPERATION_CANCELLED` |
| successful nullable null, missing | `OPERATION_CANCELLED` | `NOT_FOUND` | absent |
| denied, missing | `FORBIDDEN` | `NOT_FOUND` | `OPERATION_CANCELLED` |

### Cleanup on abandonment

```blood
let ticket = Audit.open(id)
defer Audit.release(ticket)
errdefer Audit.abandon(ticket)
let user = Users.by_id(id)?
Audit.complete(ticket)
```

Suspending runs no cleanup. Abandoning a still-active scope for cancellation or capacity is a **failure exit** for `errdefer`. Here a stop at the read runs `abandon`, then `release`, never `complete`. On success it runs `complete`, then `release`. The same rule applies to an active caller of a read-free traversal. A completed child stays completed if its parent later stops.

Run registered `defer` and eligible `errdefer` actions in one reverse-registration order, innermost scope first, once. Close active children before waiting parents. Drop remaining initialized owners once, including unpublished results. A real failure propagated with `?` follows Blood's ordinary cleanup rules. Returning `.Err` as a value is a successful return from that scope. A failing `defer` on a successful exit changes it to a failure and activates the remaining eligible `errdefer` actions. On an already failing exit it cannot replace the original failure or latched stop; the remaining actions still run. `errdefer` itself cannot fail. Cleanup cannot suspend or schedule new work. Traps retain Blood's normal semantics; this contract covers structured exits.

**Ordinary field errors** follow normal null propagation. Return partial data where possible, with the original source location, alias and zero-based list path. Emit one error per distinct response position that actually raised one, even if a sibling nulls their ancestor. Descendants and siblings that have not started may be cancelled when no longer needed. Error array order is not a cross-version API guarantee. Never expose a backend exception or the internals of `Stopped` by default.
