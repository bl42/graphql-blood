"""Run one GraphQL process at a time against a private, seeded PostgreSQL cluster."""
import argparse
from contextlib import contextmanager
import csv
import json
import os
from pathlib import Path
import random
import secrets
import socket
from statistics import median
import subprocess as sp
import tempfile
import time

from run import HERE, SEED, build, command, messages, stop

SERVERS = ["blood", "apollo", "juniper", "async-graphql"]
MODES = SERVERS + [m + "-loader" for m in SERVERS]
REACTOR = "blood-reactor-loader"
SOCKETS = "blood-sockets-loader"
PROVIDERS = ["blood-loader", REACTOR, SOCKETS]
FIELDS = ("authors,clients,pool,round,order,mode,requests,elapsed_ns,p50_ns,p95_ns,p99_ns,"
          "warmup,rss_kib,post_calls,post_rows,author_calls,author_rows").split(",")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return str(sock.getsockname()[1])


@contextmanager
def cluster(work, cpus):
    # No inherited libpq configuration or connections to an existing DB.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update(BENCH_PORT=free_port(), BENCH_SECRET=secrets.token_hex(24))
    data = work / "data"
    sp.run(["initdb", "-D", data, "-U", "admin", "--no-locale", "-E", "UTF8",
            "--auth-local=trust", "--auth-host=reject"], env=env, check=True, stdout=sp.DEVNULL)
    (data / "pg_hba.conf").write_text(
        "local all admin trust\nhost postgres reader 127.0.0.1/32 scram-sha-256\n")
    with (data / "postgresql.conf").open("a") as config:
        config.write("\nlisten_addresses='127.0.0.1'\nshared_preload_libraries='pg_stat_statements'\n"
                     "shared_buffers='128MB'\npassword_encryption='scram-sha-256'\n")
    ctl = ["pg_ctl", "-D", data, "-w", "-s"]
    sp.run(["taskset", "-c", cpus, *ctl, "-l", work / "postgres.log", "-o",
            f"-k . -p {env['BENCH_PORT']}", "start"], env=env, check=True)
    try:
        def sql(query):
            return sp.check_output(["psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-h", data,
                                    "-p", env["BENCH_PORT"], "-U", "admin", "-d", "postgres"],
                                   input=query, text=True, env=env).strip()
        sql((HERE / "postgres/seed.sql").read_text())
        counts = sql("SELECT count(*), count(DISTINCT author_id) FROM posts GROUP BY cohort ORDER BY cohort;")
        if counts.splitlines() != ["50000|5000", "50000|10000"]:
            raise ValueError(("unexpected seed", counts))
        print("PostgreSQL", sql("SHOW server_version;"), "100,000 posts, 10,000 authors", flush=True)
        yield sql, env
    finally:
        sp.run([*ctl, "stop", "-m", "fast"], env=env, check=True)


def check_reads(mode, total, authors, posts, post_rows, calls, rows):
    if (posts, post_rows) != (total, 100 * total):
        raise ValueError((mode, "unexpected post reads", posts, post_rows, total))
    if mode in (REACTOR, SOCKETS):
        if (calls, rows) == (total, authors * total):
            return
    elif mode.endswith("-loader"):
        # A scheduling delay can expire while sibling keys are still arriving.
        # Keep those batches and any repeated keys in the measurements.
        if total <= calls <= rows <= 100 * total and authors * total <= rows <= calls * authors:
            return
    elif calls == rows == 100 * total:
        return
    raise ValueError((mode, "unexpected author reads", calls, rows, total, authors))


def accounting(sql, mode, total, authors):
    # Only the read-only role runs application SQL. Track warmup and measurement together.
    rows = sql("""SELECT query,calls,rows FROM pg_stat_statements
                  WHERE userid='reader'::regrole ORDER BY query;""").splitlines()
    if mode == SOCKETS:
        if len(rows) != 3 or not rows[0].startswith("DISCARD ALL|"):
            raise ValueError(("missing session resets", rows))
        resets = int(rows.pop(0).split("|")[1])
        if resets != 2 * total:
            raise ValueError(("expected one reset per database read", resets, total))
    if len(rows) != 2:
        raise ValueError((mode, rows))
    read, post = [line.split("|") for line in rows]
    loaded = mode.endswith("-loader")
    actual = tuple(map(int, post[1:] + read[1:]))
    if ("FROM posts" not in post[0] or "FROM authors" not in read[0] or
            ("ANY(" in read[0]) != loaded):
        raise ValueError((mode, rows))
    check_reads(mode, total, authors, *actual)
    return (*actual, resets) if mode == SOCKETS else actual


