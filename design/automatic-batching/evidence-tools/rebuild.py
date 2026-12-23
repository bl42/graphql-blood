"""Rebuild the experimental compiler and replay selected research fixtures.

Use only with the reviewed local inputs and a disposable destination. The LLVM
experiment does not implement general ownership-safe continuation lowering.
"""
from argparse import ArgumentParser
from pathlib import Path
import os
import platform
import re
import runpy
import shlex
import shutil
import subprocess as sp
import sys
from replay import ROOT, check_failures, copy_workspace, installed_reader

PIN = "2d107f137191b2c89b36998034017627a48fbf34"
PROGRAMS = {
    "first-query": ("forum", "run"),
    "sources": ("people", "source"),
    "fetch-target": ("people", "source"),
    "owner-stop": ("forum", "run"),
    "dispatch-owner": ("forum", "run"),
    "http-stop": ("app", "sample"),
    "sqlite-stop": ("app", "sample"),
    "tx-auto": ("demo", "transactions"),
    "key-check": ("people", "source"),
    "foreign-input": ("client", "snap"),
    "site-id": ("people", "source"),
    "owner-cost": ("timing", "cost"),
    "final-wide": ("mixed", "handle"),
    "final-root": ("mixed", "handle"),
}
REJECTED_READERS = {
    "sources": {"forwarded": "forwarded fetch has no installed read binding",
                "wrapped": "wrapped fetch parameter has no verified source identity"},
    "fetch-target": {variant: "unresolved or nonterminal fetch parameter"
                     for variant in ("capture", "indirect", "schedules")},
}
SCREENS = {
    "safe-cases": ("refuse", "review14.screen"),
    "admission": ("client", "after14.screen"),
    "flow-probes": ("client", "check14.log"),
}
CASES = ["native", "owners", "foreign-probe", "callbacks", *PROGRAMS, "public-cost"]


def invoke(cwd, *args, env=None, expected=0, log=None):
    p = sp.run(args, cwd=cwd, env=env, stdout=sp.PIPE, stderr=sp.PIPE, timeout=1200)
    if log:
        (cwd / log).write_bytes(p.stdout + p.stderr)
    if p.returncode != expected:
        raise SystemExit(f"{cwd.name}: {args[:4]} exited {p.returncode} (expected {expected})\n"
                         + (p.stdout + p.stderr).decode(errors="replace")[-3200:])
    return p.stdout


