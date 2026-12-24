"""Measure sampled and unsampled request paths with verified, unsaturated queues."""
import argparse
import csv
import os
from pathlib import Path
import shutil
import statistics
import subprocess as sp
import tempfile

from run import ROOT, HERE

parser = argparse.ArgumentParser()
parser.add_argument("--cpus", default=",".join(map(str, sorted(os.sched_getaffinity(0))[:2])))
parser.add_argument("--out", type=Path, required=True)
args = parser.parse_args()
with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    for package in ["graphql", "dataloader", "plugins", "examples"]:
        shutil.copytree(ROOT / package, work / package)
    for filename in ["workspace.blood", "package.lock"]:
        shutil.copyfile(ROOT / filename, work / filename)
    demo = work / "examples/diagnostics"
    manifest = demo / "package.blood"
    manifest.write_text(manifest.read_text().replace("diagnostics.main", "bench.main").replace('"diagnostics"', '"bench"'))
    fixture = (HERE / "native/main.blood").read_text().split("// Profile in process")[0]
    (demo / "main.blood").write_text(fixture + (HERE / "diagnostics.blood").read_text().removeprefix("namespace bench"))
    sp.run(["blood", "pkg", "fetch"], cwd=work, check=True)
    sp.run(["blood", "build", "bench.main", "--release", "-o", "profile"], cwd=work, check=True)
    with args.out.open("x") as fp, tempfile.TemporaryFile() as log:
        fp.write("round,mode,every,operations,elapsed_ns,allocations,bytes\n")
        fp.flush()
        result = sp.run(["taskset", "-c", args.cpus, "./profile"], cwd=work, stdout=fp, stderr=log)
        if result.returncode:
            log.seek(max(0, log.tell()-2048))
            raise RuntimeError(log.read())
        log.seek(0)
        assert sum(b"Post.author " in line for line in log) == 31 * (512 + 6)

with args.out.open() as fp:
    rows = list(csv.DictReader(fp))
for mode, every in sorted({(r["mode"], r["every"]) for r in rows}, key=lambda k: (k[0] != "disabled", k)):
    group = [r for r in rows if (r["mode"], r["every"]) == (mode, every)]
    assert len(group) == 30
    elapsed, allocations, volume = (statistics.median(int(r[key])/int(r["operations"]) for r in group)
                                    for key in ("elapsed_ns", "allocations", "bytes"))
    if mode == "disabled":
        baseline = elapsed
    print(f"{mode:9} 1/{every:3} {elapsed:8.0f} ns/op {elapsed / baseline - 1:+7.2%}  {allocations:.2f} allocations  {volume:.0f} bytes")