def sample(work, args, sql, database, mode, authors, clients):
    port = free_port() if clients else "engine"
    cmd, env = command(args.cpu, mode, 100, authors, 0, False, port, False)
    cmd[-1] = {REACTOR:"postgres-reactor", SOCKETS:"postgres-sockets"}.get(mode, "postgres")
    env = {k: v for k, v in env.items() if not k.startswith("PG")}
    env.update(BENCH_PORT=database["BENCH_PORT"], BENCH_SECRET=database["BENCH_SECRET"],
               BENCH_POOL=str(args.pool), BLOOD_THREADS="1" if mode == SOCKETS else str(20 + args.pool))
    body, expected = messages(100, authors)
    if sql("SELECT count(*) FROM pg_stat_activity WHERE usename='reader';") != "0":
        raise RuntimeError("previous reader is still connected")
    sql("SELECT pg_stat_statements_reset();")
    if not clients:
        count = 1 if args.check else (500 if mode.endswith("-loader") else 200)
        warm = 1 if args.check else 100
        result = sp.check_output([*cmd, json.loads(body)["query"], str(warm), str(count)],
                                 cwd=work, env=env, timeout=90).splitlines()
        if len(result) != 3 or result[-1] != expected:
            raise ValueError((mode, str(result)[:240]))
        elapsed = int(result[1])
        warm += 1  # Untimed reference operation.
        p50 = p95 = p99 = rss = 0
    else:
        (work / "expected.json").write_bytes(expected)
        server = sp.Popen(cmd, cwd=work, env=env)
        try:
            deadline = time.monotonic() + 15
            while True:
                if server.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError(f"{mode} did not start")
                try:
                    with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.02)
            result = sp.check_output(["taskset", "-c", args.load_cpus, "./client",
                                      "-url", f"http://127.0.0.1:{port}/graphql",
                                      "-body", body, "-expected", "expected.json", "-clients", str(clients),
                                      "-tail", "-dedicated", "-warm", "100ms" if args.check else "1s",
                                      "-duration", "100ms" if args.check else f"{args.seconds}s"],
                                     cwd=work, text=True, timeout=args.seconds + 30)
            count, elapsed, p50, p95, dials, _, p99, warm = map(int, result.split(","))
            if dials:
                raise RuntimeError((mode, "reopened HTTP connections", dials))
            rss = int(Path(f"/proc/{server.pid}/status").read_text().split("VmHWM:")[1].split()[0])
        finally:
            stop(server)
    reads = accounting(sql, mode, count + warm, authors)
    if args.sockets and mode != SOCKETS:
        reads = (*reads, 0)
    return (count, elapsed, p50, p95, p99, warm, rss, *reads)


