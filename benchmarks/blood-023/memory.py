"""Compare pool lifetimes on Linux, independent of the GraphQL workspace."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile


def measure(folder, cpus):
    env = dict(os.environ, BLOOD_THREADS="2")
    for key in ("LSAN_OPTIONS", "ASAN_OPTIONS"):
        env.pop(key, None)
    sp.run(["blood", "--version"], cwd=folder, check=True)
    for name, flags in (("normal", []), ("sanitized", ["--asan"])):
        sp.run(["blood", "build", "probe.main", "--release", *flags, "-o", name],
               cwd=folder, env=env, check=True)
    pin = ["taskset", "-c", cpus]
    # One extra iteration after the last large checkpoint. The process may
    # already have exited when the final writes reach the parent.
    with sp.Popen([*pin, "./normal", "2000001"], cwd=folder, env=env,
                  stdout=sp.PIPE, text=True) as process:
        print("scopes,rss_kib,threads")
        for line in process.stdout:
            try:
                status = Path(f"/proc/{process.pid}/status").read_text()
            except FileNotFoundError:
                break
            fields = dict(row.split(":", 1) for row in status.splitlines())
            if "VmRSS" in fields:
                print(int(line), fields["VmRSS"].split()[0], int(fields["Threads"]), sep=",")
        if process.wait():
            raise RuntimeError("fork/join check failed")
    failed = False
    for count in (0, 1, 10000, 100000):
        result = sp.run([*pin, "./sanitized", str(count)], cwd=folder, env=env, stdout=sp.DEVNULL)
        print(f"ASan: {count} scopes, exit {result.returncode}", flush=True)
        failed |= result.returncode != 0
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpus", default="2,3")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = shutil.copytree(Path(__file__).with_name("probe"), Path(tmp) / "probe")
        raise SystemExit(measure(root, args.cpus))
