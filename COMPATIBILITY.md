# Compatibility and verification

Baseline: [Apollo Server 6](https://www.apollographql.com/docs/apollo-server/api/apollo-server) and [Blood v0.0.19](https://github.com/anomalyco/blood/tree/2d107f137191b2c89b36998034017627a48fbf34). This is a clean native implementation. The table describes tested behaviors and known gaps; it is not a conformance certification.

| Area | 0.0.1 | Gaps |
| --- | --- | --- |
| Schema | Code-first fields, named objects, Query and Mutation, five built-in scalars, lists, non-null wrappers | SDL, enums, input objects, custom scalars, interfaces, unions, schema directives, federation |
| Documents | Named or anonymous operations, aliases, comments, variables, defaults, literal lists, `@skip`, `@include`, `__typename` | Fragments, block strings, variables inside list literals, full introspection and subscriptions |
| Validation | Schema references and duplicates, field/argument checks, selected operation, variable types and coercion | Whole-document validation, unused variables, complete variable subtyping, field merging (duplicate keys rejected), precise source locations |
| Execution | Synchronous, ordered field resolution, partial data, error paths, non-null propagation, request context | Parallel query execution, cancellation, incremental delivery, full GraphQL result coercion, plugin lifecycle and error formatting hooks |
| Transport | JSON POST, preflight-protected GET, operationName and variables, method restrictions, loopback HTTP | Full content negotiation, CORS, alternate preflight headers, batch mode, persisted queries, streaming, landing page and server lifecycle hooks |
| Operations | In-process execution and injectable Blood services | Cache control, response/document caches, GraphOS reporting, usage metrics, JS plugin compatibility |

`extensions` is checked for object shape and ignored. Inputs larger than 64 KiB of query text or 1 MiB of expanded argument values are refused. Documents allow 512 field selections, 64 selection levels and 16 nested list wrappers in input syntax. These bounds do not account for resolver work, list fan-out, response size or wall time. A resolver can still exhaust resources. Authentication, authorization and request throttling belong to the host application.

## Design notes

The [Apollo integration testing guide](https://www.apollographql.com/docs/apollo-server/testing/testing) exercises operations through the request pipeline. Here `execute` returns the wire status and JSON body, so assertions can cover the public result without a socket. HTTP tests additionally use Blood's `http.call_req` to exercise routing and content types. See [Apollo error handling](https://www.apollographql.com/docs/apollo-server/data/errors) for the reference error categories. Error wording, status choices and validation order may differ.

The parser and schema routines have no host effects. `prepare` checks the selected operation before any mutation resolver runs. `Resolver` is a Blood service, and `Properties` is one possible implementation. On the development branch, resolvers can depend on `Context` directly. The HTTP handler binds request-specific providers before execution. The effect boundary allows test layers and production layers to share the same execution path. See Blood's [style guide](https://github.com/anomalyco/blood/blob/v0.0.19/docs/blood-style.md), [HTTP package](https://github.com/anomalyco/blood/tree/v0.0.19/pkg/http), `blood guide effects`, `blood guide packages`, and `blood guide testing`.

## Reproduce the checks

```sh
blood pkg fetch
blood test --engine native --release
blood test --engine native --guard
blood test --seeds 64
blood check
blood lint api.blood output.blood internal.blood document.blood execute.blood schema.blood http.blood examples/greetings/main.blood
blood build greetings.main -o .blood/greetings
bash scripts/consumer.sh
```

The seed sweep runs just the variable round-trip property. Native execution covers HTTP host effects that the VM refuses. `blood lint` without targets also reports advice in upstream HTTP and TLS dependencies. For an end-to-end check, run the [README request](README.md#try-the-example) against the binary. No Apollo differential or GraphQL specification suite has been run.