def report(path):
    samples = {}
    orders = {}
    total = calls = resets = 0
    with path.open() as stream:
        reader = csv.DictReader(stream)
        providers = reader.fieldnames == [*FIELDS, "reset_calls"]
        if not providers and reader.fieldnames not in (FIELDS, [f for f in FIELDS if f != "p99_ns"]):
            raise ValueError("wrong columns")
        tail = "p99_ns" in reader.fieldnames
        for row in reader:
            mode = row.pop("mode")
            r = {k: int(v) for k, v in row.items()}
            n = r["requests"] + r["warmup"]
            check_reads(mode, n, r["authors"], r["post_calls"], r["post_rows"], r["author_calls"], r["author_rows"])
            timing = (r["p50_ns"], r["p95_ns"], r["rss_kib"])
            if (mode not in (PROVIDERS if providers else [*MODES, REACTOR]) or
                    ((providers or mode == REACTOR) and not r["clients"]) or
                    r.get("reset_calls", 0) != (2*n if mode == SOCKETS else 0) or r["authors"] not in (10, 100) or
                    min(r["requests"], r["elapsed_ns"], r["pool"], r["warmup"]) <= 0 or
                    (r["clients"] and (min(timing) <= 0 or r["p50_ns"] > r["p95_ns"])) or
                    (tail and r["p99_ns"] < r["p95_ns"]) or
                    (not r["clients"] and (any(timing) or r.get("p99_ns")))):
                raise ValueError(("invalid sample", reader.line_num))
            key = r["pool"], r["authors"], r["clients"]
            orders.setdefault((key, r["round"]), set()).add(r["order"])
            group = samples.setdefault(key, {}).setdefault(mode, [])
            if r["round"] != len(group) + 1:
                raise ValueError(("bad round", reader.line_num))
            group.append(r)
            total += r["requests"]
            calls += r["post_calls"] + r["author_calls"]
            resets += r.get("reset_calls", 0)
    modes = PROVIDERS if providers else ([*MODES, REACTOR] if any(REACTOR in group for group in samples.values()) else MODES)
    if (len({len(rows) for group in samples.values() for rows in group.values()}) != 1 or
            any(order != set(range(1, len(modes) + 1)) for order in orders.values())):
        raise ValueError("missing rounds")
    print(f"{total:,} timed operations, {calls:,} reads and {resets:,} session resets including warmup")
    for (pool, authors, clients), group in samples.items():
        if set(group) != set(modes):
            raise ValueError("missing servers")
        columns = "p50 ms, p95 ms, p99 ms" if tail else "p50 ms, p95 ms"
        print(f"\n{pool} connections, {authors} authors,", f"{clients} HTTP clients: req/s, {columns}, peak MiB" if clients else "engine µs/op")
        for mode in modes:
            rows = group[mode]
            reads = sum(r["author_calls"] for r in rows) / sum(r["post_calls"] for r in rows)
            if clients:
                rate = median(r["requests"] * 1e9 / r["elapsed_ns"] for r in rows)
                p50, p95 = (median(r[k] for r in rows) / 1e6 for k in ("p50_ns", "p95_ns"))
                rss = median(r["rss_kib"] for r in rows) / 1024
                p99 = f" {median(r['p99_ns'] for r in rows)/1e6:8.3f}" if tail else ""
                print(f"{mode:21} {rate:9,.1f} {p50:8.3f} {p95:8.3f}{p99} {rss:6.1f}  {reads:.5f} author calls/op")
            else:
                print(f"{mode:21} {median(r['elapsed_ns']/r['requests']/1000 for r in rows):9,.2f}  {reads:.5f} author calls/op")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, default=13)
    parser.add_argument("--load-cpus", default="8-11")
    parser.add_argument("--db-cpus", default="0-3")
    parser.add_argument("--pool", type=int, default=4)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--seconds", type=int, default=1)
    parser.add_argument("--clients", nargs="+", type=int, default=[0, 1, 16, 64], help="0 = in process")
    parser.add_argument("--authors", nargs="+", type=int, choices=[10, 100], default=[10, 100])
    parser.add_argument("--out", type=Path, default=Path("local-postgres.csv"))
    parser.add_argument("--check", action="store_true")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--reactor", action="store_true", help="include the configured Blood reactor for HTTP-only comparisons")
    selection.add_argument("--sockets", action="store_true", help="compare Blood workers, task-backed reactor and socket-backed reactor")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.report:
        return report(args.report)
    if (args.reactor or args.sockets) and 0 in args.clients:
        parser.error("reactor comparisons require positive --clients")
    modes = PROVIDERS if args.sockets else ([*MODES, REACTOR] if args.reactor else MODES)
    if not (1 <= args.pool <= 16 and min(args.rounds, args.seconds) > 0 and
            all(0 <= n <= 128 for n in args.clients)):
        parser.error("invalid pool size, client count or duration")
    cpus = set()
    for affinity in [str(args.cpu), args.load_cpus, args.db_cpus]:
        selected = set(sp.check_output(["taskset", "-c", affinity, "python3", "-c",
                                        "import os; print(*os.sched_getaffinity(0))"], text=True).split())
        if selected & cpus:
            parser.error("server, client and DB CPU sets must be disjoint")
        cpus.update(selected)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(work, modes, postgres=True)
        with (cluster(work, args.db_cpus) as (sql, database),
              open(os.devnull if args.check else args.out, "w" if args.check else "x", newline="") as out):
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow([*FIELDS, "reset_calls"] if args.sockets else FIELDS)
            rng = random.Random(SEED)
            for authors in args.authors:
                for clients in args.clients:
                    for trial in range(1, 2 if args.check else args.rounds + 1):
                        for order, mode in enumerate(rng.sample(modes, len(modes)), 1):
                            values = sample(work, args, sql, database, mode, authors, clients)
                            writer.writerow([authors, clients, args.pool, trial, order, mode, *values])
                            out.flush()
                        print(authors, "authors,", clients, "clients, round", trial, "verified", flush=True)
    if not args.check:
        report(args.out)


if __name__ == "__main__":
    main()
