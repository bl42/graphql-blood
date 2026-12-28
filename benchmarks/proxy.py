"""Compare direct HTTP, nginx TLS termination and optional native HTTPS on a PostgreSQL feed."""
import argparse
from contextlib import contextmanager
import csv
import json
from pathlib import Path
import random
import socket
from statistics import median
import subprocess as sp
import tempfile
import time

import https_fixture
from postgres import REACTOR, SERVERS, SOCKETS, cluster, free_port
from run import SEED, build, command, stop

MODES = [SOCKETS, "apollo-loader", "juniper-loader", "async-graphql-loader"]
PATHS = ["http", "nginx"]
LEGACY_FIELDS = ("clients,round,order,mode,path,requests,elapsed_ns,p50_ns,p95_ns,p99_ns,warmup,"
                 "titles,repeated,unique,post_calls,post_rows,author_calls,author_rows,resets").split(",")
FIELDS = [*LEGACY_FIELDS, "rss_kib"]


def workload():
    # Each group of five visits five different pages. Stagger clients in client.go.
    pages = list(range(500))
    random.Random(SEED).shuffle(pages)
    for i, page in enumerate(pages):
        kind = (1, 0, 1, 2, 1)[i % 5]
        n = 100 if kind == 2 else 10
        start = page * 100
        fields = "title author{name}" if kind else "title"
        query = "query Feed($cursor:String!){posts(cursor:$cursor){" + fields + "}}"
        rows = []
        for j in range(100):
            row = {"title": f"Post {start+j}"}
            if kind:
                row["author"] = {"name": f"Name user-{(page*n+j%n)%10000}"}
            rows.append(row)
        yield {"Class": kind, "Body": {"query": query, "variables": {"cursor": f"{n}:{start}"}},
               "Expected": {"data": {"posts": rows}}}


@contextmanager
def running(work, cmd, env, port):
    process = sp.Popen(cmd, cwd=work, env=env)
    try:
        deadline = time.monotonic() + 15
        while process.poll() is None and time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
                    break
            except ConnectionRefusedError:
                time.sleep(0.02)
        else:
            raise RuntimeError(f"listener failed to start: {cmd}")
        yield process
    finally:
        stop(process)


@contextmanager
def route(work, path, backend):
    if path == "http":
        yield ["-url", f"http://127.0.0.1:{backend}/graphql"]
        return
    if path == "native":
        yield ["-url", f"https://127.0.0.1:{backend}/graphql", "-ca", "cert.pem"]
        return
    port = free_port()
    (work / "nginx.conf").write_text(f"""
        daemon off;
        master_process off;
        pid nginx.pid;
        error_log stderr error;
        events {{ worker_connections 1024; }}
        http {{
            access_log off;
            client_body_temp_path body;
            proxy_temp_path temp;
            keepalive_requests 1000000;
            upstream app {{
                server 127.0.0.1:{backend};
                keepalive 128;
                keepalive_requests 1000000;
            }}
            server {{
                listen 127.0.0.1:{port} ssl;
                ssl_certificate cert.pem;
                ssl_certificate_key key.pem;
                ssl_protocols TLSv1.3;
                location = /graphql {{
                    proxy_http_version 1.1;
                    proxy_set_header Connection "";
                    proxy_next_upstream off;
                    proxy_pass http://app;
                }}
            }}
        }}
    """)
    cmd = ["taskset", "-c", "5", "nginx", "-p", str(work), "-c", "nginx.conf", "-e", "stderr"]
    with running(work, cmd, None, port):
        yield ["-url", f"https://127.0.0.1:{port}/graphql", "-ca", "cert.pem"]


def reads(sql):
    counts = {}
    for line in sql("""SELECT query,calls,rows FROM pg_stat_statements
                      WHERE userid='reader'::regrole""").splitlines():
        query, calls, rows = line.split("|")
        if "FROM posts" in query and "split_part" in query:
            key = "posts"
        elif "FROM authors" in query and "ANY(" in query:
            key = "authors"
        elif query == "DISCARD ALL":
            key = query
        else:
            raise ValueError(query)
        if key in counts:
            raise ValueError(("duplicate SQL shape", key))
        counts[key] = int(calls), int(rows)
    return *counts["posts"], *counts["authors"], counts.get("DISCARD ALL", (0, 0))[0]


def sample(work, sql, database, clients, mode, path, check):
    port = free_port()
    cmd, env = command(13, mode, 100, 10, 0, False, port, False)
    cmd[-1] = {SOCKETS:"postgres-sockets", REACTOR:"postgres-reactor"}.get(mode, "postgres")
    env = {k: v for k, v in env.items() if not k.startswith(("PG", "BENCH_"))}
    env.update(BENCH_PORT=database["BENCH_PORT"], BENCH_SECRET=database["BENCH_SECRET"], BENCH_POOL="4")
    if path == "native":
        env.update(BENCH_CERT="cert.pem", BENCH_KEY="key.pem")
    if mode == REACTOR:
        env["BLOOD_THREADS"] = "5"
    sql("SELECT pg_stat_statements_reset();")
    with running(work, cmd, env, port) as server, route(work, path, port) as target:
        result = sp.check_output(["taskset", "-c", "8-11", "./client", *target,
                                  "-mix", "mix.json", "-clients", str(clients), "-tail", "-dedicated",
                                  "-warm", "100ms" if check else "1s",
                                  "-duration", "200ms" if check else "2s"],
                                 cwd=work, text=True, timeout=40)
        # Read the application's lifetime peak before teardown, excluding nginx and PostgreSQL.
        rss_kib = int(Path(f"/proc/{server.pid}/status").read_text().split("VmHWM:")[1].split()[0])
    count, elapsed, p50, p95, dials, _, p99, warm, titles, repeated, unique = map(int, result.split(","))
    if dials:
        raise ValueError("unexpected reconnect")
    return count, elapsed, p50, p95, p99, warm, titles, repeated, unique, *reads(sql), rss_kib


