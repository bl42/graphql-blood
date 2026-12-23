"""Inspect each test that selects a directory source before linking."""
from pathlib import Path
import re
import subprocess

base = Path(__file__).resolve().parent
text = (base / "people/sources_tests.blood").read_text()
roots = ["people:people." + name for name in re.findall(r'^test "([^"]+)"', text, re.M)]
assert len(roots) == 3
for flag, name in [("--graph", "tests.symbols"), ("--audit", "tests.screen")]:
    with (base / name).open("w") as out:
        subprocess.run([base.parent / "gate/inspect", ".blood/store-main", flag, *roots],
                       cwd=base, stdout=out, check=True)
rows = (base / "tests.screen").read_text().splitlines()
assert rows.count("groups=1 refused=0") == len(roots)
assert all("sources=2" in row for row in rows if row.startswith("screened "))
print("\n".join(roots))
print("specializations:", len(set(row for row in rows if row.startswith("screened "))))
