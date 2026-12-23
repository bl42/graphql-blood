# Evidence and limits of the experiments

[Design and examples](README.md) · [Behavior](contract.md) · [Compiler contract](compiler.md)

**23 December 2026.** The public baseline is [graphql-blood `3f7022e`](https://github.com/bl42/graphql-blood/tree/3f7022eecf0e6ba0eb1121feed3fcdf51159b11e). These experiments were isolated from that repository. Every server and CLI ran as a native executable. GraphQL.js 17.1.0 supplied an independent reference.

| Experiment | What ran | What it cannot establish |
| --- | --- | --- |
| [Opening query](../first-query/forum/main.blood) | The resolver, service, repository and document from the first chapter. Identical forum application and tests on stock Blood and in the grouped experiment. | The stock build uses a selection mask specific to this example. The experimental build swaps in the inspected package implementations. |
| [Ordinary application](../application/app/main.blood) and [transactions](../transaction/demo/store.blood) | The proposed `load`, `map` and `group` calls in nine packages on stock Blood 0.0.19. GraphQL execution, typed errors, two viewers, assignments, a CLI and reuse of the command in a separate SQLite application. | These examples fetch singletons. The web example supplies a fixture-specific selection mask and lacks general grouped accounting. |
| [Experimental frontend](../frontend.patch), [inspector](../tooling/compiler/drive/inspect_safety.blood) and [LLVM pass](../wide/lower.cpp) | Automatic grouping of ordinary resolver calls through installed layers, including HTTP, SQLite, a 130-operation schema and a migrated native test suite. | Restricted to reviewed inputs. Some historical fixtures still combine group creation and traversal in `map(items, limits) { … }?`. No safe general transformation after ownership erasure. |
| [Typed two-read emitter](../tooling/compiler/drive/inspect_frames.blood) | Generated two native programs that retain and drop heap-backed values at a suspension. | A source template with two supported layouts. It cannot transform arbitrary resolver bodies. |
| [Hand-written typed model](../phase-model/mixed/graph.blood) | Nested maps, read-free providers, failure cleanup, explicit mutation read phases, recoverable local limits, shared budgets and fresh result stores. | The compiler does not generate this code. Its extra service methods and private accounting layer exist only for the experiment. |

The [release requirements](compiler.md#release-gate) call for a single checked build of the ordinary application with all these behaviors. None of the experiments meets that requirement alone.

## Run the examples

From the bundle root, use Python 3.10+ with assertions enabled:

```sh
python3 -B evidence-tools/verify.py
python3 -B evidence-tools/replay.py first-query application transaction phase-model
```

The [offline verifier](../evidence-tools/verify.py) recomputes comparisons from retained outputs, checks the recorded verdicts, validates local links and compares every embedded file with its original bytes. The [replay](../evidence-tools/replay.py) needs stock Blood 0.0.19, Clang and access to the pinned Blood packages. It copies clean sources into temporary workspaces, runs native release and guarded tests, checks, lints, builds and compares outputs. With no fixture names it covers [19 workspaces](../evidence-tools/replay.log), including a variation of the stateless repository. It checks the individual failing tests expected without grouping. A first run may fetch dependencies.

### The opening query

```sh
cd first-query
blood run --release forum.main
```

The [forum program](../first-query/forum/main.blood) includes the resolver, service declarations, repository and query verbatim. The [policy](../first-query/forum/main.blood) denies ID `7`; the fixture database returns reversed rows and a keyed failure for `9`. The [business tests](../first-query/forum/query_tests.blood) exercise both aliases and a skipped field with zero available keys.

| Execution | Backend calls for the five posts | Policy checks | Errors |
| --- | --- | ---: | ---: |
| [Stock Blood](../first-query/run.log) | `[1] [2] [1] [9] [1] [2] [1] [9]` | 10 | 4 |
| [Matched control](../first-query/matched.log) | `[1] [2] [1] [9] [1] [2] [1] [9]` | 10 | 4 |
| [Grouped](../first-query/one.log) | `[1,2,9]` | 10 | 4 |

The stock command uses a [fixed reachability mask](../first-query/dataloader/compat.blood). The [rebuild](../evidence-tools/rebuild.py) substitutes the inspected DataLoader and GraphQL packages in a temporary copy. The [audit](../first-query/audit.log) verified 1,880 units and followed `Blog.Live → Users.Policy → Users.Live`. The [pass](../first-query/lower.log) derived mask `4` for the author operation, a 272-byte group and a 16-byte continuation. Matched and grouped binaries share that selection mask. All three executions returned identical response bytes. Both native modes passed **5/5** with [stock](../first-query/release.log) and [grouped](../first-query/grouped-release.log) execution, including three package tests.

### Application and CLI

From the bundle root, run the web and CLI examples:

```sh
cd application
blood run --release app.main
blood run --release report.main
```

The [repository](../application/data/users.blood), [domain policy](../application/domain/users.blood), [web API](../application/web/blog.blood), [directory helper](../application/directory/reviewers.blood), [assignment](../application/directory/assign.blood) and [CLI](../application/report/main.blood) use the proposed surface. The [stock implementations](../application/dataloader/direct.blood) fetch one key, traverse sequentially and check the group boundary. A [small adapter](../application/dataloader/compat.blood) selects waves for this particular API so all ten author occurrences run. It neither combines reads nor enforces nested item/key credits. Without the adapter the [immediate control](../application/immediate.out) skipped two unstarted siblings after their parents became null. One [alias test failed](../application/immediate.log) with two errors instead of four.

With the adapter, **18/18** tests passed in [release](../application/release.log) and [guarded](../application/guarded.log) modes. The [web trace](../application/web.out) shows ten checks, eight singleton reads and four alias errors; seven checks and five reads for reviewers; five checks, four reads and one write for assignment. The [CLI trace](../application/cli.out) shows six checks and five singleton fetches. The [web test](../application/app/operation_tests.blood) also checks that an unsuccessful replacement leaves the previous assignment intact. The [earlier CLI control](../ergonomic/unlowered.log) exits with code 4 because its one-fetch batching assertion is deliberately unmet.

The [optional label helper](../application/directory/hints.blood) originally used `?? return []`. This [failed the cancellation test](../application/hints-red.log). The narrower catch preserves denial filtering, input order, missing-user failures and cancellation. [These three tests](../application/app/hints_tests.blood) run on stock Blood. The local versus outer key check itself runs in the typed model below.

The experiments use two DataLoader interfaces. The compiler experiments use an older, pinned package. The application and model use [optional limits](../application/dataloader/limits.blood) and `OuterLimit`. The offline verifier checks the precise GraphQL differences: the [conversion to concrete bounds](../application/graphql/internal.blood), the [stop code mapping](../application/graphql/frontier.blood) and, only in the [model](../phase-model/graphql/frontier.blood), transfer of the remaining item count. The web, HTTP, SQLite and migration experiments share the repaired error-position logic.

## Automatic grouping

| Question | Control and observed result |
| --- | --- |
| Can ordinary calls cross packages? | The [web application](../seam/app/main.blood) ran ten authorization checks and made [one fetch](../seam/graph.log) instead of [eight](../seam/matched.log) per viewer. A [CLI without GraphQL](../cross-report/report/main.blood) reused the domain and data packages, went from [four](../cross-report/matched.log) to [one](../cross-report/grouped.log) and made a fresh singleton read afterward. |
| Are installations and keys isolated? | [Forwarding and shadowing](../providers-new/lab/bindings.blood) used [one fetch per stateful installation](../providers-new/providers.log), including equal captures, repeated activation of one lexical site and reordered dependencies. The [same-key experiment](#source-identity-with-one-key) checks stateless installations. The [composite key](../composite/cli/main.blood) case had four lookups, three distinct tenant/ID/locale tuples, one fetch and reversed rows. A two-key budget stopped before dispatch. |
| Can two read sites on one installation use the same fetch helper? | In the [directory fixture](../site-id/people/main.blood), a forwarded read joined the original using one credit. A separate `load` expression calling the identical helper [needed a second credit](../site-id/one.log). Both native modes went from [5/6 without grouping](../site-id/control-release.log) to [6/6 release](../site-id/release.log) and [6/6 guarded](../site-id/guarded.log). Passing the same named callback directly from [two methods](../site-id/variants/ref/main.blood) or [two branches of one method](../site-id/variants/branch/main.blood) produced the same result at one and eight workers and under Valgrind. |
| Does grouping preserve GraphQL behavior? | [28 fixed runs](../owner-stop/forum/contracts.blood) and [36 controls](../owner-stop/forum/control.blood) agreed byte for byte at one and eight workers and under Valgrind. They cover nested aliases, introspection, unions, private fields, explicit batches, denials, malformed rows, outages, projection, mutation order and cancellation. |
| Does policy stay server-side? | The [native HTTP harness](../http-stop/run.py) exercised default, limited and per-request listeners. Each unrestricted listener handled 60 concurrent-client GET/POST requests. The [per-request log](../http-stop/grouped.log) shows ten checks and one fetch per full operation across two fixture principals. Skips, spoofed limits and context, private fields and unauthenticated access were checked. |
| Does a database adapter work? | The [SQLite layer](../sqlite-stop/fixture/tenant.blood) used native `bsqlite`, bound tenant/ID parameters, descending results, missing users and an inaccessible database. Two tenants and an outage: [24 source dispatches](../sqlite-stop/matched.log) → [three](../sqlite-stop/one.log), same 30 checks and 18 located errors. The [comparator](../sqlite-stop/verify.py) verifies byte-identical responses and no private diagnostic leakage. |
| Can a wide API skip unused reads? | The [130-operation fixture](../final-wide/mixed/app.blood) produced [three mask words](../final-wide/handle.lower.log). Stored-only and skipped fields ran without dispatch and three active fields [shared one fetch](../final-wide/one.log). A previous all-ones mask incorrectly rejected the first two cases. |
| Can we bound work? | [11 standalone cases](../validated/single.log): 10,000 occurrences, three distinct keys, one fetch and 10,000 checks; 10,000 distinct keys at width 32, 313 fetches. A cooperative wait returned at 20 ms. A blocking control ran for its full 300 ms. |

### Source identity with one key

The earlier stateless example used different keys on its two routes and recorded only values. Equal answers could have concealed accidental sharing. The [new application](../sources/people/main.blood) always reads account `42`. It runs each scenario in both orders and compares one available key credit with two. The [stateless repository](../sources/people/repository.blood) has no counter, tenant or other captured state. Its [six results](../sources/one.log) show that forwarding costs one credit, a second installation costs two, and current and archived balances remain `52` and `252`. The [tests](../sources/people/sources_tests.blood) went from [5/7](../sources/control-release.log) to [7/7](../sources/release.log) in both modes.

In a [second version](../sources/variants/installed/repository.blood), `Balances.Read` owns the single read and `Directory.Live` forwards a named function. The [staging script](../sources/stage.py) reinstalls the layer containing `load` for the independent case. An [additional test](../sources/variants/installed/wrapper_tests.blood) reinstalls only the directory. Its two routes still cost **one** credit. Reinstalling the reader costs **two**. The [eight results](../sources/variants/installed/one.log) agree in both orders. Native tests went from [6/8](../sources/variants/installed/control-release.log) to [8/8](../sources/variants/installed/release.log) in both modes.

### Different functions through one read

The [balances example](../fetch-target/people/repository.blood) separates three questions: can one expression use two fetch functions, do separate references to the same function share, and can two different expressions receive the very same function? A first inspector [refused the parameter](../fetch-target/before.log). After recognizing named readers, using the generated adapter as identity [failed two tests](../fetch-target/adapter-release.log). Each reference to `current_rows` acquired its own adapter, so the alias spent an extra credit. Two `load` expressions receiving a single callback value incorrectly shared a credit. The total number of stores happened to be four in both versions. Counting stores alone missed both problems.

| [Test](../fetch-target/people/identity_tests.blood) | Required answer for account 42 | Minimum credits |
| --- | --- | ---: |
| Current, alias, current | `52,52,52` | 1 |
| Current, alias, archived | `52,52,252` | 2 |
| Archived, alias, current | `252,52,52` | 2 |
| Second expression, first, second | `52,52,52` | 2 |
| Current, first, alias, second, archived, current | `52,52,52,52,252,52` | 4 |

The [revised inspector](../fetch-target/audit.log) verified 578 units. It resolves two compiler-generated adapters to the same underlying `current_rows` and keeps `archived_rows` distinct. The [pass](../wide/lower.cpp) retains the original expression through inlining. Each [grouped case](../fetch-target/one.log) also ran with one fewer credit and stopped. The [matched control](../fetch-target/matched.log) had the same full-budget values and ignored the reduced key allowance. The suite went from [4/7 stock](../fetch-target/control-release.log) through 5/7 with adapter identity to **7/7** [release](../fetch-target/release.log) and [guarded](../fetch-target/guarded.log). All three same-key experiments agreed at one and eight workers and under Valgrind.

The inspector refused [a free helper without an installed binding](../sources/variants/forwarded/audit.log), [a wrapped parameter](../sources/variants/wrapped/audit.log), [a per-item capture](../fetch-target/variants/capture/audit.log), [indirect forwarding beyond this proof](../fetch-target/variants/indirect/audit.log) and [a fetch that schedules another traversal](../fetch-target/variants/schedules/audit.log). Each passed ordinary frontend checking.

An earlier pass lowered a direct read [with no report](../sources/missing-direct-before.log) and [with a valid report for a different program](../sources/unrelated-direct-before.log). The revised pass [requires a report](../sources/missing-direct.log) and [rejects the other program's report](../sources/unrelated-direct.log). For a forwarded reader, an [absent report](../fetch-target/absent.log), [wrong group](../fetch-target/unrelated.log), [lost adapter](../fetch-target/lost.log), [swapped target](../fetch-target/swapped.log) and [merged expressions](../fetch-target/merged.log) each fail before emission. The [rebuild](../evidence-tools/rebuild.py) checks all seven refusals and the absence of a grouped module. A production compiler must own the proof and verify the generated units itself.

### A stop during an explicit batch

The [mixed batch](../owner-stop/forum/batch_stop.blood) has live parents at indices 1 and 3. It cancels while returning combinations of success, nullable null, denial, missing user, wrong cardinality and whole-batch failure. Originally any new error suppressed a located stop. A denial at index 3 therefore hid cancellation at index 1. [Two of four tests failed](../owner-red/red-tests.log); four of the [14 recorded responses](../owner-red/wrong.tsv) were wrong.

The [executor](../owner-stop/graphql/typed.blood) now records whether the exact original slot and field key failed. The [four tests](../owner-stop/forum/batch_tests.blood) passed. All [14 outcomes](../owner-stop/one.tsv) agreed across stock, matched, grouped one/eight-worker and Valgrind runs. The offline verifier independently reconstructs all messages, codes, paths, locations and `extensions.stopped` values. See the [decision table](contract.md#which-batch-parent-owns-a-stop).

### Two sources waiting at once

In [this query](../dispatch-owner/forum/dispatch.blood), current and archived users are different sources. Both have pending keys. A fetch cancels the operation while returning either rows or a private backend error. There are 48 cases: three window sizes, both field orders, with and without a previously cached current user, and four source/outcome combinations.

The [original driver](../owner-stop/dataloader/direct.blood) checked for cancellation at the next unfinished resolver. That put **16 of 48 errors on the wrong alias or list index**. For example, in [case 25](../dispatch-owner/before.tsv) the archive cancelled. The reported path was `["p","list",4,"by"]`, column 42. The [corrected response](../dispatch-owner/one.tsv) names `["p","list",3,"old"]`, column 58. The denial at index 1 remains in both.

The [revised driver](../dispatch-owner/dataloader/direct.blood) retains one extra index per source and returns the first waiter of the dispatch that observed cancellation. The two-source group grew from [560 bytes](../dispatch-owner/before-lower.log) to [576](../dispatch-owner/lower.log); its continuation stayed at 112 bytes. The [independent comparison](../dispatch-owner/verify.py) checked all 48 paths and locations at one and eight workers and under Valgrind. All 96 source calls and 60 previously raised denials stayed the same. The [old inspector](../dispatch-owner/prior-refusal.log) refused the new driver. After reviewing and pinning its inventory, the [new inspector](../dispatch-owner/audit.log) verified 2,037 linked units and [refused a variant](../dispatch-owner/index-refusal.log) that always assigned index zero.

The [stock control](../dispatch-owner/stock-release.log) failed three tests because it made [168 singleton calls](../dispatch-owner/stock.tsv). The [first grouped implementation](../dispatch-owner/before-release.log) also failed three tests, with a different failure set: the calls were grouped, but the stop was misplaced. The same [test sources](../dispatch-owner/forum/cancel_tests.blood) passed with the repair, bringing this workspace to **7/7** in [release](../dispatch-owner/release.log) and [guarded](../dispatch-owner/guarded.log) modes. Substituting the revised driver into the [larger executor fixture](../dispatch-owner/corpus.screen) reproduced all 28 fixed runs, 36 controls, 14 batch stops and the [2,048-document reference comparison](../dispatch-owner/reference.log). The retained `owner-stop` traces are from the earlier driver. The rebuild compares every response, effect count and dispatch with those traces, excluding thread IDs and timestamps.

In 24 stock cases the singleton call returned a backend failure during cancellation. The running resolver mapped that failure to a public error before control returned to the executor, so the response also carried `extensions.stopped`. In the grouped run, cancellation was observed as the shared callback returned, before any waiter could see or map its reply. Those responses have a located cancellation. The [publication rule](contract.md#which-resolver-owns-a-stop) explains the difference.

## Migration and schema reuse

- The old root-only route [made two singleton calls](../reuse/red-grouped.log), and an experimental runner [accepted an unrelated schema](../typed-handle/mismatch-red.log). An external package also [created execution state and called a projection helper](../rejected-derived/external-red.log). The revised design removes the [runner](../typed-handle/handle-attempt.log) and [projection helper](../rejected-derived/external-negative.log). It rejects construction of [execution state](../rejected-derived/constructor-negative.log) or [replacement schema and policy](../public-cases/invalid.log) from importing packages. The derive [refuses both legacy bindings](../upgrade/reject.log).
- The [root-only program](../final-root/mixed/app.blood) reused a compiled handle with fake and real providers. Its [trace](../final-root/one.log) shows a rejected manual call with zero reads, preflight rejection, two aliases sharing a fetch, fresh data access on every execution and a located key limit. [HTTP and reuse tests](../http-stop/app/compiled_tests.blood) passed 5/5 in both native modes. [Compile-time probes](../public-cases/shareability.log) confirm that callable scalar codecs preclude `Shareable`, even for an empty codec list.
- Without grouping, four assertions failed in [release](../stop-stock/release.log) and [guarded](../stop-stock/guarded.log) modes: **167/171**. A [test-only link adapter](../record-stop/clang-group) applied the pass to the [seven inspected Feed roots](../native-stop/plans.log) covering two installed specializations. The native runner passed **171/171** in [release](../native-stop/release.log) and [guarded](../native-stop/guarded.log) modes with identical test sources, zero skips and zero refusals. The [release](../native-stop/release-link.log) and [guarded](../native-stop/guarded-link.log) link logs show both specializations.
- With the revised cancellation driver, the [ungrouped control](../dispatch-owner/stop-stock-release.log) reproduced the same four failures. The grouped suite again passed **171/171** in [release](../dispatch-owner/native-stop-release.log) and [guarded](../dispatch-owner/native-stop-guarded.log) modes.
- A [separate executable](../final-feed/graphql/feed_case.blood) kept the seven migrated contracts, including an `A,B` fetch and all three independently raised bubbled errors. It [also passed](../final-feed/one.log) six admission cases and two cancellations with a heap-backed argument. The [singleton control](../final-feed/matched.log) failed five cases.

## Independent lists

An [ordinary reviewer-list resolver](../nested-stock/mixed/model.blood) and [CLI](../nested-stock/mixed/calls.blood) yielded [200 singleton fetches](../nested-stock/red.tsv) and six failing CLI batching checks. The hand-written [join](../phase-model/mixed/join.blood) and [GraphQL driver](../phase-model/mixed/graph.blood) cover one installation, one source and two levels. The [comparator](../phase-model/verify.py) validated 18 GraphQL and six CLI outcomes, identical at one/eight workers and under Valgrind. Two hundred distinct reviewers used one fetch, or seven with width 32; width one made progress. Two thousand posts led to 8,000 policy checks and four keys. Aliases, an ordinary field and an explicit batch shared a cache.

The combined model passed **62/62** tests in [release](../phase-model/complete-release.log) and [guarded](../phase-model/complete-guard.log) modes:

| Tests | What was exercised |
| --- | --- |
| 3 source contracts | [Row reconciliation](../phase-model/dataloader/direct_tests.blood) and [cache isolation](../phase-model/dataloader/cache_tests.blood). |
| 14 traversal and admission | [Receipts and cleanup](../phase-model/mixed/audit_tests.blood), [read-free providers](../phase-model/mixed/limits_tests.blood), skipped maps, zero frame bytes, shared credits, prior errors, batch ownership and [cancellation in the second list while the first waits](../phase-model/mixed/step_tests.blood). |
| 12 failure cleanup | [Eight cases](../unwind-model/red-all.log) initially all failed; [three of four more](../unwind-edge/red.log) failed. [Failure-only actions](../phase-model/mixed/unwind_tests.blood) run between two unconditional actions on abandonment. Two hundred children unwind before their caller. [Failing cleanup](../phase-model/mixed/failure_exit_tests.blood) preserves a stop, and returning `.Err` as data completes successfully. Ordinary exits use Blood's `errdefer`; abandonment is spelled out by hand. |
| 30 mutation tests | [Application-visible outcomes](../phase-model/mixed/phase_tests.blood) across 42 scenarios, including 70,000 checks before a write, recovery from a private cap, inherited capacity, post-write reads, overlapping refusals, earlier errors and serial roots. |
| 3 standalone tests | [The same command](../phase-model/mixed/standalone_tests.blood) outside GraphQL: private fallback, package defaults, raised bounds and cancellation. All three [failed on the singleton control](../phase-model/standalone-red.log). |

## Writes and cancellation

The [read-stability counterexample](../stability/cli/main.blood) deliberately changes a previously read value in the same group. The [grouped run](../stability/grouped.log) read `10` twice and `20` after leaving. The [uncached run](../stability/matched.log) read `10`, then `20`. Shared reads require answers that remain valid throughout the group.

**Automatic executor.** The [mutation body](../owner-stop/forum/model.blood) reads, writes and reads again. In [controls 30–35](../owner-stop/controls-one.log), cancellation during the first successful read allowed exactly one write and a fresh read, then stopped all descendants and later roots. Other cases retained the original `FORBIDDEN` after a write or an outage before any write, with cancellation in `extensions.stopped`. Each ran with immediate and selected descendant-read plans.

**Explicit phases, hand-written model.** The [ordinary command](../application/directory/assign.blood) uses `group() { try reviewers(ids) }`. The [modeled command](../phase-model/mixed/commands.blood) has a private `ReadPhase` service to exercise the proposed compiler behavior through the actual generated `Changes.write_job` and installed guard. The [phase driver](../phase-model/mixed/phase.blood) transfers only remaining credits and the first operation stop. Initial controls passed [one of 16 tests](../phase-model/unlowered.log). A [later failure](../phase-model/simultaneous-red.log) exposed a race in precedence: observing cancellation immediately after a refused key must report cancellation. A previously recorded operation refusal still wins over a later cancellation.

The [mutation comparator](../phase-model/verify_phases.py) checked [42 modeled outcomes](../phase-model/one.tsv) at one/eight workers and under Valgrind against independently written expectations, with [42 singleton controls](../phase-model/direct.tsv). Two hundred pre-write singleton calls became one dispatch, or seven at width 32, plus a fresh read of the saved value. It checks guards, writes, child counts, errors, status, null propagation, retries and deliberately continued effects.

**Recoverable capacity.** Treating every private cap as an operation stop [failed 10 of 30 mutation tests](../phase-model/private-red.log). The old rule could discard a receipt after a successful write. With the [revised rule](contract.md#which-limit-refused-the-work):

| [Case](../phase-model/mixed/scenarios.blood) | What the comparison established |
| --- | --- |
| 8, 10, 24, 25, 30 | Local item, key, window and frame refusals allow recovery. In 30 the previous write, the current receipt, a fresh descendant and the subsequent write all survive. [Standalone output](../phase-model/standalone-one.out) shows the same optional fallback and no write on cancellation. |
| 31–36, 41 | A tie or a demand above both bounds stops the operation. Already admitted inputs and pending keys stay spent. An earlier private refusal cannot mask cancellation. |
| 37–40 | With 100,000 server credits, 70,000 distinct keys needed 35 dispatches at the inherited width of 2,048 or 137 at an explicit width of 512, plus a singleton after writing. An explicit 65,536-item cap refused locally. An omitted cap under the default server policy stopped the operation. The native program checks every key in order before emitting compact totals. |

**Database atomicity.** A separate [native SQL application](../transaction/demo/store.blood) installs `sql.InTx` around the same assignment command. Removing the transaction [failed one of four tests](../transaction/unwrapped.log): an insert violated a constraint after an earlier deletion and insertion. With the transaction, [all four](../transaction/demo/transaction_tests.blood) passed in [release](../transaction/release.log) and [guarded](../transaction/guarded.log) modes. They check assignment order, denials, missing users, a fresh read within the transaction, rollback of both tables and isolation between tenants. [Run output](../transaction/example.out). This experiment uses stock singleton reads.

### Grouped reads in a transaction

The [transaction harness](../tx-auto/demo/observe.blood) adds an earlier SQL update and records policy checks, user queries and replacement attempts outside the transaction. It uses the same [SQL layer](../tx-auto/demo/store.blood), `directory.assign`, `directory.reviewers`, authorization and repository as the stock transaction example. The [seven new tests](../tx-auto/demo/observed_tests.blood) initially [all failed](../tx-auto/ordered-red.log) on stock Blood. They require grouped reads.

| Execution of ten transactions | User SELECTs | Policy checks | Native tests, release and guarded |
| --- | ---: | ---: | --- |
| [Proposed application on stock Blood](../tx-auto/canonical.tsv) | 228 | 235 | [4/11](../tx-auto/canonical-release.log) |
| [Adapted control, singleton reads](../tx-auto/matched.tsv) | 224 | 229 | [7/14](../tx-auto/adapted-release.log), including three cache tests |
| [Adapted program, grouped reads](../tx-auto/one.tsv) | 14 | 235 | **14/14** [release](../tx-auto/release.log) and [guarded](../tx-auto/guarded.log) |

The [staging script](../tx-auto/stage.py) hand-adapts **one group containing one map** to the earlier experimental interface. In a disposable copy it moves the stop handler to the map and removes the surrounding `group` call. The compiler pass then follows `directory.reviewers → domain.Authorize → data.Live` and suspends the actual read. The [program audit](../tx-auto/audit.log) verified 7,236 linked units. Both [test specializations](../tx-auto/release-link.log), with and without the observation layer, were transformed. This proves a specific SQL call chain. Automatic transformation across arbitrary group boundaries remains open.

The [comparison](../tx-auto/verify.py) checks every ordered ID, receipt, error and committed row at one and eight workers and under Valgrind. Each recorded call to `find_users` issues one parameterized `SELECT`; setup and verification queries are excluded. The matched control checks cancellation after each singleton, so in cases 4 and 7 it stops after the first check. Stock checks only at the group boundary. Grouped execution runs four checks before its first dispatch. All three roll back the earlier update in both cases.

The successful receipt `east:2,east:2,inside -> saved:2` shows that validation saw an uncommitted name and the final read saw the later write. Case 6 preserves all 200 positions with one grouped query and one fresh read. A constraint failure and a failed final read both roll back. Case 8 cancels during the successful final singleton and **commits**. The other tenant's assignments stay unchanged.

## Differential execution

[Generator and comparator](../final-contract/random.cjs) · [Summary](../owner-stop/compared.log) · Seed `32311731` · GraphQL.js `17.1.0`

The same 2,048 distinct documents ran in a control with identical traversal and singleton reads, and in grouped native executables with one and eight workers. Each operation received a distinct heap-backed viewer. [Batches of 32 requests](../owner-stop/forum/random.blood) reused one local compiled handle per batch. The eight-worker run reached eight concurrent executions.

| Measurement | Control | Grouped, 1 worker | Grouped, 8 workers |
| --- | ---: | ---: | ---: |
| Backend calls | 20,246 | 3,655 | 3,655 |
| Resolver guard checks | 8,763 | 8,763 | 8,763 |
| Repository policy checks | 21,898 | 21,898 | 21,898 |
| GraphQL.js data matches | 2,048 | 2,048 | 2,048 |
| Exact GraphQL.js error sets | 1,594 | 1,594 | 1,594 |

Grouped executions had **zero** differences in status, response bytes, effect counts, write sequence or fetch traces across worker counts. No grouped query fetched the same source/key twice or sent a denied key. The control and grouped responses agreed. Backend calls fell by 16,591 (81.95%).

In the other 454 documents, the native response included **1,479 additional errors** from distinct evaluated siblings under an already-null ancestor. No reference error was missing. GraphQL.js suppresses some such sibling failures. An instrumented field resolver recorded what the reference application actually raised before suppression, including paths, messages, codes and locations. Every native error matched that trace; there were no duplicate error paths. The [September 2026 execution rules](https://spec.graphql.org/September2026/#sec-Handling-Execution-Errors) require reporting raised errors and permit cancelling unfinished siblings. Clients relying on the precise GraphQL.js error list will see a difference. This finite corpus cannot establish complete specification conformance.

**Scheduling tradeoff.** The original breadth-first schedule needed 3,869 calls. Completing leading ancestors eagerly reduced that to 3,545 but split related work in five documents. The chosen rule keeps interleaved ancestor producers together: 194 documents saved one call and ten saved two, with no increases on this corpus. In 51 cases the error array order changed relative to the original scheduler; the complete error records, data, status, counts and write order stayed the same. No scheduling rule promises globally minimal calls.

## Performance

[Benchmark driver](../owner-cost/bench.py) · [Revised driver](../dispatch-owner/updated.log) · [Raw samples](../dispatch-owner/updated.csv) · [Earlier matched build](../owner-cost/paired.log) · [Earlier CSV](../owner-cost/paired.csv) · [Stock baseline](../owner-cost/compared.log) · [Stock CSV](../owner-cost/compared.csv)

Three series of 17 randomized-order rounds, each with 680 measurements and 40 exact JSON checks. The workload uses one pinned CPU (13) on an AMD Ryzen AI Max+ 395, one Blood worker, native release code and prebuilt schemas. No HTTP, TLS or database. A busy-wait simulates 25 μs per source call in the last two rows. The driver checks the fetch and key counts; the [native benchmark](../owner-cost/timing/main.blood) verifies same-thread execution.

The table uses the driver with the **two-source cancellation repair**. The [deferred consumer](../public-cost/timing/app.blood) and [proposed consumer](../owner-cost/timing/app.blood) use the same experimental Blood compiler, target, flags, LLVM 21 and [module selection strategy](../evidence-tools/link-deferred.py). All 17 runtime source files and manifests of the deferred packages match the [public Git tree](../public-cost/public.tree). Direct uses a hand-written singleton provider. The CSV also includes `stock`, a control using the proposed traversal with singleton `load` calls. `legacy` denotes the public deferred API.

| Workload | Direct ops/s | Deferred ops/s | Grouped ops/s | Grouped fetches |
| --- | ---: | ---: | ---: | ---: |
| Stored fields only, 20 parents | 483,820 | 514,770 | 478,442 | 0 |
| One parent | 718,045 | 562,081 | 529,380 | 1 |
| 20 parents, 20 keys | 279,881 | 155,972 | 183,126 | 1 |
| 100 parents, 10 keys | 83,327 | 48,921 | 77,004 | 1 |
| 100 parents, 100 keys | 83,183 | 40,818 | 52,402 | 1 |
| Two aliases, 100 parents, 10 keys | 55,424 | 30,550 | 53,238 | 1 |
| Two root selections, 100 parents each, 100 keys | 45,059 | 23,679 | 34,180 | 1 |
| 1,000 parents, 1,000 keys | 9,118 | 4,267 | 4,713 | 1 |
| 100 parents, 10 keys, 25 μs per call | 397 | 22,134 | 26,365 | 1 |
| Two aliases, 100 parents, 10 keys, 25 μs per call | 198 | 17,222 | 21,420 | 1 |

Values are median operations/second. Grouped beat deferred in 132 of 136 rounds across eight multi-parent read workloads. It won only three of 17 rounds for each of the singleton (5.8% lower median) and stored-only (7.1% lower) workloads. Direct was faster on all zero-delay reads. At 100 parents / 10 keys, grouping cost 54 allocations versus 61 deferred and 21 direct. At 1,000 distinct keys that became 168 versus 113 and 24. With the simulated 25 μs cost, 100 parents / 10 keys had median round p95 latency of **39.4 μs** grouped, **46.8 μs** deferred and **2,528.6 μs** direct. Higher throughput can coexist with worse tail latency: at 20 parents / 20 keys, grouped p95 was 7.7 μs versus 7.0 μs deferred.

In the two earlier series the original driver ran against ordinary stock compilation and then a matched build of the deferred API. With 100 parents / 10 keys, stock measured **80,435** grouped versus **46,073** deferred. Matching compilation measured **80,316** versus **51,435**, narrowing the apparent advantage from 75% to 56% and reversing the singleton and stored-only comparisons. The revised run shared the machine with compiler rebuilds. Compare modes within a series; the difference between series cannot isolate the cost of the cancellation repair. Repeat these measurements on the intended production compiler and workload before making a deployment decision.

## Compiler and memory checks

- [808 compiler frontend tests](../origin/front-r4.log) passed. [Execution graph](../owner-stop/run.screen): 2,395 linked units verified and seven groups screened. [HTTP](../http-stop/sample.screen): 3,042. [SQLite](../sqlite-stop/sample.screen): 5,643 with 180 callable parameters and 184 incoming edges. The [installed chain](../owner-stop/run.lower.log) retains `Blog.Guard`, `Blog.Live`, `Users.Policy` and `Users.Live`.
- [Safety fixtures](../safe-cases/review14.screen) refused 13 of 17 groups. [Dependency cases](../admission/after14.screen) refused seven of eight. [Callback cases](../flow-probes/check14.log) refused eight of 11 while permitting concrete safe forwarding. The [installed callback](../driversafe/client/probes.blood) went from [five fetches](../driversafe/singleton.log) to [one](../driversafe/one.log). An earlier top-level source [failed raw lowering](../driversafe/layer-only-refusal.log). The inspector [refused changed key accounting](../proof-seal/rejected11.log); the compiler [refused explicit identity](../origin/rejected-forged.log).
- A [custom `std.Ord` implementation](../key-check/people/main.blood) called a list helper while the index was comparing two keys. Earlier inspection [missed the re-entry](../key-check/prior.log). Checking every possible fetch through the shared driver then [rejected even safe sites](../flow-probes/first-context.log). The revised inspector follows the specialized driver and checks the concrete fetch at its originating `load`. It [refused the re-entry](../key-check/audit.log), [accepted the scalar comparison](../key-check/pure.log) and reproduced all 36 previous safety, dependency and callback decisions. The [grouped positive control](../key-check/lower.log) reconciled five signed references with three key credits.
- [All three paths](../foreign-probe/client/abs.blood) work on stock Blood. The [inspector](../foreign-probe/inspected.log) verified 1,305 linked units, accepted the Blood implementation and refused a callback-free foreign `abs` call both inside a fetch and in a map with zero loads. Preparing a [known immutable input](../foreign-input/client/abs.blood) before the group passed [inspection](../foreign-input/snap.screen) and yielded `[20,10,20]` in [one dispatch](../foreign-input/one.log) versus [three](../foreign-input/matched.log). This is a narrow [driver boundary](compiler.md#foreign-drivers).
- Raw lowering leaked [512 bytes on cancellation](../ownership/owned-ir/cancel.mem) and [384 on key exhaustion](../ownership/owned-ir/limit.mem). The stricter audit [refuses suspended owners](../checked-facts/array/blocked14.log). Separate generated [array](../checked-facts/array/proof14.log) and [vector](../checked-facts/vector/proof14.log) proofs used 1,415 linked inputs each. Re-emission produced byte-identical source. Each passed 8/8 release and guarded tests and independent verification of 44 selected generated units. All six Valgrind runs freed every block. A [three-element array](../checked-facts/corrupt/proof14.log) and [stale input](../stale-pair/stale14.log) were refused before emission.
- The offline verifier checks **38 Valgrind reports with zero bytes at exit and zero errors**, including the [opening query](../first-query/query.mem) (43 allocations/frees), [stateless installation](../sources/sources.mem) (10), [installed helper](../sources/variants/installed/identity.mem) (10), [resolved functions](../fetch-target/identity.mem) (17), [nested execution](../phase-model/nested.mem) (248,037), [phases](../phase-model/phases.mem) (2,270,686), [standalone](../phase-model/standalone.mem) (192), [transactions](../transaction/transaction.mem) (1,538), [source identity](../site-id/identity.mem) (69), [batch stops](../owner-stop/batch.mem) (1,832), [two-source cancellation](../dispatch-owner/dispatch.mem) (8,574), SQLite (2,992 control / 724 grouped), [grouped transactions](../tx-auto/grouped.mem) (232,484), [key comparisons](../key-check/key.mem) (15), fixed cases (6,493), extended controls (4,969) and Feed (1,898). The full [grouped](../owner-stop/group-evidence.mem) and [control](../owner-stop/match-evidence.mem) runs had no definite, indirect or possible losses and zero errors; each retained **73,728 reachable bytes** at Blood worker pool initialization. The timeout fixture had **576 bytes possibly lost** in two thread-local allocations in both [grouped](../validated/grouped.mem) and [control](../validated/stock.mem) runs.
- **Scope limits:** the frontend and raw pass rely on a reviewed inventory, external plans, specific closure representations and known layouts. The prototype compares addresses of live hidden layer bindings for compatible specialized callbacks. It does not prove arbitrary source-expression identity or recheck every generated ownership edge. Compiler-owned identity, general ownership checking and protected internal APIs remain [release requirements](compiler.md#release-gate). Blood 0.0.19 also refuses an inline closure in a service operation returning bare `str`; the [scalar fixture](../scalar-str/cli/main.blood) uses `Result<str, Problem>` in that repository with an unchanged `Names.by_id(id)?` at its caller.
