# Uncached validation on reused schemas

[Issue #1](https://github.com/bl42/graphql-blood/issues/1) measures what happens
to the same query when unrelated object types are added to the schema:

```graphql
query Product($id: Int!) {
  product(id: $id) { id }
}
```

## Results

With 500 unrelated types, validation of this query on a subgraph fell from
**3.65 ms to 0.96 µs**. The indexed schema used 13 allocations and 10,344
bytes per call at every size. On v0.6.0 that grew from 17 allocations and
11,816 bytes to 22 allocations and 59,472 bytes.

These are medians over ten rounds on Linux x86-64, Blood 0.0.25, AMD Ryzen AI
Max+ 395, logical CPU 31. Each pair shows **v0.6.0 → v0.6.1**. Times are in
microseconds per validation.

| Schema | Case | 10 unrelated types | 100 | 500 |
|---|---|---:|---:|---:|
| Subgraph | Literal | 0.97 → 0.90 | 1.44 → 0.88 | 6.35 → 0.88 |
| Subgraph | Variable | 5.07 → 0.98 | 183.25 → 0.96 | 3,648.41 → 0.96 |
| Subgraph | Fragment | 1.27 → 1.19 | 1.74 → 1.18 | 6.82 → 1.19 |
| Subgraph | Introspection | 2.62 → 2.71 | 2.63 → 2.70 | 2.64 → 2.70 |
| Manual | Literal | 1.02 → 0.88 | 1.79 → 0.88 | 9.17 → 0.87 |
| Manual | Variable | 4.65 → 0.97 | 190.13 → 0.97 | 3,855.08 → 0.96 |
| Manual | Fragment | 1.32 → 1.18 | 2.09 → 1.18 | 9.23 → 1.18 |
| Manual | Interface | 0.96 → 0.76 | 2.46 → 0.76 | 11.70 → 0.76 |
| Manual | Union | 2.02 → 1.65 | 5.56 → 1.64 | 22.84 → 1.62 |
| Manual | Introspection | 2.71 → 2.67 | 3.73 → 2.68 | 6.64 → 2.68 |

Schema setup is timed separately. Building the indexes increased setup time
for the smallest subgraph by 24 µs. At 500 types the subgraph allocated 4.3%
more bytes during setup and took about a third of the time.

| Schema | Unrelated types | Setup (ms) | Setup allocations | Setup bytes |
|---|---:|---:|---:|---:|
| Subgraph | 10 | 0.098 → 0.123 | 543 → 589 | 240,568 → 248,872 |
| Subgraph | 100 | 0.264 → 0.209 | 596 → 1,078 | 783,352 → 796,704 |
| Subgraph | 500 | 2.480 → 0.836 | 624 → 3,100 | 2,559,304 → 2,669,760 |
| Manual | 10 | 0.028 → 0.017 | 100 → 125 | 22,048 → 27,768 |
| Manual | 100 | 6.202 → 0.069 | 715 → 600 | 755,196 → 206,696 |
| Manual | 500 | 637.098 → 0.365 | 4,140 → 2,615 | 12,829,528 → 850,876 |

## Reproduce

Run the comparison from the repository root on Linux with Blood 0.0.25, Python
3.12+ and `taskset`. Choose a new CSV path for each run.

```sh
python3 benchmarks/validation.py --base v0.6.0 --rounds 10 --csv validation.csv
```

The [runner](validation.py) builds the [same fixture](validation.blood) in
temporary workspaces, alternates the two release binaries on one logical CPU
and prints medians per call. Omit `--base` to measure the working tree alone.
`--cpu` defaults to the highest CPU in the process's affinity mask.

Each unrelated object has six `String` fields and precedes the queried types.
`subgraph` measures `Subgraph.parse` with the federation `_Any` codec.
`manual` measures `Schema.new` with explicit `OBJECT` definitions and
registration of a custom scalar codec. Both exclude fixture generation from
setup. The manual schema also has an interface and a union with two members
each; their membership stays fixed across sizes.

Every operation gets three warmups. Each timed call to `Schema.validate`
parses and validates the document again, with no document cache or resolver
calls. The introspection case validates `__type` and its selections; it
doesn't execute the query. CSV time, allocation count and allocated bytes are
totals for the indicated number of calls. Allocated bytes measure cumulative
heap traffic during the sample, including temporary storage.
