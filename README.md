# graphql-blood

Native GraphQL for [Blood](https://github.com/anomalyco/blood). Define typed resolvers, batch reads with the standalone [DataLoader](dataloader/README.md), and mount GraphQL alongside your existing HTTP routes.

**Experimental.** Keep the example on loopback. Blood's TLS and cryptography are unaudited.

## One HTTP server

Your app owns `http.BoundServer`. The [greetings example](examples/greetings/main.blood) serves a health check and GraphQL on port 4000:

```blood
@derive(http.Api)
priv service Site {
    @http.get(path:"/health")
    fn health() -> str

    @http.mount(path:"/api/graphql")
    fn graph(mut r: http.At<graphql.Routes>) -> http.Response
}

priv layer Site.Live: Site needs { graphql.HttpHandler, graphql.ResponsePolicy } {
    fn health() -> str { "ok" }
    fn graph(mut r: http.At<graphql.Routes>) -> http.Response { graphql.handle(mut r) }
}
```

## Try the example

With [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23) and Clang 16+ installed, run from the repository root:

```sh
blood pkg fetch
blood run greetings.main
```

In another terminal:

```sh
curl http://127.0.0.1:4000/health
# ok

curl http://127.0.0.1:4000/api/graphql --json '{"query":"{hello}"}'
# {"data":{"hello":"Hello, world!"}}
```

## Performance

Median requests per second on one application CPU over loopback HTTP:

| Workload | Clients | Requests/s |
|---|---:|---:|
| `{hello}` | 16 | 97,916–128,313 |
| DataLoader · 100 posts, 10 authors in memory | 16 | 24,586–52,928 |
| Paginated PostgreSQL feed | 64 | 15,543 |

Ranges show two runs on a shared host. [Full results, comparisons and methodology](PERFORMANCE.md)

## Documentation

[Installation](docs/guide.md#use-as-a-package) · [HTTP setup](docs/guide.md#serving-graphql) · [Typed resolvers](docs/guide.md#typed-services) · [DataLoader](docs/guide.md#automatic-loader-batching) · [Async I/O](docs/reactor.md) · [Subscriptions](docs/realtime.md) · [Federation](docs/federation.md) · [Compatibility](COMPATIBILITY.md)
