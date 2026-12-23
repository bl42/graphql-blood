# graphql-blood

A native [Blood](https://github.com/anomalyco/blood) GraphQL server inspired by Apollo Server. Write a schema in Blood, provide a resolver layer, and run the same operation in a test or over HTTP. No Node.js runtime.

**Experimental.** The development API below replaces the `context` fields in [0.0.1](https://github.com/bl42/graphql-blood/tree/v0.0.1) with a `Context` service. See [compatibility and testing](COMPATIBILITY.md) for the supported GraphQL subset. The example listens on loopback over plain HTTP. Keep it off the public internet. Blood is pre-alpha and its TLS and cryptography are unaudited.

## Try the example

Install [Blood 0.0.19](https://github.com/anomalyco/blood/releases/tag/v0.0.19) and Clang 16+. From this checkout:

```sh
blood pkg fetch
blood test
blood run graphql.main
```

In another terminal:

```sh
curl http://127.0.0.1:4000/graphql \
  -H 'Content-Type: application/json' \
  -d '{"query":"query Hello($who: String!) { msg: hello(name: $who) }","variables":{"who":"Blood"}}'
```

```json
{"data":{"msg":"Hello, Blood!"}}
```

GET accepts URL-encoded queries with a nonempty `Apollo-Require-Preflight` header. Send mutations by POST. See [example.blood](example.blood) for the complete app.

## Use as a package

Add these entries to `Package` in `package.blood`, merging with existing dependencies and grants. Run `blood pkg lock` and commit the lockfile. These permissions cover Blood's HTTP dependency tree, including unused client and TLS code. `execute` itself requires only `Resolver`.

```blood
deps: [
    Dep { name: "graphql", source: .Git { url: "https://github.com/bl42/graphql-blood.git", branch: "main" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
]
grants: [
    Grant { via: ["graphql", "http"], caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    Grant { via: ["graphql", "http", "schedule"], caps: [.Clock] }
    Grant { via: ["graphql", "http", "tls"], caps: [.Fs] }
    Grant { via: ["graphql", "http", "tls.io"], caps: [.Fs, .Net] }
]
```

Execute without a listener using the built-in JSON property resolver:

```blood
namespace consumer

pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let schema = graphql.Schema { fields: [graphql.Definition { name: "hello", type_name: "String!" }] }
    let ctx = std.json.object()
    ctx.push("hello", .Str("from a dependency"))
    let values = ctx.finish()
    provide { graphql.FixedContext(values), graphql.Properties } {
        let response = graphql.execute(schema, graphql.Request { query: "{hello}" })
        std.sys.Stdio.write_out(response.body)?
    }
}
```

### Choose the effects

- Implement `graphql.Resolver.resolve(call)` to access `parent` (type name), `name`, `args` and `source` (parent result). Declare database or other services on your layer with `needs`. Supply a deterministic layer in tests. [Execution tests](execute_tests.blood) show nested fields, lists, errors and variables.
- Return a JSON value or fail with `graphql.FieldError { message: "Access denied", code: "FORBIDDEN" }`. Both strings are public. Keep diagnostics and credentials out of errors.

### Request context

Resolvers opt in by declaring `needs { graphql.Context }`. `get` returns `Option<std.json.Value>`: `.None` means absent and `.Some(.Null)` means explicitly null.

```blood
pub layer Viewer: graphql.Resolver needs { graphql.Context } {
    fn resolve(call: graphql.Call) -> std.json.Value {
        graphql.Context.get("viewer") ?? .Null
    }
}
```

Use `graphql.EmptyContext` for anonymous callers or `graphql.FixedContext(values)` for a JSON object. Resolvers without this dependency need neither layer.

`graphql.serve(schema, port)` uses the resolver you provide at startup. For HTTP request-specific values, implement `graphql.HttpHandler.run(req, operation)` and provide the context and its dependent resolver together inside `run`. Blood captures dependencies when each layer is provided. Wire the handler and `graphql.GraphQLApp` into `http.serve`. The [HTTP tests](http_tests.blood) show this pattern using a header and demonstrate isolation between requests. Applications naming `http` directly should declare it as a dependency too.

MIT licensed. Independent project, unaffiliated with Apollo GraphQL.
