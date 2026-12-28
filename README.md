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

Use [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25) and Clang 16+ for this checkout. The [v0.1.0 release](https://github.com/bl42/graphql-blood/releases/tag/v0.1.0) uses Blood 0.0.23. Run from the repository root:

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
| **graphql-blood** | **17,780** | **3.95 ms** | **4.14 ms** | **4.24 ms** | **9.9 MiB** |
| async-graphql | 3,426 | 20.77 ms | 24.83 ms | 27.04 ms | 29.1 MiB |
| Juniper | 1,670 | 45.40 ms | 48.26 ms | 50.23 ms | 34.6 MiB |
| Apollo Server | 719 | 90.62 ms | 123.98 ms | 130.35 ms | 250.5 MiB |

Medians of six rounds on a shared host before typed streaming landed. Latency is measured at the client; memory is peak RSS of the application process. async-graphql averaged 2.10 author queries per nested request; the other servers issued one each. [Setup and raw samples](PERFORMANCE.md) · [SSE and multipart comparisons](PERFORMANCE.md#streaming-over-http)

## Documentation

[Installation](docs/guide.md#use-as-a-package) · [HTTP setup](docs/guide.md#serving-graphql) · [Typed resolvers](docs/guide.md#typed-services) · [DataLoader](docs/guide.md#automatic-loader-batching) · [Async I/O](docs/reactor.md) · [Streams and subscriptions](docs/realtime.md) · [Federation](docs/federation.md) · [Compatibility](COMPATIBILITY.md)
