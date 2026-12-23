# Automatic batching for Blood services

**API design and reproducible experiments · 23 December 2026**  
Open [the offline reader](index.html) or start with [the resolver and repository](proposal/README.md). The reader embeds all four chapters and the source files linked from them. It works from disk.

```blood
fn author(parent: Post) -> User fails { UserError } {
    Users.by_id(parent.author_id)?
}
```

The resolver returns an ordinary value. The repository chooses a shareable read with `dataloader.load`. GraphQL groups the selected fields for a query. A CLI can use `dataloader.group` to choose its own scope. A helper can use `dataloader.map` to declare independent list items in either context.

**Status:** design proposal. The [public revision](https://github.com/bl42/graphql-blood/tree/3f7022eecf0e6ba0eb1121feed3fcdf51159b11e) still exposes deferred values. The compiler experiments here apply to specific programs. General ownership-safe code generation, nested traversals, cleanup and mutation phases must pass in one supported build before release.

## Reading guide

| Question | Start here |
| --- | --- |
| What would I write? | [Complete first query](first-query/forum/main.blood) · [Call sites and migration](proposal/README.md) · [Domain](application/domain/users.blood) · [Data](application/data/users.blood) · [Web](application/web/blog.blood) · [CLI](application/report/main.blood) |
| Which lookups share an answer? | [Sources, keys and stable reads](proposal/contract.md#who-can-share-one-answer) · [One key, two installations](proposal/evidence.md#source-identity-with-one-key) · [One helper, two functions](proposal/evidence.md#different-functions-through-one-read) |
| Can I catch a limit and still save? | [Local and operation limits](proposal/contract.md#which-limit-refused-the-work) · [Selective recovery](application/directory/hints.blood) · [Transaction](transaction/demo/store.blood) |
| How does a stop affect a response? | [Paths and cleanup](proposal/contract.md#which-resolver-owns-a-stop) · [Batch test](owner-stop/forum/batch_tests.blood) · [Two sources waiting at once](proposal/evidence.md#two-sources-waiting-at-once) |
| What has to change in Blood? | [Compiler contract](proposal/compiler.md) · [Unsupported calls](proposal/compiler.md#initial-acceptance-boundary) · [Release requirements](proposal/compiler.md#release-gate) |
| What actually ran? | [Experiments and controls](proposal/evidence.md) · [Reference comparison](proposal/evidence.md#differential-execution) · [Performance, including regressions](proposal/evidence.md#performance) |

The [opening program](first-query/forum/main.blood) is the shortest path through the design. Compare [eight singleton calls](first-query/matched.log) and [one grouped call](first-query/one.log). Both executions check all ten requested author fields and return identical JSON, including four errors. The [test file](first-query/forum/query_tests.blood) also covers a skipped field.

The `application` and `transaction` workspaces are the ordinary call sites on stock Blood. They fetch singletons. `phase-model` is a hand-written demonstration of the proposed scheduler. `owner-stop`, `http-stop` and `sqlite-stop` use an experimental compiler pass and an earlier DataLoader interface. `tx-auto` combines that pass with a [hand-adapted group boundary inside a transaction](proposal/evidence.md#grouped-reads-in-a-transaction). The remaining workspaces isolate particular behaviors or preserve earlier controls. Their private helpers and signatures differ by experiment.

## Verification

Run commands from the bundle root unless indicated. The first two require only GNU coreutils and Python 3.10+ with assertions enabled. They read the retained evidence, including raw traces and benchmark samples. Local build and tool paths are abbreviated in diagnostic logs. The checksums cover the supplied files and detect accidental edits.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B evidence-tools/verify.py
```

### Native replay

With [Blood 0.0.19](https://github.com/anomalyco/blood/releases/tag/v0.0.19) and Clang installed, use:

```sh
python3 -B evidence-tools/replay.py first-query application transaction phase-model
python3 -B evidence-tools/replay.py --jobs 4
```

The second command includes all 19 portable workspaces. Both use temporary copies. A first run may download pinned dependencies. The [recorded run](evidence-tools/replay.log) includes deliberate negative controls. The script checks the specific failing tests, including the effects of removing the transaction, treating cancellation as an empty list and running the grouped SQLite and key-budget assertions with singleton reads.

### Experimental compiler rebuild

Use a disposable destination on x86-64 Linux with an x86-64-v3 CPU, Git, Bash, Python, stock Blood 0.0.19, Clang and LLVM 21 (including development headers, `llvm-config`, `llvm-link` and `opt`). Allow at least 12 GiB of free space. The harness clones a **local** Git checkout at `2d107f137191b2c89b36998034017627a48fbf34`, applies `frontend.patch` in the disposable copy and builds the frontend, sysroot, inspector and LLVM pass. It leaves the supplied repository untouched.

```sh
git clone --branch v0.0.19 https://github.com/anomalyco/blood.git blood-upstream
work=$(mktemp -d)
python3 -B evidence-tools/rebuild.py "$work/lab" --source blood-upstream
```

On NixOS the equivalent last command is:

```sh
nix shell nixpkgs#llvmPackages_21.clang nixpkgs#llvmPackages_21.llvm.dev nixpkgs#llvmPackages_21.llvm \
  -c python3 -B evidence-tools/rebuild.py "$work/lab" --source blood-upstream
```

[Rebuild output](evidence-tools/rebuild.log) · [Build and replay script](evidence-tools/rebuild.py). This replays the migration suite, selected typed ownership checks, 36 safety and callback decisions, key comparisons, foreign-call refusals, the differential corpus, three loopback listeners, SQLite reads and transactions, source identity, wide and root-only schemas and benchmark smoke checks. It also rebuilds both versions of the multi-source cancellation experiment. It does not repeat the historical Valgrind sessions or time the full benchmark. Use `--resume --cases owner-stop` with the same destination to repeat an individual case on an unchanged staged copy. The LLVM pass is a research instrument; limit it to these reviewed fixtures.

For a shorter rebuild, append `--cases first-query sources fetch-target` to the initial rebuild command. This covers the opening GraphQL example, alias and installation isolation, named readers, two expressions that share a function, and rejected callbacks and inspection reports. Run `"$work/lab/first-query/run-ir/grouped"` to see the grouped result. The benchmark and reference commands below require the full build.

To repeat the matched benchmark after that build, run this in `"$work/lab/dispatch-owner-cost"` for the revised driver or `"$work/lab/owner-cost"` for the original. Pick an available CPU index for `BENCH_CPU`. Results depend on hardware, load and frequency scaling.

```sh
DEFERRED_BINARY=../public-cost/deferred-ir/aligned BENCH_CPU=13 python3 -B bench.py cost 17 rerun
```

### Independent reference and reader

Node.js and pnpm are optional tooling for regenerating the GraphQL.js 17.1.0 oracle and the offline HTML. The server, tests and CLI are native Blood. Install the pinned tooling in `evidence-tools`:

```sh
pnpm install --frozen-lockfile --ignore-scripts
python3 -B reference.py
python3 -B reference.py --traces "$work/lab/owner-stop"
python3 -B reference.py --traces "$work/lab/dispatch-owner-stop"
node reader.cjs --check
```

The second and third reference commands use the two driver versions from the fresh compiler rebuild. [Reference output](evidence-tools/reference.log) includes 2,048 matching data results, 1,594 exact error sets and 1,479 additional evaluated sibling errors across 454 documents. See [the explanation](proposal/evidence.md#differential-execution). The `peak` count measures overlapping requests and varies with scheduling. On the rebuild, the two eight-worker runs reached seven and eight concurrent requests respectively. Both reproduced the recorded responses, effects and dispatches. These checks establish behavior for a finite corpus.

## Sources and licenses

Original work and the `graphql-blood` sources use the [MIT license](LICENSE). The Blood frontend patch and inspector build on [Blood](https://github.com/anomalyco/blood/tree/2d107f137191b2c89b36998034017627a48fbf34) ([MIT](tooling/LICENSE)). The included [GraphQL.js executor](references/graphql-js/Executor.ts) comes from [the reference revision](https://github.com/graphql/graphql-js/tree/a58e1fb9c38e3483ee7ac9380e11cd1715ebe5e6) ([MIT](references/graphql-js/LICENSE)). The [execution](references/spec/Section%206%20--%20Execution.md) and [response](references/spec/Section%207%20--%20Response.md) chapters come from the [September 2026 GraphQL specification](https://github.com/graphql/graphql-spec/tree/ef3debf9f734bc3e3363877dd7c95e3d2e4340bb) under its [copyright and licensing terms](references/spec/LICENSE.md).
