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

Use [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25) and Clang 16+ for graphql-blood v0.6.0. [Manual resolvers](docs/guide.md#manual-schemas-and-effects) can read response aliases through `call.response_name`. [Migrate validation settings](docs/guide.md#use-as-a-package) when upgrading from v0.4.0. For Blood 0.0.23, use [v0.1.0](https://github.com/bl42/graphql-blood/releases/tag/v0.1.0). Run from the repository root:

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

**64 concurrent clients** requested 100 posts per page over loopback HTTP. Four in five requests also fetched author names with DataLoader. Each server ran separately on one application CPU with four connections to the same PostgreSQL database.

| Server | Requests/s | p50 | p95 | p99 | Peak memory |
|---|---:|---:|---:|---:|---:|
| **graphql-blood** | **18,509** | **3.80 ms** | **3.97 ms** | **4.08 ms** | **9.4 MiB** |
| async-graphql | 3,182 | 22.57 ms | 25.74 ms | 29.42 ms | 29.2 MiB |
| Juniper | 1,710 | 43.89 ms | 48.84 ms | 51.77 ms | 34.6 MiB |
| Apollo Server | 708 | 92.06 ms | 129.51 ms | 144.21 ms | 264.1 MiB |

Six-round medians on a shared host with graphql-blood v0.2.0 and Blood 0.0.25. Latency is measured at the client; memory is peak application RSS. async-graphql averaged 2.11 author queries per nested request; the other servers issued one each. [Setup and raw samples](PERFORMANCE.md) · [SSE and multipart comparisons](PERFORMANCE.md#streaming-over-http)

## Documentation

[Installation](docs/guide.md#use-as-a-package) · [HTTP setup](docs/guide.md#serving-graphql) · [HTTP batching](docs/guide.md#http-operation-batching) · [Typed resolvers](docs/guide.md#typed-services) · [DataLoader](docs/guide.md#automatic-loader-batching) · [Async I/O](docs/reactor.md) · [Streams and subscriptions](docs/realtime.md) · [Federation](docs/federation.md) · [Compatibility](COMPATIBILITY.md) · [Roadmap](ROADMAP.md)
