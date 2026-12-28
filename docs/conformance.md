# September 2026 core verification

[Appendix A](https://spec.graphql.org/September2026/#sec-Conformance) defines conformance in terms of observable behavior. A passing corpus gives evidence for the cases exercised. It cannot establish equivalence for every input.

Run `blood test --engine native --release` and `bash scripts/validation.sh` from the repository root. The second command pins the [specification](https://github.com/graphql/graphql-spec/tree/ef3debf9f734bc3e3363877dd7c95e3d2e4340bb) and [GraphQL.js](https://github.com/graphql/graphql-js/tree/a58e1fb9c38e3483ee7ac9380e11cd1715ebe5e6) by commit. Node runs the comparison process only.

The [code-first directory fixture](../scripts/validation-driver.txt) derives `Content implements Node`. The driver compares the generated SDL and the schema reconstructed from introspection to the canonical GraphQL.js schema. It also compares a mixed `Post` and `Author` query across the derived API, manual Blood execution and GraphQL.js.

| Area | Evidence | Limits of the comparison |
| --- | --- | --- |
| §2 Language and Appendix C | [Parser tests](../graphql/document_tests.blood) exercise token boundaries, strings, escapes, numbers and selection syntax. [Coordinate tests](../graphql/coordinates_tests.blood) cover schema elements and invalid paths. | Executable and SDL parsing have separate entry points. The comparison observes acceptance and execution, without comparing parser trees. |
| §3 Type system | [Schema](../graphql/schema_tests.blood) and [SDL](../graphql/sdl_tests.blood) tests exercise roots, extensions, inheritance, finite input values, defaults and directive dependencies. The driver checks 306 distinct static `buildSchema` templates and 57 combinations of covariant wrappers, interface extensions and recursive OneOf inputs. | Dynamic schema construction in TypeScript is outside the extraction. Custom scalar semantics depend on the registered functions. |
| §4 Introspection | 174 schemas reconstructed with `buildClientSchema` and 174 native SDL printouts compared to canonical GraphQL.js schemas. | Canonical sorting ignores order. Applied custom directives need separate native tests because standard introspection omits them. |
| §5 Validation | 523 upstream documents, 120 validation examples and reachable fragment variants, 361 combinations of object and interface selections, and 75 nested cases where a concrete return type makes another branch unreachable. [Execution tests](../graphql/execute_tests.blood) cover operation choice, conflicts, skipped selections and validation before binding errors. | Tests use complete documents and a shared schema per group. Results can differ from isolated upstream rule tests. Interpolated and escaped source templates are excluded. |
| §6 Execution | 1,260 cases include 94 upstream lexer fixtures used as arguments, defaults, lists, enums, scalar results, all 105 valid combinations of abstract selections, runtime type dispatch and null propagation. The driver compares direct execution with cold and warm document cache calls and a separately compiled operation, including status and ordered JSON. 14 subscription cases compare rejection or all events. [Stream tests](../graphql/subscription_tests.blood) check resource cleanup. [Typed tests](../graphql/fields_tests.blood) cover mutation order, batches and errors. | The differential driver uses the manual resolver API. Subscription sources are finite. Hosts must cancel abandoned streams. |
| §7 Response | The driver compares ordered data and execution error paths, requires positive source locations on all rejected validation fixtures, and compares complete location sets for 15 documents. Native tests check the 100-error cap and mutation isolation. | Error wording and ordering can differ. The suite does not compare every diagnostic or extension. |
| Appendix D | All 18 definitions checked against direct native introspection, including field and argument wrappers, defaults, enum values and directive locations. | `buildClientSchema` alone would supply its own built-ins, so this check reads the response directly. |

## Reference differences

- §2 allows one or more hexadecimal digits in braced Unicode escapes, subject to the scalar range. GraphQL.js limits these escapes to eight digits. Blood accepts longer zero-padded forms and rejects surrogate values and values above U+10FFFF.
- §3.5.2 requires a request error for an input outside the finite Float range. GraphQL.js passes `-1.123e4567` to the resolver as negative infinity. Blood rejects it.

- §5.8.5 treats a OneOf field as a non-null position. GraphQL.js 17.1 accepts the `addNullableCat` counter-example when the enclosing argument has a non-null wrapper. Blood rejects it.
- The same algorithm allows a nullable variable with a non-null default. GraphQL.js rejects this case with a nullable enclosing argument. The suite checks that exact diagnostic and independently runs the reference executor to compare defaults, explicit null, valid values and invalid variables.
- GraphQL.js accepts `FRAGMENT_VARIABLE_DEFINITION`. The September 2026 `__DirectiveLocation` enum excludes it. Blood rejects the schema.

See [compatibility](../COMPATIBILITY.md) for resource limits, the HTTP suite and optional server features.
