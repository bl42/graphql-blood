"""Rebuild the portable experiments on stock Blood. No experimental compiler needed."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import os
import runpy
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = {
    "first-query": (5, "forum.main"),
    "application": (18, "app.main"),
    "phase-model": (62, "mixed.main"),
    "transaction": (4, "demo.main"),
    "tx-auto": (11, "demo.main"),
    "key-check": (4, "people.main"),
    "owner-stop": (7, "forum.main"),
    "dispatch-owner": (7, "forum.main"),
    "public-cost": (1, "timing.main"),
    "foreign-probe": (3, "client.main"),
    "foreign-input": (3, "client.main"),
    "site-id": (6, "people.main"),
    "sources": (7, "people.main"),
    "fetch-target": (7, "people.main"),
    "ergonomic": (7, "report.main"),
    "joined-final": (16, "mixed.main"),
    "checked-facts/array-gen": (8, "cli.main"),
    "checked-facts/vector-gen": (8, "cli.main"),
    "stop-stock": (171, None),
}


def run(cwd, *args, status=0, diagnostics=False, **environment):
    proc = subprocess.run(args, cwd=cwd, env={**os.environ, **environment},
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    if proc.returncode != status:
        raise RuntimeError(f"{cwd.name}: {args} returned {proc.returncode}, expected {status}\n"
                           + (proc.stdout + proc.stderr).decode(errors="replace")[-4000:])
    return proc.stdout + proc.stderr if diagnostics else proc.stdout


def copy_workspace(name, target):
    src = ROOT / name
    for file in (src / "workspace.blood", src / "package.lock", *src.glob("*/*.blood")):
        if file.is_file() and not file.name.startswith(".") and not file.parent.name.startswith("."):
            dest = target / file.relative_to(src)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, dest)


def installed_reader(target):
    copy_workspace("sources", target)
    runpy.run_path(str(ROOT / "sources/stage.py"))["install"](ROOT / "sources", target)


def check_failures(report, record, expected):
    def names(lines):
        return sorted(item.split(" (depth")[0] for item, following in zip(lines, lines[1:])
                      if " (depth" in item and following.startswith("  fail cases="))
    tests = names(record.read_text().splitlines())
    if len(tests) != expected or names(report.decode().splitlines()) != tests:
        raise RuntimeError(f"Failure set differs from {record}: {report.decode()}")


def negative(cwd, path, original, replacement, log, *selection):
    # Every control changes one assumption in this temporary copy. The tests
    # and expected user-visible outcomes are left untouched.
    file = cwd / path
    text = file.read_text()
    if text.count(original) != 1:
        raise RuntimeError(f"Could not uniquely identify the control in {path}")
    try:
        file.write_text(text.replace(original, replacement))
        trace = run(cwd, "blood", "test", *selection, "--engine", "native", "--release",
                    status=1, diagnostics=True)
        check_failures(trace, ROOT / log, 1)
        if log == "application/immediate.log":
            out = run(cwd, "blood", "run", "--release", "app.main")
            if out != (ROOT / "application/immediate.out").read_bytes():
                raise RuntimeError("The immediate control changed its response or effect counts")
    finally:
        file.write_text(text)


def experiment(name):
    count, entry = FIXTURES[name]
    failures = {"stop-stock": 4, "site-id": 1, "sources": 2, "fetch-target": 3,
                "dispatch-owner": 3, "tx-auto": 7}.get(name, 0)
    with TemporaryDirectory(prefix="gb-native-") as temp:
        cwd = Path(temp).resolve()
        copy_workspace(name, cwd)
        for mode in ("--release", "--guard"):
            report = run(cwd, "blood", "test", "--engine", "native", mode, status=int(bool(failures)), diagnostics=True)
            verdict = f"executed={count} passed={count-failures} failed={failures} skipped=0 refused=0"
            if verdict.encode() not in report:
                raise RuntimeError(f"{name} {mode}: {report.decode()}")
            if failures:
                log = "release.log" if mode == "--release" else "guarded.log"
                if name in ("site-id", "sources", "fetch-target"):
                    log = "control-" + log
                if name == "dispatch-owner":
                    log = "stock-" + mode[2:] + ".log"
                if name == "tx-auto":
                    log = "canonical-" + mode[2:] + ".log"
                check_failures(report, ROOT / name / log, failures)
        run(cwd, "blood", "check")
        run(cwd, "blood", "lint")
        if entry is None:
            return f"{name}: 167/171 in both modes; reproduced the four expected failures without grouping."
        binary = cwd / "example"
        run(cwd, "blood", "build", entry, "--release", "-o", binary)

        def matches(file, *args, program=binary):
            expected = (ROOT / name / file).read_bytes()
            for threads in ("1", "8"):
                trace = run(cwd, program, *args, BLOOD_THREADS=threads)
                if trace != expected:
                    raise RuntimeError(f"{name}: {file} differs with {threads} worker(s): {trace[:300]!r}")

        if name == "first-query":
            matches("run.log")
            result = "opening example: ten checks, eight singleton calls and four located errors at 1/8 workers"
        elif name == "application":
            matches("web.out")
            report = cwd / "report-cli"
            run(cwd, "blood", "build", "report.main", "--release", "-o", report)
            matches("cli.out", program=report)
            negative(cwd, "directory/hints.blood", """catch {
        dataloader.Stopped.Limit(.Keys) => return [],
        _ => fail .Unavailable,
    }""", "?? return []", "application/hints-red.log", "app/hints_tests.blood")
            negative(cwd, "dataloader/compat.blood", "(1u64 << 2) | (1u64 << 3)", "0",
                     "application/immediate.log")
            result = "web and CLI match at 1/8 workers; reproduced the broad fallback and missing wave selection failures"
        elif name == "phase-model":
            matches("one.tsv")
            matches("nested-one.tsv", "nested")
            matches("direct.tsv", "control")
            matches("standalone-one.out", "standalone")
            result = "hand-written model matches 42 mutations, 42 controls, 24 nested and two standalone outcomes at 1 and 8 workers"
        elif name == "transaction":
            matches("example.out")
            source = (cwd / "demo/store.blood").read_text()
            start = source.index("    sql.tx_write(")
            negative(cwd, "demo/store.blood", source[start:], """    provide {Tenant(tenant),data.Live,domain.Authorize} {
        directory.assign(keys)?
    }
}
""", "transaction/unwrapped.log")
            result = "the same command commits and rolls back at 1/8 workers; reproduced the failure without a transaction"
        elif name == "tx-auto":
            matches("canonical.tsv")
            return "tx-auto: 4/11 in both modes; reproduced the seven grouping failures and ten stock SQLite transactions at 1 and 8 workers."
        elif name == "key-check":
            run(cwd, binary)
            shutil.copyfile(ROOT / name / "variants/pure/main.blood", cwd / "people/main.blood")
            run(cwd, "blood", "build", entry, "--release", "-o", cwd / "pure")
            run(cwd, cwd / "pure")
            result = "both key comparators reconcile five signed references on stock Blood"
        elif name == "site-id":
            matches("stock.log")
            return "site-id: 5/6 in both modes; reproduced missing key accounting without grouping at 1 and 8 workers."
        elif name in ("sources", "fetch-target"):
            matches("stock.log")
            if name == "sources":
                folder = ROOT / name / "variants/installed"
                with TemporaryDirectory(prefix="gb-installed-") as variant:
                    w = Path(variant).resolve()
                    installed_reader(w)
                    for mode, flag in (("release", "--release"), ("guarded", "--guard")):
                        test = run(w, "blood", "test", "--engine", "native", flag, status=1, diagnostics=True)
                        if b"executed=8 passed=6 failed=2 skipped=0 refused=0" not in test:
                            raise RuntimeError(test.decode())
                        check_failures(test, folder / f"control-{mode}.log", 2)
                    run(w, "blood", "check")
                    run(w, "blood", "lint")
                    run(w, "blood", "build", entry, "--release", "-o", w / "variant")
                    matches("variants/installed/stock.log", program=w / "variant")
                return "sources: 5/7 and 6/8 with an installed helper in both modes; same-key controls at 1 and 8 workers."
            return "fetch-target: 4/7 in both modes; same and distinct named readers, both expression orders and combined credits at 1 and 8 workers."
        elif name == "owner-stop":
            matches("stock.tsv", "batches")
            result = "matches all 14 stock batch-interruption outcomes at 1 and 8 workers"
        elif name == "dispatch-owner":
            matches("stock.tsv")
            return "dispatch-owner: 4/7 in both modes; reproduced the singleton failures and 48 ungrouped cancellation traces at 1 and 8 workers."
        elif name == "public-cost":
            raw = run(cwd, binary, "legacy", "sibling", "100", "10", "0", "0")
            expected = [{"title": f"Post {i}", **{a: {"name": f"Name user-{i % 10}"} for a in ("a", "b")}}
                        for i in range(100)]
            if json.loads(raw) != {"data": {"feed": expected}}:
                raise RuntimeError("Unexpected result from the public deferred API")
            result = "public deferred API returned the expected 100 posts and both aliases"
        elif name == "foreign-input":
            matches("matched.log")
            result = "precomputed snapshot returns 20,10,20 using three singleton calls"
        elif name == "foreign-probe":
            run(cwd, binary)
            result = "ordinary code accepts pure Blood and libc abs, both in a fetch and without a load"
        elif name == "ergonomic":
            # This control intentionally returns 4: ordinary calls are still sequential.
            trace = run(cwd, binary, status=4)
            if trace != (ROOT / name / "unlowered.log").read_bytes():
                raise RuntimeError(f"Unexpected untransformed output: {trace!r}")
            result = "ordinary nested calls still use five singleton fetches (expected exit 4)"
        elif name == "joined-final":
            matches("one.tsv")
            result = "hand-written continuation matches all 24 recorded cases at 1 and 8 workers"
        else:
            for i, (mode, outcome) in enumerate((("ok", "values"), ("limit", "limit"), ("cancel", "cancel"))):
                trace = run(cwd, binary, mode)
                if not trace.startswith(f"case={i} outcome={outcome} ".encode()):
                    raise RuntimeError(f"Unexpected generated output in {mode}: {trace!r}")
            result = "generated two-read fixture completed success, key rejection and cancellation"
        return f"{name}: {count}/{count} release + guarded; check, lint, build succeeded; {result}."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=1, help="Concurrent independent workspaces (default: 1)")
    parser.add_argument("fixtures", nargs="*", help="Optional names; default is every portable experiment")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if set(args.fixtures) - FIXTURES.keys():
        parser.error("Choose from: " + ", ".join(FIXTURES))
    version = run(ROOT, "blood", "--version").decode().strip()
    if not version.startswith("blood 0.0.19 "):
        raise SystemExit(f"Expected stock Blood 0.0.19; found {version}")
    print(version, flush=True)
    with ThreadPoolExecutor(max_workers=min(args.jobs, len(FIXTURES))) as pool:
        for line in pool.map(experiment, args.fixtures or FIXTURES):
            print(line, flush=True)


if __name__ == "__main__":
    main()