def stage(base, upstream):
    # No working tree edits or untracked files are taken from the supplied checkout.
    base.mkdir(parents=True)
    clone = base / "source"
    invoke(base, "git", "clone", "--local", "--no-checkout", "--no-hardlinks", upstream, clone)
    invoke(clone, "git", "checkout", "--detach", PIN)
    assert invoke(clone, "git", "rev-parse", "HEAD").decode().strip() == PIN
    invoke(clone, "git", "apply", "--check", ROOT / "frontend.patch")
    invoke(clone, "git", "apply", ROOT / "frontend.patch")
    for src in sorted((ROOT / "tooling/compiler/drive").glob("inspect_*.blood")):
        shutil.copyfile(src, clone / "compiler/drive" / src.name)
    for folder in ("auto", "gate", "wide", "record-stop", "evidence-tools"):
        (base / folder).mkdir()
    for fixture in [*PROGRAMS, *SCREENS, "public-cost", "stop-stock", "native-stop", "foreign-probe",
                    "checked-facts/array", "checked-facts/vector", "checked-facts/corrupt"]:
        copy_workspace(fixture, base / fixture)
    runpy.run_path(str(ROOT / "tx-auto/stage.py"))["specialize"](ROOT, base / "tx-auto")
    # Swap the stock stand-ins for the inspected drivers. The application,
    # operations, providers and business tests are identical in both builds.
    for package in ("graphql", "dataloader"):
        target = base / "first-query" / package
        shutil.rmtree(target)
        target.mkdir()
        for file in (ROOT / "dispatch-owner" / package).glob("*.blood"):
            shutil.copyfile(file, target / file.name)
    for file in (ROOT / "first-query/forum").glob("*.blood"):
        assert file.read_bytes() == (base / "first-query/forum" / file.name).read_bytes()
    installed_reader(base / "sources-installed")
    for case, variants in REJECTED_READERS.items():
        for variant in variants:
            w = base / f"{case}-{variant}"
            copy_workspace(case, w)
            shutil.copyfile(ROOT / case / "variants" / variant / "repository.blood", w / "people/repository.blood")
    copy_workspace("key-check", base / "key-pure")
    shutil.copyfile(ROOT / "key-check/variants/pure/main.blood", base / "key-pure/people/main.blood")
    for variant in ("ref", "branch"):
        w = base / ("site-"+variant)
        copy_workspace("site-id", w)
        shutil.copyfile(ROOT / "site-id/variants" / variant / "main.blood", w / "people/main.blood")
    # Same application and assertions, with the previous scheduler.
    copy_workspace("dispatch-owner", base / "dispatch-before")
    shutil.copyfile(ROOT / "owner-stop/dataloader/direct.blood", base / "dispatch-before/dataloader/direct.blood")
    for fixture in ("owner-stop", "owner-cost", "native-stop", "stop-stock"):
        w = base / ("dispatch-" + fixture)
        copy_workspace(fixture, w)
        shutil.copyfile(ROOT / "dispatch-owner/dataloader/direct.blood", w / "dataloader/direct.blood")
    shutil.copyfile(ROOT / "owner-cost/bench.py", base / "dispatch-owner-cost/bench.py")
    shutil.copyfile(ROOT / "native-stop/plans.py", base / "dispatch-native-stop/plans.py")
    copy_workspace("dispatch-owner", base / "wrong-index")
    driver = base / "wrong-index/dataloader/direct.blood"
    code = driver.read_text()
    assert code.count("s.first_waiter=at") == 1
    driver.write_text(code.replace("s.first_waiter=at", "s.first_waiter=0"))
    for name in ("wide/lower.cpp", "owner-cost/bench.py", "native-stop/plans.py",
                 "record-stop/clang-group", "evidence-tools/test-suite.py", "site-id/plans.py", "http-stop/run.py",
                 "dispatch-owner/plans.py", "tx-auto/plans.py", "first-query/plans.py", "sources/plans.py",
                 "sqlite-stop/seed.py", "sqlite-stop/verify.py",
                 "checked-facts/array/pair.fragment", "checked-facts/vector/pair.fragment"):
        shutil.copy2(ROOT / name, base / name)
    shutil.copyfile(ROOT / "dispatch-owner/plans.py", base / "dispatch-before/plans.py")
    for name in ("fetch-target", "sources-installed"):
        shutil.copyfile(ROOT / "sources/plans.py", base / name / "plans.py")
    (base / "record-stop/clang-group").chmod(0o755)


def bootstrap(base):
    print("Building the Blood frontend, independent inspector and LLVM experiment", flush=True)
    src = base / "source"
    bc = base / "auto/blood-r4"
    invoke(src, "blood", "load", "--stage-only", ".", log="load.log")
    invoke(src, "blood", "--all-errors", "build", "--dev", "blood.drive.main", "-o", bc, log="compiler.log")
    invoke(src, bc, "build", "--std-store", base / "auto/blood-r4-lib", log="library.log")
    invoke(src, "blood", "--all-errors", "build", "--dev", "blood.drive.cfg_main", "-o",
           base / "gate/inspect", log="inspector.log")
    flags = invoke(base, "llvm-config", "--cxxflags", "--ldflags", "--libs", "--system-libs").decode()
    invoke(base / "wide", "clang++", "lower.cpp", "-o", "lower", *shlex.split(flags), "-std=c++20",
           "-Wno-unused-command-line-argument", "-g0", "-O0", log="pass.log")
    print(f"Built experimental tools from {PIN}", flush=True)


def environment(base):
    return dict(os.environ, BLOOD_STD_STORE=str(base / "auto/blood-r4-lib"), BLOOD_QUERY_V2_COLD="1")


