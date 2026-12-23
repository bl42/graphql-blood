"""Run isolated compiler experiments in both native test modes."""
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
variants = {
    (): ("native-stop", 171, 0),
    ("--control",): ("stop-stock", 171, 4),
    ("--sites",): ("site-id", 6, 0),
    ("--sources",): ("sources", 7, 0),
    ("--sources-installed",): ("sources-installed", 8, 0),
    ("--fetch-target",): ("fetch-target", 7, 0),
    ("--first-query",): ("first-query", 5, 0),
    ("--transactions",): ("tx-auto", 14, 0),
    ("--dispatch-before",): ("dispatch-before", 7, 3),
    ("--dispatch",): ("dispatch-owner", 7, 0),
    ("--updated-control",): ("dispatch-stop-stock", 171, 4),
    ("--updated-native",): ("dispatch-native-stop", 171, 0),
}
if tuple(sys.argv[1:]) not in variants:
    raise SystemExit("Unknown test variant")
case, total, failed = variants[tuple(sys.argv[1:])]
cwd = root / case
baseline = case in ("stop-stock", "dispatch-stop-stock")
env = dict(os.environ, TMPDIR=str(root / "record-stop"), BLOOD_QUERY_V2_COLD="1",
           BLOOD_STD_STORE=str(root / "auto/blood-r4-lib"))
compiler = [str(root / "auto/blood-r4"), "--all-errors"]

def call(name, args, result=0):
    log = cwd / (name + ".log")
    with log.open("w") as f:
        rc = subprocess.run(args, env=env, cwd=cwd, stdout=f, stderr=subprocess.STDOUT).returncode
    text = log.read_text()
    print(cwd.name, name, text.strip().splitlines()[-1][:135], flush=True)
    if rc != result:
        raise SystemExit(f"{name} exited {rc}: {text[:2000]}")
    return text

call("check", [*compiler, "check"])
call("lint", [*compiler, "lint"])
if not baseline:
    call("plans", [sys.executable, "-B", "plans.py"])
    env.update(BLOOD_CC=str(root / "record-stop/clang-group"), LAB_FIXTURE=cwd.name,
               BLOOD_KEEP_STAGE="1", BLOOD_KEEP_SYMS="1")
for mode, flag in [("release", "--release"), ("guarded", "--guard")]:
    link = cwd / (mode + "-link.log")
    if not baseline:
        link.unlink(missing_ok=True)
        env.update(LAB_LOG=link.name)
    text = call(mode, [*compiler, "test", "--engine", "native", flag], int(bool(failed)))
    if f"executed={total} passed={total-failed} failed={failed} skipped=0 refused=0" not in text:
        raise SystemExit(f"Unexpected {mode} result: {text[-2000:]}")
    if not baseline:
        if case in ("dispatch-before", "dispatch-owner"):
            assert link.read_text().count("sources=2 suspensions=5") == 1
        elif case == "site-id":
            assert all(f"sources=2 suspensions={n}" in link.read_text() for n in (2, 3))
        elif case in ("sources", "sources-installed"):
            assert link.read_text().count("suspensions=3") == 1
        elif case == "fetch-target":
            assert "suspensions=5" in link.read_text()
        elif case == "first-query":
            assert link.read_text().count("sources=1 suspensions=1") == 1
        elif case == "tx-auto":
            assert link.read_text().count("sources=1 suspensions=1") == 2
        else:
            assert link.read_text().count("sources=3 suspensions=5") == 2