def validate(row):
    mode = row["mode"]
    n = row["requests"] + row["warmup"]
    nested = row["repeated"] + row["unique"]
    distinct = 10 * row["repeated"] + 100 * row["unique"]
    calls, rows = row["author_calls"], row["author_rows"]
    # Each client can end partway through its last five-request cycle.
    partial = row["clients"]
    if not (0 < row["p50_ns"] <= row["p95_ns"] <= row["p99_ns"] <= row["elapsed_ns"]
            and ("rss_kib" not in row or row["rss_kib"] > 0)
            and min(row["requests"], row["warmup"]) >= row["clients"]
            and min(row["titles"], row["repeated"], row["unique"]) > 0
            and abs(row["titles"] * 5 - n) <= 4 * partial
            and abs(row["unique"] * 5 - n) <= 4 * partial
            and n == row["titles"] + nested == row["post_calls"]
            and row["post_rows"] == 100 * n
            and nested <= calls <= rows <= 100 * nested and rows >= distinct
            and rows <= distinct + (calls - nested) * 10
            and row["resets"] == (n + calls if mode == SOCKETS else 0)
            and (mode not in (SOCKETS, REACTOR) or (calls, rows) == (nested, distinct))):
        raise ValueError(row)


def schedule(check=False, native=False):
    rng = random.Random(SEED)
    pairs = [(mode, path) for mode in MODES for path in PATHS]
    if native:
        pairs = [(SOCKETS, path) for path in [*PATHS, "native"]]
        if check:
            # A single client must wake from a worker completion without any other traffic.
            yield 1, 1, 1, REACTOR, "native"
    for clients in ([4] if check else [1, 16, 64]):
        for trial in range(1, 2 if check else 4):
            for order, pair in enumerate(rng.sample(pairs, len(pairs)), 1):
                yield clients, trial, order, *pair


def checked_rows(path, native):
    with path.open() as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames not in (LEGACY_FIELDS, FIELDS):
            raise ValueError("wrong fields")
        for key, raw in zip(schedule(native=native), reader, strict=True):
            row = {k: v if k in ("mode", "path") else int(v) for k, v in raw.items()}
            if tuple(row[k] for k in FIELDS[:5]) != key:
                raise ValueError(("wrong sample", key))
            validate(row)
            yield row


def report(paths, native=False):
    groups = {}
    requests = warmup = queries = resets = 0
    for path in paths:
        for row in checked_rows(path, native):
            groups.setdefault((row["clients"], row["mode"], row["path"]), []).append(row)
            requests += row["requests"]
            warmup += row["warmup"]
            queries += row["post_calls"] + row["author_calls"]
            resets += row["resets"]
    print(f"{requests:,} timed requests, {warmup:,} warmups, {queries:,} SQL reads and {resets:,} resets")
    print("clients mode path req/s p50 p95 p99 (ms) peak RSS (MiB) author calls per nested request")
    for (clients, mode, path), rows in sorted(groups.items()):
        rate = median(r["requests"] * 1e9 / r["elapsed_ns"] for r in rows)
        latency = [median(r[k] for r in rows) / 1e6 for k in ("p50_ns", "p95_ns", "p99_ns")]
        batches = sum(r["author_calls"] for r in rows) / sum(r["repeated"] + r["unique"] for r in rows)
        peaks = [r["rss_kib"] for r in rows if "rss_kib" in r]
        rss = f"{median(peaks) / 1024:.1f}" if len(peaks) == len(rows) else "n/a"
        print(clients, mode, path, f"{rate:,.1f}", *(f"{v:.3f}" for v in latency), rss, f"{batches:.4f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, nargs="+", help="verify complete runs and report medians across samples")
    parser.add_argument("--out", type=Path, default=Path("local-proxy.csv"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--native", action="store_true", help="compare the three Blood transports")
    args = parser.parse_args()
    if args.report:
        return report(args.report, args.native)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(work, ["blood"] if args.native else SERVERS, postgres=True)
        (work / "mix.json").write_text(json.dumps(list(workload()), separators=(",", ":")))
        https_fixture.identity(work)
        with (cluster(work, "0-3") as (sql, database),
              (work / "check.csv" if args.check else args.out).open("x", newline="") as out):
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow(FIELDS)
            for key in schedule(args.check, args.native):
                clients, _, _, mode, path = key
                values = sample(work, sql, database, clients, mode, path, args.check)
                row = [*key, *values]
                validate(dict(zip(FIELDS, row, strict=True)))
                writer.writerow(row)
                out.flush()
                print(*key, "verified", flush=True)
    if not args.check:
        report([args.out], args.native)


if __name__ == "__main__":
    main()