def screen(base, workspace, target, mode="--audit", expected=0, output=None):
    env = environment(base)
    if output:
        env["PAIR_OUTPUT"] = str(output)
    return invoke(workspace, base / "gate/inspect", ".blood/store-main", mode, target,
                  env=env, expected=expected, log=mode[2:] + ".log")


def emit(base, workspace, pkg, name):
    env = environment(base)
    bc = base / "auto/blood-r4"
    out = workspace / f"{name}-ir"
    invoke(workspace, bc, "check", env=env, log="check.log")
    invoke(workspace, bc, "build", f"{pkg}.main", "--release", "--symbols", "--emit", "ir", "-o", out,
           env=env, log="emit.log")
    return out


def lower(base, case, workspace=None):
    pkg, name = PROGRAMS[case]
    w = workspace or base / case
    out = emit(base, w, pkg, name)
    target = f"{pkg}:{pkg}.main"
    symbols = screen(base, w, target, "--graph")
    verified = screen(base, w, target)
    assert b"groups=" in verified and b"refused=0" in verified and b"symbol " in symbols
    invoke(out, "bash", "bootstrap.sh", log="bootstrap.log")
    package_names = [pkg, "dataloader"]
    if pkg == "app":
        package_names.extend(["domain", "data", "web", "fixture"])
    if pkg == "demo":
        package_names.extend(["domain", "data", "directory"])
    if pkg == "client":
        package_names.append("graphql")
    pattern = re.compile(rb"^define .*@(?:blood\$(?:" + "|".join(package_names).encode() + rb")_|qfnthunk_)", re.M)
    modules = [f for f in sorted(out.glob("[0-9]*.ll")) if pattern.search(f.read_bytes())]
    objects = [f for f in sorted((out / ".obj").glob("*.o")) if out / f.stem not in modules]
    assert modules and objects
    flags = shlex.split(next(line[8:] for line in (out / "MANIFEST.txt").read_text().splitlines()
                             if line.startswith("cflags: ")))
    invoke(out, "llvm-link", *modules, "-o", "merged.bc")
    invoke(out, base / "wide/lower", w / "graph.log", "merged.bc", "grouped.ll", w / "audit.log",
           env=dict(os.environ, GB_CONTROL="matched.ll"), log="lower.log")
    for mode in ("matched", "grouped"):
        invoke(out, "opt", "-passes=verify", "-disable-output", mode + ".ll")
        invoke(out, "clang", "-c", *flags, "-Wno-unused-command-line-argument", mode + ".ll", "-o", mode + ".o")
        invoke(out, "clang", "-o", mode, *objects, mode + ".o", "-lm")
    return out


