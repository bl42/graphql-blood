"""Build the isolated Blood frontend and compare both installed loaders."""
import argparse
import csv
import json
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess as sp
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PIN = "2d107f137191b2c89b36998034017627a48fbf34"
CASES = [(1, 1, 20000), (100, 10, 3000), (100, 100, 3000)]


def frontend(upstream, work):
    compiler = work / "compiler"
    sp.run(["git", "clone", "--quiet", "--no-checkout", upstream, compiler], check=True)
    sp.run(["git", "checkout", "--quiet", "--detach", PIN], check=True, cwd=compiler)
    for name in ["lower.blood", "lower_tests.blood"]:
        shutil.copyfile(HERE / name, compiler / "compiler/drive" / ("loader_" + name))
    # Stage the upstream tree, then check our frontend and build the parser
    # it reaches. A full load checks unrelated compiler and example packages.
    env = {**os.environ, "BLOOD_JOBS": "2"}
    for cmd in (["load", "--stage-only", "."], ["test", "--engine", "native", "--release", "compiler/drive/loader_lower_tests.blood"],
                ["test", "--engine", "native", "--guard", "compiler/drive/loader_lower_tests.blood"],
                ["check", "compiler/drive/loader_lower.blood", "compiler/drive/loader_lower_tests.blood"],
                ["lint", "compiler/drive/loader_lower.blood", "compiler/drive/loader_lower_tests.blood"],
                ["build", "blood.drive.lower_main", "--release", "-o", work / "lower"]):
        sp.run(["blood", *cmd], cwd=compiler, check=True, env=env)
    return work / "lower"


def application(work, lower):
    app = work / "app"
    for package in ("graphql", "dataloader", "plugins", "examples"):
        shutil.copytree(ROOT / package, app / package)
    shutil.copyfile(ROOT / "package.lock", app / "package.lock")
    (app / "bench").mkdir()
    shutil.copyfile(ROOT / "benchmarks/native/package.blood", app / "bench/package.blood")
    (app / "workspace.blood").write_text((ROOT / "workspace.blood").read_text().replace("examples/greetings", "bench"))
    sp.run(["blood", "pkg", "fetch"], cwd=app, check=True)
    for name in ("builtin", "custom"):
        src = (HERE / "resolvers.blood").read_text()
        if name == "builtin":
            src = src.replace("Directory", "dataloader.Cache<User,UserError>")
        inp = work / "input.blood"
        inp.write_text(src)
        pieces = [(HERE / file).read_text().removeprefix("namespace bench\n") for file in ("app.blood", name + ".blood")]
        output = app / "bench/main.blood"
        generated = sp.check_output([lower, inp], text=True)
        output.write_text("\n".join([generated, *pieces]))
        for args in (["test", "--engine", "native", "--guard", "bench/main.blood"],
                     ["test", "--engine", "native", "--release", "bench/main.blood"],
                     ["check", "bench/main.blood"], ["lint", "bench/main.blood"],
                     ["build", "bench.main", "--release", "-o", work / name]):
            sp.run(["blood", *args], cwd=app, check=True)
        # The grouped layer still needs Users via author. Only checking
        # reviewer itself can catch its missing dependency here.
        inp.write_text(src.replace("needs { Users } fails", "fails"))
        invalid = sp.check_output([lower, inp], text=True)
        output.write_text("\n".join([invalid, *pieces]))
        check = sp.run(["blood", "check", "bench/main.blood"], cwd=app, text=True, capture_output=True)
        diagnostic = check.stdout + check.stderr
        if not check.returncode or "service_wiring" not in diagnostic or "bench.reviewer" not in diagnostic:
            raise ValueError("Expected missing Users on the original resolver: " + diagnostic)


def compare(work, cpu, out, chain=False):
    with out.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow("loader,posts,distinct,cpu,round,mode,iterations,elapsed_ns,allocs_per_op".split(","))
        for name in ("builtin", "custom"):
            for posts, distinct, count in CASES:
                expected = json.dumps({"data": {"posts": [{"reviewer": {"name": f"User key-{i%distinct}"}} for i in range(posts)]}},
                                      separators=(",", ":"))
                if chain:
                    expected = json.dumps({"data": {"posts": [{"company": {"name": f"team-{i%distinct%2}"}} for i in range(posts)]}},
                                          separators=(",", ":"))
                times = {"direct": [], "grouped": []}
                for trial in range(12):
                    for mode in (list(times) if trial % 2 == 0 else list(reversed(times))):
                        cmd = ["taskset", "-c", str(cpu), work / name, mode + ("-chain" if chain else ""), str(posts), str(distinct), str(count)]
                        elapsed, allocs, body = sp.check_output(cmd, text=True, timeout=30).splitlines()
                        if body != expected or min(int(elapsed), int(allocs)) <= 0:
                            raise ValueError((name, posts, distinct, mode, trial))
                        times[mode].append(int(elapsed)/count)
                        writer.writerow([name, posts, distinct, cpu, trial, mode, count, elapsed, allocs])
                before, after = map(median, times.values())
                print(f"{name} {posts}/{distinct}: {before:.1f} -> {after:.1f} ns/op ({after/before-1:+.2%})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="local Git checkout of anomalyco/blood containing the pinned revision")
    parser.add_argument("--cpu", type=int, default=max(os.sched_getaffinity(0)))
    parser.add_argument("--out", type=Path, help="new CSV for timings; omit to only build and test")
    parser.add_argument("--chain", action="store_true", help="time the two dependent reads")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        application(work, frontend(args.upstream.resolve(), work))
        if args.out:
            compare(work, args.cpu, args.out, args.chain)
