"""Compare Apollo and Blood servers or measure optional execution controls on Linux."""
import argparse
import csv
import http.client
import json
import os
from pathlib import Path
import random
import shutil
import socket
import subprocess as sp
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODES = ["apollo", "blood", "apollo-loader", "blood-loader"]
CACHE_MODES = ["configured", "cache", "configured-loader", "cache-loader"]
DISCONNECT_MODES = ["configured", "disconnect", "configured-loader", "disconnect-loader"]
BUDGET_MODES = ["configured", "budget"]
# workload, posts, distinct authors, simulated microseconds per call, clients
DEFAULT_CASES = [
    ("hello", 0, 0, 0, 16),
    ("single", 1, 1, 0, 16),
    ("repeated", 100, 10, 0, 16),
    ("unique", 100, 100, 0, 16),
    ("work", 100, 10, 25, 16),
    ("serial", 100, 10, 0, 1),
]
CASES = DEFAULT_CASES + [
    ("variable", 0, 0, 0, 16),
    ("envelope", 0, 0, 0, 16),
]
SEED = 20261223
FIELDS = ("case,posts,authors,work_us,clients,round,order,server,fetches,keys,"
          "requests,elapsed_ns,p50_ns,p95_ns,new_connections,client_cpu_ns").split(",")


def build_native(work):
    for package in ["graphql", "dataloader", "plugins", "examples/configured"]:
        shutil.copytree(ROOT / package, work / package)
    shutil.copytree(HERE / "native", work / "bench")
    shutil.copyfile(ROOT / "package.lock", work / "package.lock")
    manifest = (ROOT / "workspace.blood").read_text()
    (work / "workspace.blood").write_text(manifest.replace("examples/greetings", "bench"))
    sp.run(["blood", "pkg", "fetch"], cwd=work, check=True)
    sp.run(["blood", "build", "bench.main", "--release", "-o", "server"], cwd=work, check=True)


