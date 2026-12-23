"""Control: merge the same classes of Blood shards as the grouped benchmark."""
from pathlib import Path
import re
import shlex
import subprocess

root = Path.cwd() / "deferred-ir"
manifest = (root / "MANIFEST.txt").read_text().splitlines()
other = (root.parent.parent / "owner-cost/cost-ir/MANIFEST.txt").read_text().splitlines()
if manifest[:6] != other[:6]:
    raise SystemExit("The target, compiler or flags differ across variants")
flags = shlex.split(next(r.removeprefix("cflags: ") for r in manifest if r.startswith("cflags: ")))
pattern = re.compile(rb"^define .*@(?:blood\$(?:timing|dataloader)_|qfnthunk_)", re.M)
modules = [m for m in sorted(root.glob("[0-9]*.ll")) if pattern.search(m.read_bytes())]
if not modules:
    raise SystemExit("No benchmark modules")
objects = [obj for obj in sorted((root / ".obj").glob("*.o")) if root / obj.stem not in modules]
if not objects or not all((root / ".obj" / (m.name + ".o")).is_file() for m in modules):
    raise SystemExit("First build deferred-ir/bootstrap.sh")
print(f"Matching target and flags; combining {len(modules)} modules, retaining {len(objects)} objects")
subprocess.run(["llvm-link", *modules, "-o", "merged.bc"], cwd=root, check=True)
subprocess.run(["opt", "-passes=verify", "-disable-output", "merged.bc"], cwd=root, check=True)
subprocess.run(["clang", "-c", *flags, "-Wno-unused-command-line-argument", "merged.bc", "-o", "merged.o"],
               cwd=root, check=True)
subprocess.run(["clang", "-o", "aligned", *objects, "merged.o", "-lm"], cwd=root, check=True)
