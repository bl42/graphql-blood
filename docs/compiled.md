# Compile a known operation

```blood
let template = graphql.Request {
    query:r#"query Read($id:String!){writer(id:$id){name}}"#,
    settings:graphql.Settings {introspection:false,validation:graphql.ValidationLimits {max_depth:5}},
}
provide { Blog.Live, Blog.Runner, graphql.Cancellation.Disabled, graphql.Compiled.Typed(template) } {
    let response = graphql.Compiled.run(variables)
}
```

Install the layer once around repeated executions. Supply the application layer for `Blog.Live`. Manual resolvers can use `graphql.Compiled.Manual(schema,template)`. Installation validates one query or mutation, rejecting subscriptions, extensions and pre-bound variables. Each layer fixes the schema, operation, read-only flag and trusted policy. Use separate layers for different policies. Authenticate and authorize callers before invoking this direct execution API; it bypasses configured handler middleware, including APQ, diagnostics and error formatting.

Static documents reuse a selection plan. For simple variable operations the compiler also records argument definitions in selection order. Each call binds defaults, checks input coercion and expansion limits, and starts fresh execution and loader state. Variable operations with spreads, directives, repeated response keys or abstract outputs retain the parsed document for runtime selection merging.

Run `python3 -B benchmarks/roadmap.py --plans local-plans.csv --cpu 14` to reproduce the [two-alias variable benchmark](../benchmarks/plans.blood). Eight alternating rounds of 20,000 requests with changing strings and checked responses took a median 32.2 ms for direct execution and 18.2 ms for compiled execution on the development host. Compilation is outside the timer. [Raw samples](../benchmarks/roadmap/plans.csv)
