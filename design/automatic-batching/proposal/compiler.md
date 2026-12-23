# The compiler contract

[Design and examples](README.md) · [Behavior](contract.md) · [Evidence and open work](evidence.md)

**Decision:** use a checked, one-shot continuation for each independent occurrence. Blood's existing ownership checker must see the generated state transitions, including abandonment. The surface API never contains a suspended value. No code here authorizes shipping a post-LLVM rewrite.

## Why this belongs in Blood

In `Users.by_id(id)?`, the caller can immediately inspect the user, return, run an effect, recover, or read a second key derived from the first. A library cannot manufacture a temporary `User` that behaves correctly in every branch. The current derive sees the service signatures. The active layer bodies, wrappers and specialized callees only become known to the compiler. A type-correct transformation must also see what owns each local, including locals whose only future use is destruction.

| Alternative tried | Counterexample |
| --- | --- |
| Deferred value in a resolver | Every consumer and the GraphQL service acquire a second data-access contract. A normal dependent read cannot use a pending value as a `User`. |
| Replay until all keys are known | Repeats policy, logging and other effects. A made-up failure can invoke real recovery and fetch a key that should never be read. |
| Compile a parallel resolver service | Bypassed the installed `Blog.Guard` layer; an item-local denial became three errors in a prototype. |
| One task or worker per occurrence | Native `fiber_spawn` executed inline. Worker scheduling limited batching width; direct forks reached 100 OS threads for 100 inputs. |
| Suspend a native stack | Live arena storage was corrupted, including in guarded execution. A previous successful run with 100 jobs did not establish safety. |
| Split optimized LLVM alone | Valgrind found 512 lost bytes on cancellation and 384 on key rejection with heap-backed locals. LLVM verification alone accepted this. |

## Boundaries and ownership

| Owner | Input → decision | Information it hides |
| --- | --- | --- |
| GraphQL derive and executor | Validated selections + installed API → independent jobs, typed parents, projections, error positions, serialization | Schema, response order, nullability, mutation barriers and HTTP |
| DataLoader | Group + source + typed key → join, hit or enqueue; pending set + reply → reconciled outcomes | Index, cache lifetime, dispatch windows, row checks and key credits |
| Application | Keys + immutable provider context → keyed rows or outage; each caller maps a result to its own value or error | Authorization, database, chunking, retries, tenant, public errors and business semantics |
| Blood | Closed typed calls + ownership facts → direct or checked resumable specialization | Control flow, activation identity, lifetime, drops and certification |

The compiler needs a **group**, an **independent traversal**, a **suspending read** and **installation identity**. There is no GraphQL name, AST, request, database type or response path in the language protocol. The package supplies `group`, `map` and `load`. An internal multi-wave driver lets an executor discover more work after committing answers. Its callback representation, cache cells, credits and installation evidence remain private.

An explicit `group` and an executor's multi-wave driver open equivalent scopes. A `map` inside a scope borrows the sole scheduler, with no new cache, limit object, stop handler or nested event loop. A helper used both inside and outside a group has two checked specializations. Its public signature is identical at both call sites. The direct version runs `map` sequentially and `load` as a fresh singleton. The grouped version can return an internal pause or stop in addition to the method's normal return and failure edges. These extra edges are consumed by the driver and never become user-visible `Result` variants.

## From ordinary code to a safe suspension