def compare(case, out):
    cwd = out.parent
    ref = ROOT / case
    grouped = out / "grouped"
    def run(*args, binary=grouped, workers=1):
        return invoke(cwd, binary, *args, env=dict(os.environ, BLOOD_THREADS=str(workers)))
    if case in ("first-query", "sources", "fetch-target"):
        if cwd.name == "sources-installed":
            ref = ref / "variants/installed"
        for workers in (1, 8):
            for mode, record in (("matched", "matched"), ("grouped", "one")):
                trace = run(binary=out / mode, workers=workers)
                assert trace == (ref / (record + ".log")).read_bytes(), (cwd.name, mode, workers)
                name = record if workers == 1 else ("eight" if mode == "grouped" else "matched-eight")
                (cwd / (name + ".log")).write_bytes(trace)
        return "matched and grouped outcomes at 1 and 8 workers"
    if case == "owner-stop":
        for workers in (1, 8):
            for args, expected in (([], "fixed-one.log"), (["controls"], "controls-one.log"), (["batches"], "one.tsv")):
                assert run(*args, workers=workers) == (ref / expected).read_bytes(), (workers, expected)
        for binary, expected, workers in ((out / "matched", "matched.tsv", 1),
                                          (grouped, "grouped-one.tsv", 1), (grouped, "grouped-eight.tsv", 8)):
            trace = run(ROOT / "final-contract/queries.txt", binary=binary, workers=workers)
            # Exclude the thread ID and start/end timestamps; compare everything else.
            def stable(data):
                rows = [row.split(b"\t", 4) for row in data.splitlines()]
                assert len(rows) == 2048
                return [(r[0], r[4]) for r in rows]
            assert stable(trace) == stable((ref / expected).read_bytes()), expected
            (cwd / expected).write_bytes(trace)
        return "28 fixed, 36 controls, 14 batch stops; all 2,048 responses, effects and dispatch traces at 1 and 8 workers"
    if case == "dispatch-owner":
        expected = "before.tsv" if cwd.name == "dispatch-before" else "one.tsv"
        for workers in (1, 8):
            assert run(workers=workers) == (ref / expected).read_bytes(), (expected, workers)
        return "48 dispatch cancellations at 1 and 8 workers"
    if case == "http-stop":
        summary = invoke(cwd, sys.executable, "-B", "run.py", grouped, log="http.log")
        assert b"request ok" in summary and b"limited ok" in summary and b"default ok" in summary
        return "three HTTP listeners"
    if case == "sqlite-stop":
        if not (cwd / "people.db").exists():
            invoke(cwd, sys.executable, "-B", "seed.py")
    if case == "tx-auto":
        for workers in (1, 8):
            assert run(workers=workers) == (ref / "one.tsv").read_bytes()
            assert run(binary=out / "matched", workers=workers) == (ref / "matched.tsv").read_bytes()
        return "ten SQLite transactions with matched and grouped reads at 1 and 8 workers"
    if case == "key-check":
        compare_audit((cwd / "audit.log").read_bytes(), ref / "pure.log")
        assert "sources=1 suspensions=1" in (out / "lower.log").read_text()
        for workers in (1, 8):
            for mode in ("matched", "grouped"):
                assert run(binary=out / mode, workers=workers) == b""
        return "reentrant comparison refused, scalar comparison passed with five references and three keys"
    if case in ("foreign-input", "sqlite-stop", "site-id"):
        assert run(binary=out / "matched") == (ref / "matched.log").read_bytes()
    if case == "owner-cost":
        for variant in ("direct", "modern"):
            row = run(variant, "feed", "100", "10", "0", "5").split(b",")
            assert row[7:9] == ([b"100", b"100"] if variant == "direct" else [b"1", b"10"])
        return "direct and grouped benchmark smoke checks"
    for workers in (1, 8):
        assert run(workers=workers) == (ref / "one.log").read_bytes(), (case, workers)
    return "same responses and dispatches at 1 and 8 workers"


def compare_audit(audit, record):
    # Historical safety screens predate the full-symbol group and read records.
    # Retain every other byte, including every diagnostic and decision.
    previous = b"".join(line for line in audit.splitlines(keepends=True)
                        if not line.startswith((b"group-proof ", b"read-proof ")))
    assert previous == record.read_bytes(), record


def reader_refusals(base, case):
    for variant, reason in REJECTED_READERS[case].items():
        w = base / f"{case}-{variant}"
        invoke(w, base / "auto/blood-r4", "check", env=environment(base), log="check.log")
        audit = screen(base, w, "people:people.main", "--audit", 21)
        assert reason.encode() in audit and b"refused=1" in audit, variant
        assert b"people/repository.blood:" in audit


def reject_report(base, out, name, report, reason):
    output = name + ".ll"
    (out / output).unlink(missing_ok=True)
    args = [] if report is None else [report]
    log = out.parent / (name + ".log")
    invoke(out, base / "wide/lower", out.parent / "graph.log", "merged.bc", output, *args,
           expected=2, log=log)
    assert "refused: " + reason in log.read_text(), name
    assert not (out / output).exists()


