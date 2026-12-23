"""Screen each identity test through its actual installed services."""
from pathlib import Path
import re
import subprocess

base = Path(__file__).resolve().parent
text = "\n".join(f.read_text() for f in sorted((base / "people").glob("*_tests.blood")))
roots = ["people:people." + name for name in re.findall(r'^test "([^"]+)"', text, re.M)]
assert len(roots) == (5 if base.name == "sources-installed" else 4)
for flag, name in [("--graph", "tests.symbols"), ("--audit", "tests.screen")]:
    with (base / name).open("w") as out:
        subprocess.run([base.parent / "gate/inspect", ".blood/store-main", flag, *roots],
                       cwd=base, stdout=out, check=True)
rows = (base / "tests.screen").read_text().splitlines()
assert rows.count("groups=1 refused=0") == len(roots)
print("\n".join(roots))
print("specializations:", len(set(row for row in rows if row.startswith("screened "))))