def build(work, modes):
    build_native(work)
    shutil.copyfile(HERE / "client.go", work / "client.go")
    commands = [
        ["go", "build", "-o", "client", "client.go"],
    ]
    if "apollo" in modes:
        for name in ("package.json", "package-lock.json", "apollo.mjs"):
            shutil.copyfile(HERE / name, work / name)
        commands.append(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"])
    for command in commands:
        sp.run(command, cwd=work, env=dict(os.environ, CGO_ENABLED="0"), check=True)


def messages(size, distinct, name=""):
    if not size:
        body = '{"query":"{hello}"}'
        if name == "variable":
            body = json.dumps({"query": "query($show:Boolean!){hello @include(if:$show)}",
                               "variables": {"show": True}})
        elif name == "envelope":
            body = json.dumps({"query": "{hello}", "variables": {"unused": ["a" * 90] * 128},
                               "extensions": {"notes": ["b" * 64] * 64}})
        return body, b'{"data":{"hello":"Hello, world!"}}'
    posts = [{"title": f"Post {i}", "author": {"name": f"Name user-{i % distinct}"}}
             for i in range(size)]
    expected = json.dumps({"data": {"posts": posts}}, separators=(",", ":"))
    return '{"query":"{posts{title author{name}}}"}', expected.encode()


def start(work, cpu, mode, size, distinct, cost, trace):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    exe = ["node", "apollo.mjs"] if mode.startswith("apollo") else ["./server"]
    cmd = ["taskset", "-c", str(cpu), *exe, str(port), mode, str(size), str(distinct),
           str(cost), "trace" if trace else "time"]
    env = dict(os.environ, NODE_ENV="production", BLOOD_THREADS="1")
    for name in list(env):
        if name.startswith("APOLLO_") or name in ("NODE_OPTIONS", "BLOOD_RT_NOCACHE", "BLOOD_RT_SCRUB"):
            del env[name]
    server = sp.Popen(cmd, cwd=work, env=env, stdout=trace or sp.DEVNULL)
    try:
        deadline = time.monotonic() + 15
        while server.poll() is None and time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    return server, port
            except ConnectionRefusedError:
                time.sleep(0.02)
        raise RuntimeError(f"{mode} did not start")
    except BaseException:
        stop(server)
        raise


def stop(server):
    server.terminate()
    try:
        server.wait(timeout=5)
    except sp.TimeoutExpired:
        server.kill()
        server.wait()


def preflight(work, cpu, mode, size, distinct, cost, body, expected):
    """Two consecutive operations must each issue their own expected reads."""
    reads = ([distinct] if mode.endswith("-loader") else [1] * size) if size else []
    with tempfile.TemporaryFile() as trace:
        server, port = start(work, cpu, mode, size, distinct, cost, trace)
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            for _ in range(2):
                conn.request("POST", "/graphql", body, {"Content-Type": "application/json", "Accept": "application/json"})
                reply = conn.getresponse()
                data = reply.read().strip()
                if reply.status != 200 or data != expected:
                    raise RuntimeError((mode, reply.status, data[:250]))
            conn.close()
        finally:
            stop(server)
        trace.seek(0)
        actual = list(map(int, trace.read().splitlines()))
        if actual != ([0] + reads) * 2:
            raise RuntimeError((mode, "unexpected calls", actual))
    return len(reads), sum(reads)


def measure(work, args, case, writer, out):
    modes = args.modes
    name, size, distinct, cost, clients = case
    body, expected = messages(size, distinct, name)
    (work / "expected.json").write_bytes(expected)
    counts = {mode: preflight(work, args.cpu, mode, size, distinct, cost, body, expected)
              for mode in modes}
    print(name, "verified calls and keys:", counts, flush=True)
    if args.check:
        return
    servers = {}
    try:
        for mode in modes:
            servers[mode] = start(work, args.cpu, mode, size, distinct, cost, None)
        rng = random.Random(SEED + CASES.index(case))
        for trial in range(1, args.rounds + 1):
            order = rng.sample(modes, len(modes))
            for pos, mode in enumerate(order, 1):
                server, port = servers[mode]
                sample = sp.check_output([
                    "taskset", "-c", args.load_cpus, "./client",
                    "-url", f"http://127.0.0.1:{port}/graphql",
                    "-body", body, "-expected", "expected.json", "-clients", str(clients),
                    "-warm", "3s" if trial == 1 else "1s", "-duration", f"{args.seconds}s",
                ], cwd=work, text=True, timeout=args.seconds + 30)
                if server.poll() is not None:
                    raise RuntimeError(f"{mode} exited during a run")
                values = list(map(int, sample.strip().split(",")))
                writer.writerow([*case, trial, pos, mode, *counts[mode], *values])
                out.flush()
            print(name, "round", trial, "complete", flush=True)
    finally:
        for server, _ in servers.values():
            stop(server)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, default=13)
    parser.add_argument("--load-cpus", default="8-11")
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--seconds", type=int, default=3)
    parser.add_argument("--out", type=Path, default=Path("local.csv"))
    parser.add_argument("--check", action="store_true", help="verify responses and reads only")
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument("--cache", dest="modes", action="store_const", const=CACHE_MODES,
                            help="compare direct and loader resolvers with the document cache off and on")
    comparison.add_argument("--disconnect", dest="modes", action="store_const", const=DISCONNECT_MODES,
                            help="compare direct and loader resolvers with query cancellation off and on")
    comparison.add_argument("--budget", dest="modes", action="store_const", const=BUDGET_MODES,
                            help="compare configured Blood with all five execution limits off and on")
    parser.set_defaults(modes=MODES)
    parser.add_argument("--cases", nargs="+", choices=[c[0] for c in CASES], default=[c[0] for c in DEFAULT_CASES])
    args = parser.parse_args()
    if args.rounds < 1 or args.seconds < 1 or args.cpu not in os.sched_getaffinity(0):
        parser.error("choose positive rounds and seconds, and an available server CPU")
    load_cpus = sp.check_output(["taskset", "-c", args.load_cpus, "python3", "-c",
                                 "import os; print(*os.sched_getaffinity(0))"], text=True)
    if str(args.cpu) in load_cpus.split():
        parser.error("choose separate CPUs for the load generator and server")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(work, args.modes)
        with open(os.devnull if args.check else args.out, "w" if args.check else "x", newline="") as out:
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow(FIELDS)
            for case in CASES:
                if case[0] in args.cases:
                    measure(work, args, case, writer, out)


if __name__ == "__main__":
    main()
