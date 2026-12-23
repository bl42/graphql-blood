"""Verify all four caller graphs using the same inspected service chain."""
from pathlib import Path
import re
import subprocess

base = Path(__file__).resolve().parent
text = (base / "forum/cancel_tests.blood").read_text()
roots = ["forum:forum." + name for name in re.findall(r'^test "([^"]+)"', text, re.M)]
assert len(roots) == 4
for flag, name in [("--graph", "tests.symbols"), ("--audit", "tests.screen")]:
    with (base / name).open("w") as out:
        subprocess.run([base.parent / "gate/inspect", ".blood/store-main", flag, *roots],
                       cwd=base, stdout=out, check=True)
rows = (base / "tests.screen").read_text().splitlines()
assert rows.count("groups=1 refused=0") == len(roots)
plans = {row for row in rows if row.startswith("screened ")}
assert len(plans) == 1 and "Blog.Compiled.execute" in next(iter(plans))
print("\n".join(roots))
print("specializations:", len(plans))
