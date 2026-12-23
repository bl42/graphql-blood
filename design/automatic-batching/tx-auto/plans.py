"""Inspect the transaction tests with and without the observation layer."""
from pathlib import Path
import re
import subprocess

base = Path(__file__).resolve().parent
roots = ["demo:demo." + name for path in sorted((base / "demo").glob("*_tests.blood"))
         for name in re.findall(r'^test "([^"]+)"', path.read_text(), re.M)]
assert len(roots) == 11
for flag, name in [("--graph", "tests.symbols"), ("--audit", "tests.screen")]:
    with (base / name).open("w") as out:
        subprocess.run([base.parent / "gate/inspect", ".blood/store-main", flag, *roots],
                       cwd=base, stdout=out, check=True)
rows = (base / "tests.screen").read_text().splitlines()
assert rows.count("groups=1 refused=0") == len(roots)
plans = {row for row in rows if row.startswith("screened ")}
assert len(plans) == 2 and all("directory:directory.reviewers" in row and "sources=1" in row for row in plans)
print("\n".join(roots))
print("specializations:", len(plans))