def reject_incomplete_proofs(base, out):
    w = out.parent
    audit = (w / "audit.log").read_text()
    reads = [line for line in audit.splitlines(keepends=True) if line.startswith("read-proof ")]
    assert len(reads) == 5
    # Current and alias use two adapters to the same terminal named function.
    # Archive uses the same installed expression with a different target.
    current, alias, archived = (r.split() for r in reads[:3])
    assert current[:-2] == alias[:-2] == archived[:-2]
    assert current[-2] != alias[-2] and current[-1] == alias[-1] != archived[-1]
    def reject(name, change, reason):
        plan = None
        if change is not None:
            plan = w / (name + ".plan")
            plan.write_text(change)
        reject_report(base, out, name, plan, reason)
    reject("absent", None, "an inspection report is required")
    reject("unrelated", audit.replace("group-proof fn_", "group-proof other_"), "group missing from")
    reject("lost", audit.replace(reads[2], ""), "unverified fetch for this group and expression")
    reject("swapped", audit.replace(archived[-1], current[-1]), "IR and BIR disagree on the resolved fetch target")
    reject("merged", audit.replace(reads[4], reads[3]), "unidentified read site")


def owners(base):
    for kind in ("array", "vector", "corrupt"):
        w = base / "checked-facts" / kind
        invoke(w, base / "auto/blood-r4", "check", env=environment(base), log="check.log")
        output = w / "generated"
        output.mkdir(exist_ok=True)
        if kind == "corrupt":
            screen(base, w, "cli:cli.main", "--checked-pair", 20, output)
            assert not list(output.iterdir()) and b"receipt is [str;3]" in (w / "checked-pair.log").read_bytes()
            continue
        screen(base, w, "cli:cli.main", "--audit", 21)
        assert b"requires a typed cancellation drop" in (w / "audit.log").read_bytes()
        screen(base, w, "cli:cli.main", "--checked-pair", 0, output)
        for filename in ("main.blood", "cancel.blood"):
            reference = ROOT / "checked-facts" / f"{kind}-gen/cli" / filename
            assert (output / filename).read_bytes() == reference.read_bytes()