1. **Resolve the whole group.** Start with the actual installed operation and its lexical evidence. Resolve concrete `needs` edges, generics, callbacks, dependency packages and transitive helpers. Solve the reachable call graph to a fixed point. Summaries distinguish ordinary calls, grouped traversals, shared reads, new groups, provider activations, unknown effects and cleanup obligations. A traversal may charge items and stop even when it cannot load. Only a proved non-suspending, traversal-free subtree may be omitted. An unknown effect cannot select the direct path.
2. **Identify sources before inlining.** Retain the original definition and expression, concrete substitution, [resolved fetch target](#resolving-the-fetch-target) and provider installations. Propagate a fresh affine, nonzero-sized installation witness on each activation of the layer that owns the read. Forward that witness along ordinary service evidence. For each provider compare its live installation identity. Capture values, operation names, layer names, function addresses, types and temporary evidence rows cannot establish equality. A witness cannot be provided, copied out, derived or forged by the application. No source installed inside an occurrence may escape into a group.
3. **Retain the typed continuation.** At each possible pause compute backward liveness and *pre-call* ownership for the caller and every intervening frame. Include initialized, drop-only owners; exclude the as-yet unwritten result. Preserve conditional drop flags or refuse the shape. Frames own movable values. A stable borrowed item, parent, prepared argument or service environment may be represented by an index into storage that outlives the group or wave. Reborrow on resume. A raw stack pointer cannot escape. Generated state is affine and each resume consumes its predecessor.
4. **Lower control flow.** Specialize a direct version for outside-group calls and a direct version with operation credits for root writes that can open a phase. In the resumable version, resolve a hit inline. On a miss or pending join, move the necessary state into a typed variant with a source slot. At an independent traversal, retain the caller, a cursor, an ordered result builder and a continuation for the join. Propagate suspension past ordinary `?` and `catch` without invoking them. Resume at the saved instruction with the actual result. Preserve the caller's `return`, error edges, effects, wrappers and cleanup ordering. A stop unwinds through generated disposal and bypasses application error handlers inside the group.
5. **Recheck before erasure.** Run the generated definitions through ordinary type, ownership, effect, and direct-unit verification. Verify every normal and exceptional exit, every suspension and every abandonment path. Check that each original effect edge belongs to the same specialized provider and each pause has one successor or a disposal path. Bind inputs, effects, target, dependency versions, compiler ABI, checked layouts and emitted units to one pinned compilation. A stale or incomplete proof invalidates the build. LLVM is downstream of this boundary.

### Two reads, one retained owner

```blood
let user = Users.by_id(id)?
let note = "account number $id has a heap backed attribute"
let receipt = [user.name.clone(), note]
let partner = Users.by_id(id + 100)?
"${receipt[0]}:${receipt[1]}:${partner.name}"
```

The following is explanatory notation for the states generated for this example:

```text
Begin(id) → AwaitUser(id, first_slot)
          → AwaitPartner(second_slot, receipt: [str;2])
          → Finished(Result<str, UserError>)

any running step → Finished(domain failure) on an unhandled real error
any unfinished state + group stop → destroy initialized owners once
```

A hit can go straight through to the next instruction. If the second key is refused, the current step drops its local receipt. If dispatch is cancelled later, the suspended state drops its receipt. These are separate exits. The same proof recovered `Vec<str>` when the actual checked local had that type. See the [source](../checked-facts/array/cli/cancel.blood), [generated typed states](../checked-facts/array-gen/cli/cancel.blood) and [proof checks](../tooling/compiler/drive/inspect_owned.blood).

### Failure exits

Include live cleanup registrations in the state at a cut, including owners referenced **only** by a cleanup action. Keep their lexical order, eligibility, captures and initialization flags. Suspension preserves them. A resume transfers them. Completion consumes them. Neither a dropped result slot nor a later stop can make a completed occurrence eligible again.

Abandonment follows the original failure-cleanup edges with a private latched reason. Dispose each active child before its caller. Within a frame, walk from the innermost scope outward and run the registered `defer` and `errdefer` actions in reverse order. A cleanup that consumes an owner clears its drop obligation. Keep the original reason through any failing `defer`; continue unwinding. An ordinary return or failure follows [Blood's existing rules](../tooling/docs/guide/effects.md). Refuse a cleanup that could start a task, re-enter the scheduler, suspend or use a loan that cannot be re-established. This includes the inline, read-free path when a traversal can stop. The surrounding application receives `Stopped` **only at `group`**, after cleanup. The [contract example](contract.md#cleanup-on-abandonment) and [failure-exit tests](../phase-model/mixed/failure_exit_tests.blood) distinguish a failed scope from a returned `.Err` value.

### Nested frame accounting

One scheduler owns the available item and key counts for the operation. GraphQL admits resolver occurrences; while those occurrences run, `map` spends from the **same** remaining count. A returned count can only decrease. A new mutation subtree clears all cache entries and preserves both remaining counts. A wait for the same pending key costs no additional key. No scope can refund a started occurrence.

The first implementation can reserve a conservative **chain per lane**:

1. From the selected specialization, compute a checked aligned bound for the deepest simultaneously live chain. Use the maximum across exclusive alternatives and add the caller's retained record to the largest child chain at a join. Include drop flags, return addresses, retained fields, cursor and result descriptors. Account for any single shared resumable outer record once before dividing the rest. Exclude the payload of heap-backed values and result vectors. Reject overflow or unbounded recursive suspension.
2. Reserve no more than `window` lanes and no more than fit. The first lane must fit before a potentially suspending path begins. A read-free traversal runs inline with admission and cancellation but no continuation storage. An operation with neither traversals nor reads can omit the scheduler entirely. For GraphQL preflight use the maximum required across selected paths and serial mutation subtrees; do not size from a skipped field.
3. A parked parent keeps its record. Its lane can now advance a child. Pool available child capacity across waiting parents at the same depth; one parent can use otherwise idle lanes. Keep each parent once, including when many of its children occupy lanes. With width `w`, at most `w` records at each depth are pending in this fixed-level implementation. Use a bound that covers the **sum of per-depth maxima** when heterogeneous paths can coexist. A per-path maximum alone needs a proof that every occupied lane fits that path.
4. If a lane is blocked on a source, advance other available lanes, then dispatch pending keys. If all lanes are waiting for children, advance those children in the lent lanes. A finite non-recursive traversal at width one therefore makes progress whenever application calls return. A finished child releases its record and writes a single indexed value. Resume the parent only when its join is complete. On stop, close children before their callers, discard partial results and dispose each registered cleanup exactly once. Shutdown cannot re-enter the scheduler.

For the [two-level proof](../phase-model/mixed/join.blood), the fixed bound is `width × (size_of<Parent>() + size_of<Child>())`. The fixture reserves each child set before running it, uses an indexed parent vector and leases child slots across the waiting parents. The [GraphQL driver](../phase-model/mixed/graph.blood) associates every stop with the original job. A [second specialization](../phase-model/mixed/immediate.blood) checks limits with an immediate provider and zero retained bytes. Both fixtures spell out the transformation by hand.

### The executor side

One group has one typed store per source. A wave prepares immutable borrowed inputs, runs bounded windows of one-shot jobs, and publishes completed answers by original index. Decode owning field arguments into stable typed `Prepared<T>` storage before the read jobs borrow them; use ordinary local decoding for direct mutations. Only between waves can a commit append GraphQL parents, replace prepared arguments or schedule child selections. An interrupted wave commits the completed slots and the index and reason of the interruption. Outstanding slots are dropped. Query completion borrows the validated schema from the compiled handle.

The derive emits named callbacks through `std.meta.emitted_def` because Blood 0.0.19 cannot emit closure literals from a derive. The compiler supplies the sets of operations that can traverse, suspend or open a read phase **per installed specialization**. GraphQL intersects them with the validated, directive-pruned operation, including fragments and reachable abstract branches. An empty intersection permits immediate execution with the same resolver admission and cancellation policy. Traverse-only execution still maintains item credits. The [multiword experiment](../wide/lower.cpp) handles indices 1, 64 and 129 in a 130-operation API. Production needs all effect categories and an accurate layout for the selected plan. The raw pass handles only its read subset and uses one layout per specialization.

At invocation, retain the job's original response position. Keep that identity through every child and resume. Record the running job before a step and retain it through the cancellation check on return. A previously parked sibling cannot take ownership of a stop observed in this step. Between steps with no current owner, use the first unfinished position in stable scheduling order.

For each source retain the first live waiter **for its current pending keys**. Track a job index, leaving response paths to the executor. Ignore cache hits, preserve the first waiter on joins and reset the index for the next dispatch. When the fetch observes cancellation, pass that index back immediately. If a driver can discard individual waiters before dispatch, advance to the first surviving waiter or suppress the empty dispatch. The [two-source driver](../dispatch-owner/dataloader/direct.blood) keeps all waiters until the pass ends. Looking for the first parked job after flushing every source can locate the error at an unrelated alias.

For an explicit batch freeze the first live parent and field key. A stop after a returned batch must complete **all** returned answers before it tests whether that exact position has an error. The [executor experiment](../owner-stop/graphql/typed.blood) compares typed slot identities before serialization. Counting all new errors loses a cancellation when only a different parent failed.

`Blog.compile` is a schema constructor, independent of provider specialization. `Blog.Compiled.execute` borrows its own private schema and policy, and resolves the installed `Blog` at the call site. `Blog.Http(api)` is the generated fixed-provider adapter. All derived schemas carry the inspection-only marker for manual entry points. There is no parallel `.Resolver` or public runner accepting an arbitrary schema. The prototype seals generated state fields against importing packages. For production the compiler must hide generated jobs, constructors, frame operations and the multi-wave protocol from ordinary application lookup. Blood's package privacy by itself is not a security boundary against code in the deriving package; such code can already invoke its own services directly.

### Mutation read phases

A write job can carry a private borrow of the operation's remaining credits and first stop while running synchronously, with **no active group**. Resolve this effect through the same specialized call graph as the read effects. Forward it through any ordinary helpers reaching `group`. The compiler must distinguish that context from both a standalone caller and an active group. No user method, layer constructor or `needs` row acquires a public scheduler parameter.

The credit borrow cannot cross a task boundary or escape. Reject calls that could start a phase on a child task or through a callback whose execution extent is unknown, including a fork that is later joined. An ordinary synchronous callback, such as the body of `sql.tx_write`, can borrow the credits when its execution and return are proved. Never reclassify an unresolved operation call as a standalone group.

Keep `dataloader.Limits` optional until the caller context is known. Outside an operation, substitute the package default for each omitted bound. Inside a root command, an omitted bound inherits all available capacity. For each dimension, keep the enclosing allowance `outer` and the effective allowance `min(outer, requested ?? outer)`. Resolve the application values once. The compiler can erase the optional representation after this step. The concrete capacity type in the fixtures is driver state.

At a phase call first return an already recorded operation stop, then check cancellation. Create one fresh store set. Transfer exclusive control of the credits to the phase for its lifetime. Only admitted items and new keys consume credits. Apply this decision at each admission, with subtraction checked before reducing an unsigned count:

```text
already stopped                 → return the original operation stop
cancelled at this check         → record and return Cancelled
demand > remaining outer        → record and return OuterLimit(dimension)
demand > remaining effective    → return Limit(dimension) to this phase's caller
otherwise                       → admit and debit both views of the same credits
```

For windows and frames, the demands are a usable lane and the minimum required layout. Spend no cumulative credit for either. Reduce width when possible. For a map test the whole input count; for a new key test one. Keeping just the smaller remaining count loses the distinction when both bounds refuse an input set. A standalone group has no outer check. The executor's own waves have no recoverable local bound.

On every exit debit the operation once by `initial effective − remaining effective` for items and keys, destroy phase state and release transient capacity. Record an operation refusal or cancellation before the command's handler runs, even if cleanup fails. A local refusal leaves the operation open. Return the normal value or typed `Stopped` synchronously. At the write barrier use the recorded operation stop before checking for fresh cancellation. If clear, complete the root's descendants in a new group with the remaining credits. See the [admission examples](contract.md#which-limit-refused-the-work).

The [typed experiment](../phase-model/mixed/phase.blood) uses a private per-command layer and a short-lived accounting cell to bridge the experimental `write_job` signature. It releases the lock before running any user code. It specializes one map, one repository and one result-field shape, so it can reconstruct the refused demand from the map length, admitted keys and fixed frame size. A general driver must retain the actual demand at each check. The [ordinary application](../application/directory/assign.blood) has no accounting layer. A production compiler must use the resolved provider graph and checked ownership throughout. It must reject a phase call reachable through a grouped query, an active phase, a result subtree or a fetch. A helper in those contexts should use `map` and leave the choice of `group` to the command or CLI.

### Callback evidence and refusal

Only verified calls may decide whether an installed operation can group. Follow code and environment through concrete function values, immutable forwarding, closure captures and indirect invocations, including calls from dependencies and standard-library helpers. A safe formatting callback can remain an ordinary call. A function passed to a bulk callback that reaches another read must be refused. If a call has several possible targets, prove every target safe or reject the unresolved edge. A read through an arbitrary iterator does not grant permission to reorder iterations. The [inspector experiment](../tooling/compiler/drive/inspect_callbacks.blood) handles a subset and conservatively refuses other cases. It is not a general callback analysis.

Inspect the specialized internals of the driver too. Even a checked generic index can invoke application code through `std.Ord.cmp`. Key comparison, cloning, destruction and row reconciliation must be terminal with respect to the scheduler. Resolve any application-defined calls they make. A [key comparison that reuses a list helper](../key-check/people/main.blood) re-entered the scheduler inside `load`. The repair is an [ordinary scalar comparison](../key-check/variants/pure/main.blood). The application is responsible for the mathematical ordering and stability of the result.

### Resolving the fetch target

Knowing that every possible callback is terminal settles control flow. Sharing also requires knowing **which function supplied this answer**. Resolve a named function to its definition and concrete substitution; a closure has its own expression identity, specialization and verified stable environment. Include the identities of the installed providers on which the read and fetch depend. Specialization here means the resolved application types and service implementations. Compiling the same read into different jobs, continuations or optimization clones preserves it. An unrelated wrapper or a fresh compiler-generated adapter must not split a source. Never merge two application functions just because they have identical bodies or a common callee.

For a fetch parameter, specialize each proved caller or preserve a closed compiler-generated choice of targets through the helper. The selected target must choose its own store before key admission. An unresolved choice, changing capture or unknown provider fails compilation. Copying a read while inlining preserves its original identity. Two independent expressions remain distinct even when a later optimization folds identical machine code. [Worked example](contract.md#when-a-helper-accepts-a-fetch-function).

The [restricted proof](../tooling/compiler/drive/inspect_callbacks.blood) recognizes an immutable direct reference to a named function at the call into the installed helper. It requires no captures, a single borrowed argument forwarded unchanged by the generated adapter, a direct return and a verified terminal callee. The [inspection report](../fetch-target/audit.log) records the specialized group, original expression, adapter and resolved function. The [experimental pass](../wide/lower.cpp) matches the unoptimized calls in checked block and instruction order, tags them before inlining and checks the linked adapter edges. This correspondence depends on the pinned emitter. Production must carry the typed identity through code generation and verify the generated units in the same compilation.

The experiment refuses a [captured selector](../fetch-target/variants/capture/repository.blood), [another level of indirect forwarding](../fetch-target/variants/indirect/repository.blood) and [a reader that schedules work](../fetch-target/variants/schedules/repository.blood). The indirect example could be accepted by a stronger analysis. The first two lines below summarize the [current diagnostic](../fetch-target/variants/indirect/audit.log); a production compiler should also show the call chain.

```text
people/repository.blood:19:9: unresolved or nonterminal fetch parameter
  Use a direct, capture-free named reader or separate installed load expressions.
  balances → Directory.archived → forward → Balances.one → load
```

### Foreign drivers

**Initial rule:** accept a driver only if the compiler can follow every reachable call in the grouped specialization to checked Blood code or a known compiler/runtime primitive with a verified effect contract. Reject application and dependency `extern service` calls, indirect C calls, foreign callbacks and opaque native leaves in that graph. This covers **any reachable application call**, even a pure-looking helper before the first read, a resolver with no `load`, a read-free traversal or the bulk callback itself. Specializations are checked at build time. A runtime skip or a particular query that needs no scheduling cannot certify an opaque path. Ordinary code outside grouped work, including a synchronous portion of a command with no route into the scheduler, keeps Blood's usual FFI rules.

A declared `ffi` permission authorizes linking; it does not prove that the foreign implementation never calls back, retains a borrow, jumps out of the scope or re-enters the scheduler. A callback-free signature, blocking behavior or a wrapper layer alone cannot establish those facts. No application-defined “trust me” attribute.

The [negative fixture](../foreign-probe/client/abs.blood) calls the same repository through two installed layers. Both return the expected values outside the experimental transformation. The inspector [accepts the checked implementation and refuses even `abs`](../foreign-probe/inspected.log). The proposed compiler diagnostic adds the source span, group chain and repair to today's shorter reason:

```text
client/abs.blood:9: grouped read reaches opaque foreign call `abs`
  safe_fetch → Names.Live.get → load callback → Tally.Foreign.rows
  Use a verified Blood provider, or prepare authorized immutable input
  before entering the group. The FFI declaration cannot prove non-reentry.
```

For known, authorized inputs the [snapshot fixture](../foreign-input/client/abs.blood) does its C work first and installs an immutable value for the operation. It preserves `[20,10,20]` with [one grouped dispatch](../foreign-input/one.log). This repair applies only when the snapshot is already appropriate for the request. For keys discovered during GraphQL execution, use a checkable adapter such as the tested [native `bsqlite` path](../sqlite-stop/fixture/tenant.blood), or keep the prior explicit API until that driver is supported. Do not prefetch an entire table, bypass authorization or silently change execution to singletons. General C-backed database drivers remain outside the initial release contract.

### Initial acceptance boundary

Allow fixed, verified concrete service graphs, branches, error recovery, independent calls and dependent reads with safe lifetime proofs. Each backward edge must have a finite frame layout; refuse a recursively suspended call chain unless the compiler proves an equivalent bounded representation. Reject these cases with the location of the read, the path from the group, the binding or owner at risk and a repair:

| Reason | Repair |
| --- | --- |
| Fetch captures a per-item locale or a dynamically installed tenant | Include the varying value in a typed key or install an immutable provider before opening the group. |
| The helper's fetch target or installation cannot be proved | Put each `load` in its installed repository operation. Share the terminal bulk function or error mapping. |
| A lock, exclusive borrow, local loan, arena, deferred cleanup, linear resource or task scope spans a pause without a safe proof | End that scope before the read, move an owned snapshot, or perform the work outside the group. A completed lock scope is fine. |
| A reachable indirect call has unknown effects | Supply a concrete Blood target or make each possible target checkable. |
| An application or dependency C call is reachable inside grouped work | Use a verified Blood driver, prepare a safe snapshot outside the group when possible, or stay on the prior API. See [foreign drivers](#foreign-drivers). |
| `group` is reached while another explicit or automatic group is active, or a derived executor is called recursively | Use `map` inside the shared helper. Open any explicit group in the outer CLI or ungrouped root command. Call application services directly inside the operation. |
| A fetch reaches another `load` or scheduled traversal, or a callback starts a nested group | Compose independent work with `map` in the occurrence and leave the bulk callback terminal. |
| A new task or re-entrant application call could escape or duplicate a suspended occurrence | Finish it outside the group or use a proved, structured traversal. |
| Compiler/package mismatch, missing proof, unknown layout or unsupported target | Refuse compilation. Pin a supported pair or keep the previous release. No fallback to an unbounded sequential execution. |

Production must recognize a compiler-owned, versioned contract by resolved identity, with private construction and sealed operations. Unsupported compilers must fail while checking the package, even for a root-only API. A verification cache must recheck the specialization, including transitive dependencies, after any relevant edit. The [inspector](../tooling/compiler/drive/inspect_cert.blood) pins two 58-definition laboratory inventories, one for the original experiments and one for the dispatch cancellation repair. The separate experimental lowering pass lacks a single trusted path from checked input to production executable.

An optional diagnostic can point out a sequential loop that repeatedly reaches `load` in grouped work. Suggest `dataloader.map` only if the application author can establish independence. Never rewrite a loop to run later iterations after a failure, change effect order or prefetch a key before its policy check.

## Release gate

The requested decision is whether these API and execution semantics are right. A release requires all of the following:

- A supported Blood compiler/package pair with no dependence on application-readable witness constructors, hand-written templates, external plans or LLVM pattern matching. Native development, release, guarded and supported test engines must agree or report unsupported compilation.
- Generated-unit and lifetime verification across real programs and dependency boundaries. Negative tests for changed dependencies, forged evidence, unsupported captures, unknown calls, activation reuse and cancellation at each reachable suspension.
- Verify source equality before and after specialization, inlining and optimization. Require same-key tests for forwarding, independent stateless installations, two targets at one expression, one target at two expressions, duplicate references to the same function and unknown or reentrant callbacks. Check both the returned values and the credits spent in both call orders.
- Keep the installed reader, key, expression and fetch definition fixed. Vary only the database provider captured by the fetch. One installation must cost one credit; two must cost two, even when their answers match. Test both orders with equal and different answers. Refuse the program at compile time if provider identity cannot be proved. This combined case remains open.
- One integrated build that passes the entire migrated suite, existing compatibility tests, differential corpus, scope-isolation, SQLite and HTTP tests. Require the ordinary source examples, including nested maps, mutation phases, `defer` and `errdefer`, to pass with no hand substitutions. Check direct reads around multiple maps, deep and heterogeneous joins, mixed load/no-load providers, mixed completed batches, mutation interruptions, phase calls escaping into tasks, private fallback, overlapping limits, raised defaults, width one and exhausted credits. Repeat memory, allocation, throughput and latency checks on that build. Record regressions, including singleton and no-I/O workloads.
- Publish a migration guide and pin both package subdirectories to a compatible revision. Keep existing consumers on an explicitly named prior revision until the release is ready.
