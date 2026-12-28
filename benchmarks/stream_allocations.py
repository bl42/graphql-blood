"""Measure the first and second SSE pulls on the listener thread in disposable builds."""
import argparse
import csv
import http.client
import io
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BASE = "a74e58d3a7beb229db4288288a45fbe32f64ab5d"
PORT = int(os.getenv("PORT", "4520"))


def build(work, version, compiler):
    paths = ["graphql", "dataloader", "examples", "plugins", "workspace.blood", "package.lock"]
    if version == "base":
        archive = sp.check_output(["git", "archive", BASE, *paths], cwd=ROOT)
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(work, filter="data")
    else:
        for name in paths:
            src = ROOT / name
            if src.is_dir():
                shutil.copytree(src, work / name)
            else:
                shutil.copy2(src, work)
    # Snapshot before next_mail and after framing. Append the counters only
    # after both snapshots, so formatting them cannot influence either pull.
    path = work / "graphql/sse.blood"
    source = path.read_text()
    for marker, replacement in [
        ("priv struct StreamClient {", "priv struct StreamClient { first_allocs:u64=0, first_bytes:u64=0,"),
        ("    let mail = next_mail(mut client.op)", """    let a = std.perf.heap_allocs()
    let b = std.perf.heap_bytes()
    let first = client.first
    let mail = next_mail(mut client.op)"""),
        ("    if mail.done {", r"""    if !mail.done {
        let allocs = std.perf.heap_allocs() - a
        let bytes = std.perf.heap_bytes() - b
        if first {
            client.first_allocs = allocs
            client.first_bytes = bytes
        } else {
            out.push_str(": ${client.first_allocs},${client.first_bytes},$allocs,$bytes\n\n")
        }
    }
    if mail.done {"""),
    ]:
        if source.count(marker) != 1:
            raise ValueError(f"update allocation probe for {marker}")
        source = source.replace(marker, replacement)
    path.write_text(source)
    sp.run([compiler, "pkg", "fetch"], cwd=work, stdout=sys.stderr, check=True)
    sp.run([compiler, "build", "realtime.main", "--release", "-o", "listener"],
           cwd=work, stdout=sys.stderr, check=True)


def request():
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    try:
        conn.request("POST", "/graphql", '{"query":"subscription{n:count}"}',
                     {"Authorization": "Bearer test", "Content-Type": "application/json", "Accept": "text/event-stream"})
        reply = conn.getresponse()
        parts = reply.read().decode().strip().split("\n\n")
        if (reply.status != 200 or len(parts) != 4 or not parts[2].startswith(": ")
                or parts[:2] != ['event: next\ndata: {"data":{"n":1}}', 'event: next\ndata: {"data":{"n":2}}']
                or parts[3] != "event: complete\ndata:"):
            raise ValueError(parts)
        return list(map(int, parts[2][2:].split(",")))
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-blood", type=Path, required=True, help="Blood 0.0.23 executable for v0.1.0")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["version", "request", "first_allocs", "first_bytes", "second_allocs", "second_bytes"])
    for version, compiler in (("base", args.base_blood.resolve()), ("candidate", "blood")):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            build(work, version, compiler)
            server = sp.Popen([work / "listener", str(PORT)], env=dict(os.environ, BLOOD_THREADS="16"))
            try:
                for _ in range(150):
                    try:
                        request()
                        break
                    except ConnectionRefusedError:
                        if server.poll() is not None:
                            raise
                        time.sleep(0.02)
                else:
                    raise TimeoutError("listener startup")
                for i in range(1, 33):
                    writer.writerow([version, i, *request()])
            finally:
                server.terminate()
                server.wait(timeout=5)


if __name__ == "__main__":
    main()
