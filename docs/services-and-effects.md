# Resolver policy with Blood services and effects

Suppose only the author may publish a draft. The decision depends on two
facts: who made the request and who owns this draft. A resolver can ask for
both through Blood services and check ownership before writing.

## Why we keep this rule in Blood

An SDL annotation such as `@auth(role: EDITOR)` can tell a schema tool that
a field has a policy. It cannot tell whether the current editor owns a
particular draft. Someone still has to load the draft, check the viewer and
decide what to do on failure.

For code-first APIs, put that check beside the operation it protects. If
GraphQL, REST and a background job all publish drafts, move the rule and
write into one application service and call it from each entry point. This
keeps the rule testable without running a server or interpreting annotations.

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
in-memory draft. Calling the service directly exercises the same resolver
body that handles the mutation.

```blood
test "another user cannot publish the author's draft" {
    provide { Viewer.Fixed("lin"), Draft.Memory("ada"), Publishing.Live } {
        assert (try Publishing.publish()) is .Err(graphql.FieldError {code:"FORBIDDEN",..})
        assert !Draft.published()
    }
}

test "the author can publish a draft" {
    provide { Viewer.Fixed("ada"), Draft.Memory("ada"), Publishing.Live } {
        assert Publishing.publish()?
        assert Draft.published()
    }
}
```

The first test checks the error **and** the resulting state. It catches a
resolver that writes before denying access. The second changes only the
viewer. Both tests run without a database, HTTP listener or GraphQL document.

The [third test](../examples/greetings/publishing_tests.blood) sends
`mutation { release: publish }` through `Publishing.execute`. It verifies
`FORBIDDEN`, the error path `["release"]`, and `data: null` because the
mutation returns a non-null Boolean.

```sh
blood test examples/greetings/publishing_tests.blood --engine native
```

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

## When directives help

Use directives when another consumer needs to read a fact from the schema.
For example, `@deprecated` tells client tooling that a field is being retired,
and Federation's `@key` tells a router how to identify an entity.

Custom directives remain available through [SDL](guide.md#sdl-and-introspection).
For example, `schema.annotations_at("Mutation.publish")` returns the applied
schema metadata. The application supplies any behavior. The code-first API
leaves custom policy enforcement to Blood services.
