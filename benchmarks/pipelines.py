"""Compare Blood, Juniper and async-graphql over PostgreSQL, one process at a time."""
import argparse
import csv
import json
import math
import os
from pathlib import Path
import random
import resource
from statistics import median
import subprocess as sp
import tempfile

from postgres import accounting, cluster
from run import RUST, build, command, messages

ENGINES = ["blood", *RUST]
STRATEGIES = ["direct", "pipeline-1", "pipeline-8", "loader"]
CASES = [(engine, strategy) for strategy in STRATEGIES for engine in ENGINES]
FIELDS = ("round,engine,strategy,authors,pool,cpu,iterations,elapsed_ns,"
          "user_us,system_us,voluntary,involuntary,db_us,post_calls,post_rows,"
          "author_calls,author_rows").split(",")
WARM = 100
ITERATIONS = 400


def expected_calls(strategy, authors, total):
    calls, rows = (1, authors) if strategy == "loader" else (100, 100)
    return total, total * 100, total * calls, total * rows


def sample(work, args, database, sql, engine, strategy, authors):
    mode = engine + ("-loader" if strategy == "loader" else "")
    cmd, env = command(args.cpu, mode, 100, authors, 0, False, "engine", False)
    cmd[-1] = strategy if strategy.startswith("pipeline-") else "postgres"
    env = {k: v for k, v in env.items() if not k.startswith("PG")}
    env.update(BENCH_PORT=database["BENCH_PORT"], BENCH_SECRET=database["BENCH_SECRET"],
               BENCH_POOL=str(args.pool), BLOOD_THREADS=str(20 + args.pool))
    body, expected = messages(100, authors)
    if sql("SELECT count(*) FROM pg_stat_activity WHERE usename='reader';") != "0":
        raise RuntimeError("previous reader is still connected")
    sql("SELECT pg_stat_statements_reset();")
    count = 1 if args.check else ITERATIONS
    total = count + WARM + 1
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    result = sp.check_output([*cmd, json.loads(body)["query"], str(WARM), str(count)],
                             cwd=work, env=env, timeout=90).splitlines()
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    if len(result) != 3 or result[-1] != expected or int(result[1]) <= 0:
        raise ValueError((engine, strategy, "unexpected result", str(result)[:240]))
    calls = accounting(sql, mode, total, authors)
    if calls != expected_calls(strategy, authors, total):
        raise ValueError((engine, strategy, "unexpected SQL totals", calls))
    db = float(sql("""SELECT sum(total_exec_time) FROM pg_stat_statements
                      WHERE userid='reader'::regrole;""")) * 1000 / total
    user, system, voluntary, involuntary = [
        (getattr(after, k) - getattr(before, k)) / total
        for k in ("ru_utime", "ru_stime", "ru_nvcsw", "ru_nivcsw")]
    return (count, int(result[1]), user * 1e6, system * 1e6, voluntary, involuntary, db, *calls)


def report(path):
    groups = {}
    operations = statements = 0
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != FIELDS:
            raise ValueError("wrong columns")
        for row in reader:
            case = row["engine"], row["strategy"]
            authors, pool, count, elapsed = (int(row[k]) for k in ("authors", "pool", "iterations", "elapsed_ns"))
            group = groups.setdefault((authors, pool, row["cpu"]), {})
            samples = group.setdefault(case, [])
            total = count + WARM + 1
            calls = tuple(int(row[k]) for k in FIELDS[-4:])
            stats = [float(row[k]) for k in FIELDS[8:13]]
            if (case not in CASES or authors not in (10, 100) or not 1 <= pool <= 16 or
                    int(row["round"]) != len(samples) + 1 or count != ITERATIONS or elapsed <= 0 or
                    any(not math.isfinite(v) or v < 0 for v in stats) or
                    calls != expected_calls(row["strategy"], authors, total)):
                raise ValueError(("invalid sample", reader.line_num))
            operations += count
            statements += calls[0] + calls[2]
            samples.append((elapsed / count / 1000, *stats))
    if (len({len(s) for group in groups.values() for s in group.values()}) != 1 or
            any(set(group) != set(CASES) for group in groups.values())):
        raise ValueError("empty or incomplete comparison")
    print(f"{operations:,} timed operations; {statements:,} SQL executions including warmup")
    for (authors, pool, cpu), group in groups.items():
        print(f"\n{authors} authors, {pool} connections, CPU {cpu} — median µs/op")
        print("| Strategy | " + " | ".join(ENGINES) + " |")
        print("|---|---:|---:|---:|")
        for strategy in STRATEGIES:
            cells = [f"{median(v[0] for v in group[e, strategy]):,.2f}" for e in ENGINES]
            print(f"| {strategy} | " + " | ".join(cells) + " |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", default="13")
    parser.add_argument("--db-cpus", default="0-3")
    parser.add_argument("--pool", type=int, default=4)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--authors", type=int, nargs="+", choices=[10, 100], default=[10, 100])
    parser.add_argument("--out", type=Path, default=Path("local-pipelines.csv"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.report:
        return report(args.report)
    if not 1 <= args.pool <= 16 or args.rounds < 1 or len(set(args.authors)) != len(args.authors):
        parser.error("choose a pool of 1–16, positive rounds and distinct author cases")
    cpus = set()
    for affinity in (args.cpu, args.db_cpus):
        selected = set(sp.check_output(["taskset", "-c", affinity, "python3", "-c",
                                        "import os; print(*os.sched_getaffinity(0))"], text=True).split())
        if selected & cpus:
            parser.error("server and database CPUs must be separate")
        cpus.update(selected)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(work, ENGINES, http=False, postgres=True)
        rng = random.Random(42)
        with (cluster(work, args.db_cpus) as (sql, database),
              open(os.devnull if args.check else args.out, "w" if args.check else "x", newline="") as out):
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow(FIELDS)
            for authors in args.authors:
                for trial in range(1, 2 if args.check else args.rounds + 1):
                    for engine, strategy in rng.sample(CASES, len(CASES)):
                        values = sample(work, args, database, sql, engine, strategy, authors)
                        writer.writerow([trial, engine, strategy, authors, args.pool, args.cpu, *values])
                        out.flush()
                    print(authors, "authors, round", trial, "verified", flush=True)
    if not args.check:
        report(args.out)


if __name__ == "__main__":
    main()
