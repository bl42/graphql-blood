# Why no custom directives in the code-first API?

- **Keep business rules visible.** A resolver or shared service can check
  permissions right where it performs a write.
- **Make dependencies explicit.** Blood's `needs` clause shows which
  services a resolver uses. `fails` declares the errors it can return.
- **Test the real resolver.** Use `provide` to change the viewer and supply
  an in-memory store. Check both the result and what changed in the store.
- **Use directives where they help.** Standard GraphQL directives, Federation
  and custom SDL metadata remain available to clients and schema tools.

## What an authorization directive leaves out

Consider a rule: **only the author may publish a draft**. You could describe
it in a GraphQL schema like this:

```graphql
directive @ownerOnly on FIELD_DEFINITION

type Mutation {
  publish: Boolean! @ownerOnly
}
```

The schema tells a reader that `publish` has a restriction. What happens
when Lin tries to publish Ada's draft? To answer that, you need the
authenticated viewer, the owner of this draft, and the code that decides
whether to write. Declaring `@ownerOnly` in SDL enforces nothing by itself.

## Keep the decision beside the write

In a code-first API, Blood already gives the resolver a way to declare what
it needs and what can fail. Here's the implementation from the
[publishing example](../examples/greetings/publishing_tests.blood):

```blood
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

With a custom directive, the application would also need to connect the
annotation to this check and ensure it runs before the write. Here the
order is visible in the resolver. If a REST endpoint or a background job
can also publish, put the check and write together in a shared application
service so every caller uses the same rule.

This example uses a draft with a fixed owner. If ownership can change,
enforce it in the database write or protect the check and write in a
transaction.

## How Blood services change the test

A service declares operations. A layer supplies an implementation. The
`needs` clause makes `Viewer` and `Draft` explicit dependencies, and
`provide` lets each test choose their implementations. Keep the real
`Publishing.Live` resolver in both tests:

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

Each test starts with a fresh draft owned by Ada. Only the viewer changes.
The denial test catches a subtle bug: a resolver could publish the draft
and still return `FORBIDDEN`. Checking the stored state catches that
mistake even when the error looks right.

These tests call the service directly. They need no GraphQL document,
HTTP server or database. A [separate GraphQL test](../examples/greetings/publishing_tests.blood)
runs `mutation { release: publish }` and checks the public error code, the
alias in the error path, and null propagation.

```sh
blood test examples/greetings/publishing_tests.blood --engine native
```

See [services and effects](services-and-effects.md) for the service
declarations, request-scoped identity, DataLoader authorization and
response-cache precautions.

## Which directives are supported?

| Use case | Support |
| --- | --- |
| Select fields conditionally | GraphQL executes `@skip` and `@include`. |
| Tell clients a field is being retired | `@deprecated` is visible through introspection. |
| Tell a router how to identify an entity | [Federation](federation.md) supports `@key` and other subgraph directives. |
| Share application-specific metadata with schema tooling | Define custom directives in [SDL](guide.md#sdl-and-introspection). Inspect applications with `schema.annotations_at("Mutation.publish")`. |

Blood annotations such as `@graphql.mutation` tell the compiler how to
derive the API. They do not become directives in the published GraphQL
schema. A custom SDL directive such as `@ownerOnly` still needs application
code to enforce its policy.
