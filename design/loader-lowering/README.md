# Group terminal service reads at compile time

This experiment runs on the `design/loader-lowering` branch. The
[library on main](https://github.com/bl42/graphql-blood/blob/main/docs/custom-loaders.md)
accepts explicit typed keys. Only this branch includes the extra compiler step.

```blood
priv fn reviewer(parent: Post) -> User needs { Users } fails { UserError } {
    Users.by_id(parent.author_id)?
}

priv fn author(parent: Post) -> User needs { Users, Policy } fails { UserError } {
    Users.by_id(Policy.author_id(parent)?)?
}
```

The [input](resolvers.blood) declares a `Users` service with a single operation:

```blood
fn dispatch(mut batch: dataloader.Batch<str,User,UserError,Directory>)
```

The application provides that operation in a layer. [Directory](custom.blood)
uses insertion indices into its own map, stores rows in a vector, and borrows
results from those rows. [The other implementation](builtin.blood) uses
`dataloader.Cache<User,UserError>` and deliberately returns rows in reverse
order. Switching implementations changes the service's state type and the
installed layer. The two resolver bodies stay the same.

## What the compiler step does

[lower.blood](lower.blood) uses Blood's parser in a disposable copy of the
compiler source tree. It emits ordinary Blood. The toolchain installed on
the machine stays unchanged. The output contains the original resolver
bodies, a generated `Users.by_id` that runs one key through `Users.dispatch`,
and two typed GraphQL services:

* `Direct` calls the original functions. This is the single-key reference.
* `Blog` evaluates the key expression once per selected parent and uses the
  [typed batch adapter](../../docs/custom-loaders.md). The hidden operation
  calls `Users.dispatch` through the installed provider. The executor
  completes each waiting field from its assigned slot.

Blood checks the reference and grouped versions in the same application.
The ordinary functions remain reachable through `Direct`, so a mistake
inside a function cannot disappear just because the grouped path omits it.
The compiler owns `by_id` in this experiment. It does **not** substitute a
different provider for application-defined read logic. A layer wrapping
`Users` sees the dispatch in either version.

As a negative control, the build removes `Users` from `reviewer`'s effect
list. `author` still brings `Users` into the generated layer. Blood must
reject the original `reviewer` for its missing dependency in both builds.

## Scope and review

The last read must be the whole field body, with `?` and one argument,
either `parent.field` or `Policy.method(parent)?`. There is nothing to
resume after the read. The frontend rejects statements, deferred cleanup,
nested reads, fallback and post-read work in a field. Roots take no
arguments and are forwarded unchanged. A `@graphql.mutation` marker is
transferred from the input function to the generated service declarations.
The frontend groups child reads only. It never moves a read across roots.

This is a deliberately small source language for a trusted application.
The parser checks syntax and structure; the subsequent Blood build checks
types, access and effects. It uses one namespace and reserves `Direct`,
`Blog`, `fetch_<service>` and `<service>.by_id`. It compares source spellings
for the field result and its one error type. A domain error must implement
`graphql.Error` and supply `invalid(reason: str)` for the reference reader.
The example maps malformed results to the same public messages as the
executor. The reference reader must be able to own its result and error.

The backend must permit sharing an equal key across a read phase. Policy
must run before admission and must be independent of earlier backend calls.
For example, a policy that reads a counter incremented by each dispatch
would see a different counter. Include all visibility inputs in the key.
Gathering siblings can evaluate selections before an earlier failure removes
a parent. Use this only for reads that tolerate that scheduling. Grouped
execution also enforces loader credits, which a plain direct resolver does
not consume. Arbitrary stateful policies, general suspension and equivalence
for all error and cancellation schedules remain open. See the
[earlier experiments](https://github.com/bl42/graphql-blood/blob/design/automatic-batching/design/automatic-batching/proposal/compiler.md).

## Reproduce

Use Linux, Blood 0.0.19, Clang 16+, Python 3.10+, Git and `taskset`. From
the branch root:

```sh
work=$(mktemp -d)
git clone --depth 1 --branch v0.0.19 https://github.com/anomalyco/blood.git "$work/blood"
python3 -B design/loader-lowering/run.py "$work/blood"
python3 -B design/loader-lowering/run.py "$work/blood" --cpu 28 --out "$work/28.csv"
python3 -B design/loader-lowering/run.py "$work/blood" --cpu 15 --out "$work/15.csv"
python3 -B design/loader-lowering/verify.py
```

Choose CPUs available on your machine. The first invocation builds and tests
without timing. Each run checks out `2d107f137191b2c89b36998034017627a48fbf34`
in a temporary directory, runs [parser acceptance and refusal tests](lower_tests.blood),
and builds two native applications. Private declarations share a source file
in each generated application. Python orchestrates builds and checks JSON;
the servers and timing loops run in Blood.

The [application tests](app.blood) check exact responses and event order,
including denial before dispatch, repeated key errors at separate paths,
skipped aliases, a provider that returns no result, disconnect before dispatch,
key exhaustion, fresh request state, and serial mutations. With 100 parents
they check **100 dispatches → 1** and **100 key reads → 10 or 100** for each
loader. Release and guarded builds run the same cases.

## One-parent follow-up

For one parent the executor keeps its result slot in the batch itself. It
still admits keys, charges the operation budget and gathers sibling aliases.
A selection gathered for multiple parents keeps its vector even if only
one parent survives a sibling error. The size of the original selection
determines how completion finds that parent's slot.

Two new runs ([CPU 28](singleton-28.csv), [CPU 15](singleton-15.csv))
cover 2,496,000 operations. Each cell compares the grouped median to the
direct median in the same binary. The allocation counts are per operation.

| Loader | Parents / keys | CPU 28 | CPU 15 | Direct → grouped allocations |
|---|---:|---:|---:|---:|
| Built-in | 1 / 1 | +2.27% | +2.67% | 23 → 23 |
| Custom | 1 / 1 | +2.20% | +3.06% | 20 → 20 |
| Built-in | 100 / 10 | −42.34% | −45.18% | 931 → 43 |
| Custom | 100 / 10 | −34.84% | −34.96% | 631 → 40 |
| Built-in | 100 / 100 | −21.65% | −21.14% | 931 → 61 |
| Custom | 100 / 100 | −19.35% | −20.81% | 631 → 58 |

The extra singleton allocation is gone. There is still a median cost of
29–40 ns on this host. Neither forced inlining nor a separate generated
branch for a single unobserved child closed that gap in exploratory runs.
Both were discarded. Timing differences across builds are sensitive to
machine load and code layout. Use the commands above to measure this
checkout; check out `655b4bc` to reproduce the original experiment below.

## Original measurements (`655b4bc`)

Local release builds on a Ryzen AI MAX+ 395, 2,496,000 timed operations
across [CPU 28](results-28.csv) and [CPU 15](results-15.csv). Times are
median nanoseconds per operation, single-key reference → grouped.

| Loader | Parents / keys | CPU 28 | CPU 15 | Heap allocations |
|---|---:|---:|---:|---:|
| Built-in | 1 / 1 | 1,422 → 1,471 (+3.48%) | 1,408 → 1,424 (+1.16%) | 23 → 24 |
| Built-in | 100 / 10 | 16,799 → 8,774 (−47.77%) | 17,219 → 9,031 (−47.55%) | 931 → 43 |
| Built-in | 100 / 100 | 16,756 → 12,719 (−24.09%) | 17,593 → 12,885 (−26.76%) | 931 → 61 |
| Custom | 1 / 1 | 1,313 → 1,358 (+3.44%) | 1,372 → 1,429 (+4.15%) | 20 → 21 |
| Custom | 100 / 10 | 13,841 → 8,457 (−38.90%) | 14,298 → 9,015 (−36.95%) | 631 → 40 |
| Custom | 100 / 100 | 14,178 → 10,702 (−24.52%) | 14,439 → 10,767 (−25.43%) | 631 → 58 |

The grouped path was faster in all 96 pairs with 100 parents. A singleton
added one allocation and took longer in 44 of 48 pairs. This cost applies
when opting into grouping. See [the separate comparison for existing
applications](../../benchmarks/loaders/README.md).

Each mode warms up 100 times, then checks every timed response against its
initial result. Python independently constructs the expected JSON including
field order for each sample. Each CPU run alternates the order of 12 pairs
per case and records elapsed nanoseconds and average heap allocations. The
offline verifier checks the matrix, sample ordering and allocation stability.
Timing is informational. The backend constructs short strings in memory;
these numbers exclude network latency and database work. The baseline
creates a fresh single-key loader and owns the returned row per call. This
comparison includes the savings from sharing state and borrowing results.
It does not measure the cost relative to an ordinary map lookup or SQL query.
