"""Collect verified symbols for the application test roots that reach a source."""
from pathlib import Path
import re,subprocess

base=Path(__file__).resolve().parent
fixture=(base/"graphql/fields_tests.blood").read_text()
tests=re.findall(r'^test "([^"]+)" \{(.*?)^\}',fixture,re.M|re.S)
roots=["graphql:graphql."+name for name,body in tests if "Writers.Live" in body]
assert len(roots)==7
for flag,name in [("--graph","tests.symbols"),("--audit","tests.screen")]:
    with (base/name).open("w") as out:
        subprocess.run([base.parent/"gate/inspect",".blood/store-main",flag,*roots],cwd=base,stdout=out,check=True)
rows=(base/"tests.screen").read_text().splitlines()
assert sum(r.startswith("groups=") and r.endswith("refused=0") for r in rows)==len(roots)
assert all("Feed.Compiled.execute" in r for r in rows if r.startswith("screened "))
print("\n".join(roots))
print("specializations:",len(set(r for r in rows if r.startswith("screened "))))