def suite(base, *flags):
    print(invoke(base, sys.executable, "-B", "evidence-tools/test-suite.py", *flags).decode().strip(), flush=True)
    controls = {
        ("--control",): ("stop-stock", "stop-stock/", 4),
        ("--dispatch-before",): ("dispatch-before", "dispatch-owner/before-", 3),
        ("--updated-control",): ("dispatch-stop-stock", "dispatch-owner/stop-stock-", 4),
    }
    if flags in controls:
        fixture, expected, count = controls[flags]
        for name in ("release.log", "guarded.log"):
            check_failures((base / fixture / name).read_bytes(), ROOT / (expected + name), count)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New disposable directory; never the evidence bundle")
    parser.add_argument("--source", type=Path, help="Local Git repository containing the pinned Blood revision")
    parser.add_argument("--resume", action="store_true", help="Use the existing experimental tools in the destination")
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--tools-only", action="store_true")
    args = parser.parse_args()
    if not __debug__ or platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("Run on Linux x86-64, with Python assertions enabled")
    base = args.destination.resolve()
    if base == ROOT or ROOT in base.parents or any(c.isspace() for c in str(base)):
        parser.error("Use a disposable destination outside this bundle, with no whitespace")
    if not invoke(ROOT, "blood", "--version").startswith(b"blood 0.0.19 "):
        parser.error("Requires stock Blood 0.0.19")
    if not invoke(ROOT, "llvm-config", "--version").startswith(b"21.") or b"version 21." not in invoke(ROOT, "clang", "--version"):
        parser.error("Requires LLVM and Clang 21")
    if not args.resume:
        if not args.source or base.exists():
            parser.error("Supply --source and a fresh destination")
        stage(base, args.source.resolve())
        bootstrap(base)
    if args.tools_only:
        return
    for case in args.cases:
        print(f"{case}: starting", flush=True)
        if case == "native":
            for opts in (["--control"], []):
                suite(base, *opts)
            result = "167/171 ungrouped and 171/171 grouped in release and guarded modes"
        elif case == "owners":
            owners(base)
            result = "raw refusal, two byte-identical typed emissions and an unsupported layout refusal"
        elif case == "foreign-probe":
            w = base / case
            invoke(w, base / "auto/blood-r4", "check", env=environment(base), log="check.log")
            screen(base, w, "client:client.main", "--audit", 21)
            report = (w / "audit.log").read_bytes()
            assert report.count(b"opaque foreign call abs") == 2
            assert b"sources=0 cuts=0" in report and b"groups=3 refused=2" in report
            result = "opaque C call refused, with and without a load"
        elif case == "callbacks":
            for name, (pkg, record) in SCREENS.items():
                w = base / name
                invoke(w, base / "auto/blood-r4", "check", env=environment(base), log="check.log")
                audit = screen(base, w, f"{pkg}:{pkg}.main", "--audit", 21)
                compare_audit(audit, ROOT / name / record)
            result = "36 safety, dependency and callback decisions reproduced, including all 28 refusals"
        elif case == "key-check":
            w = base / case
            invoke(w, base / "auto/blood-r4", "check", env=environment(base), log="check.log")
            audit = screen(base, w, "people:people.main", "--audit", 21)
            compare_audit(audit, ROOT / case / "audit.log")
            result = compare(case, lower(base, case, base / "key-pure"))
        elif case == "dispatch-owner":
            for fixture, flag in (("dispatch-before", "--dispatch-before"), ("dispatch-owner", "--dispatch")):
                suite(base, flag)
                result = compare(case, lower(base, case, base / fixture))
            result += "; 4/7 before and 7/7 after in release and guarded modes"
            w = base / "wrong-index"
            invoke(w, base / "auto/blood-r4", "check", env=environment(base), log="check.log")
            refused = screen(base, w, "forum:forum.main", "--audit", 20)
            assert b"unverified DataLoader implementation" in refused
            for original in ("owner-stop", "owner-cost"):
                compare(original, lower(base, original, base / ("dispatch-" + original)))
            for flag in ("--updated-control", "--updated-native"):
                suite(base, flag)
            result += "; modified driver refused; 2,048 documents, 171 tests and benchmark smoke checks repeated"
        elif case == "public-cost":
            w = base / case
            out = emit(base, w, "timing", "deferred")
            invoke(out, "bash", "bootstrap.sh", log="bootstrap.log")
            invoke(w, sys.executable, "-B", ROOT / "evidence-tools/link-deferred.py", log="aligned.log")
            assert invoke(w, out / "aligned", "legacy", "feed", "100", "10", "0", "5").split(b",")[7:9] == [b"1", b"10"]
            result = "matched build of the public deferred benchmark"
        else:
            out = lower(base, case)
            result = compare(case, out)
            if case == "first-query":
                suite(base, "--first-query")
                result += "; 5/5 in both modes; unchanged example, eight calls to one"
            if case in REJECTED_READERS:
                reader_refusals(base, case)
                suite(base, "--" + case)
                if case == "sources":
                    compare(case, lower(base, case, base / "sources-installed"))
                    suite(base, "--sources-installed")
                    # Same package and key type, real report from a different installed reader.
                    reject_report(base, out, "missing-direct", None, "an inspection report is required")
                    reject_report(base, out, "unrelated-direct", base / "sources-installed/audit.log",
                                  "group missing from the inspection report")
                    result += "; 7/7 and 8/8 in both modes; forwarded, rewrapped and reinstalled sources; two reader refusals; absent and unrelated direct-read reports refused"
                else:
                    reject_incomplete_proofs(base, out)
                    result += "; 7/7 in both modes; four sources, three unsafe or unresolved callbacks and five incomplete or inconsistent reports refused"
            if case == "tx-auto":
                suite(base, "--transactions")
                result += "; 14/14 transaction and cache tests in release and guarded modes"
            if case == "site-id":
                suite(base, "--sites")
                for variant in ("ref", "branch"):
                    compare(case, lower(base, case, base / ("site-"+variant)))
                result += "; 6/6 source-identity and cache tests in release and guarded modes; named callbacks across methods and branches"
        print(f"{case}: {result}", flush=True)


if __name__ == "__main__":
    main()
