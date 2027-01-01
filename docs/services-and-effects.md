# Resolver policy with Blood services and effects

Suppose only the author may publish a draft. The decision depends on two
facts: who made the request and who owns this draft. A resolver can ask for
both through Blood services and check ownership before writing.

For the design decision behind this example, see
[Why no custom directives in the code-first API?](directives.md).

## Declare the dependencies

The [runnable example](../examples/greetings/publishing_tests.blood) uses
one draft with a fixed owner. The host supplies the authenticated viewer
and the draft for this operation.

```blood
priv service Viewer { fn id() -> str }
priv service Draft {
    fn owner() -> str
    fn published() -> bool
    fn publish()
}

@derive(graphql.Api)
priv service Publishing {
    @graphql.query
    fn published() -> bool
    @graphql.mutation
    fn publish() -> bool fails { graphql.FieldError }
}

priv layer Publishing.Live: Publishing needs { Viewer, Draft } {
    fn published() -> bool { Draft.published() }
    fn publish() -> bool fails { graphql.FieldError } {
        if Viewer.id() != Draft.owner() {
            fail graphql.FieldError {message:"Only the author can publish",code:"FORBIDDEN"}
        }
        Draft.publish()
        Draft.published()
    }
}
```

- A **service** declares operations. A **layer** implements them.
- `needs { Viewer, Draft }` declares the services this layer can use.
  Blood checks that the required services are available when you provide it.
- `fails { graphql.FieldError }` declares a failure the caller must handle
  or propagate. GraphQL exposes the message and code to the client.
- `provide` chooses the implementations for a scope. Bind the viewer and
  draft before `Publishing.Live` so it receives those dependencies.

## Test the rule and the GraphQL response separately

Keep `Publishing.Live` in the test. Supply a known viewer and a fresh
in-memory draft using these two layers:

```blood
priv layer Viewer.Fixed(user: str): Viewer {
    fn id() -> str { user.clone() }
}

priv layer Draft.Memory(author: str): Draft {
    let live: Atomic<bool> = Atomic.new(false)
    fn owner() -> str { author.clone() }
    fn published() -> bool { live.load(.Acquire) }
    fn publish() { live.store(true, .Release) }
}
```

The [two service tests](directives.md#how-blood-services-change-the-test)
call `Publishing.publish()` directly. Each `provide` scope creates its own
`Draft.Memory` layer, so a successful publication cannot affect another test.

The [third test](../examples/greetings/publishing_tests.blood) sends
`mutation { release: publish }` through `Publishing.execute`. It verifies
`FORBIDDEN`, the error path `["release"]`, and `data: null` because the
mutation returns a non-null Boolean.

```sh
blood test examples/greetings/publishing_tests.blood --engine native
```

## Check the whole mutation before writing

Suppose one operation may publish at most once. The resolver sees only
its own call. An [operation layer](plugins.md#operation-middleware) can
check the complete list of writes before the first resolver runs:

```blood
priv layer SinglePublication(limit: u64): graphql.ExecutionScope needs { graphql.ExecutionScope } {
    fn run(move call: graphql.Invocation) -> graphql.Completion {
        if call.kind() == .Mutation {
            let writes = call.included_roots() catch { e => return call.reject(move e) }
            if writes.len() > limit {
                return call.reject(graphql.OperationError {message:"Too many writes",code:"WRITE_LIMIT"})
            }
        }
        call.next()
    }
}
```

The [publication test](../examples/greetings/publishing_tests.blood)
installs `Publishing.Runner`, `graphql.Production.WithMiddleware`,
`graphql.ExecutionScope.Typed` and `SinglePublication(1)` with the
viewer and draft. `first:publish second:publish` fails before either write.
Adding `@include(if:false)` to the second alias leaves one write. The
resolver still checks ownership. For a permission rule that applies even
to skipped fields use `call.declared_roots()`.

## Where the check belongs in a running application

- **Identity:** authenticate at the request boundary. Bind `Viewer` from
  trusted credentials. A caller-supplied GraphQL argument cannot establish
  who the caller is. See [request-scoped HTTP](guide.md#request-scoped-http).
- **Writes:** if ownership can change, enforce the owner condition in the
  write itself or protect the check and write in one transaction. A separate
  read can go stale between `owner()` and `publish()`.
- **DataLoader:** authorize before returning a key for a protected read.
  The [custom loader tests](../graphql/custom_loader_tests.blood) show a
  denied field alongside successful fields in the same request.
- **Response caching:** a hit skips resolver code. Authorize before cache
  lookup and scope entries to the viewer and permission version, or leave
  the response uncached. See [response cache](plugins.md#response-cache).
