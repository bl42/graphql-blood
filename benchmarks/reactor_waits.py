"""Linux diagnostic: count epoll waits while idle and with a stalled HTTP or PostgreSQL source."""
import argparse
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time

import https_fixture


def trace(label, binary, args, env, exercise=None):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "waits"
        cmd = ["strace", "-f", "-o", path, "-e", "trace=epoll_wait,epoll_pwait,epoll_pwait2",
               binary, *args]
        proc = subprocess.Popen(cmd, env=env, start_new_session=True)
        try:
            if exercise:
                exercise()
            assert proc.wait(timeout=4) == 0
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        waits = [line for line in path.read_text().splitlines() if "epoll_" in line]
        assert waits, "expected a Linux epoll trace"
        print(f"{label}: {len(waits)} epoll calls including zero-time probes")


def stalled(backend, env, postgres, context=None):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]

    def send(query):
        if context:
            conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=3, context=context)
        else:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("POST", "/graphql", json.dumps({"query": query}),
                     {"Content-Type": "application/json", "X-Viewer": "operator"})
        return conn

    def response(conn):
        with conn.getresponse() as reply:
            assert reply.status == 200
            result = json.load(reply)
        conn.close()
        return result

    def exercise():
        until = time.monotonic() + 3
        while True:
            try:
                pending = send("{posts{author}}" if postgres else "{posts{title}}")
                break
            except ConnectionRefusedError:
                if time.monotonic() >= until:
                    raise
                time.sleep(0.01)
        with upstream.accept()[0] as peer:
            peer.settimeout(3)
            with peer.makefile("rb") as stream:
                if postgres:
                    size = int.from_bytes(stream.read(4), "big")
                    assert 8 <= size <= 4096
                    assert stream.read(size - 4).startswith(b"\x00\x03\x00\x00")
                else:
                    assert stream.readline().startswith(b"GET /titles?")
                    while (line := stream.readline()) != b"\r\n":
                        assert line
                if context:
                    assert response(send("{__typename}")) == {"data": {"__typename": "Query"}}
                result = response(pending)
                assert result["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", result
                assert stream.read(1) == b""
        assert response(send("mutation{shutdown}")) == {"data": {"shutdown": True}}

    with socket.socket() as upstream:
        upstream.bind(("127.0.0.1", 0))
        upstream.listen()
        upstream.settimeout(3)
        peer = str(upstream.getsockname()[1])
        label = "PostgreSQL startup" if postgres else "HTTP response"
        transport = "HTTPS" if context else "HTTP"
        trace(f"{transport}, {label}, 500 ms deadline", backend, ["batches", str(port)],
              dict(env, UPSTREAM=peer, BENCH_PORT=peer, BENCH_SECRET="unused"),
              exercise)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("configured", type=Path)
    parser.add_argument("backend", type=Path)
    args = parser.parse_args()
    env = {k: v for k, v in os.environ.items() if not k.startswith("BENCH_")}
    env["BLOOD_THREADS"] = "1"
    trace("1 s idle", args.configured.resolve(), ["0", "1000", "reactor"], env)
    for postgres in (False, True):
        stalled(args.backend.resolve(), env, postgres)
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = https_fixture.identity(tmp)
        secure = dict(env, BENCH_CERT=cert, BENCH_KEY=key)
        for postgres in (False, True):
            stalled(args.backend.resolve(), secure, postgres, https_fixture.client(cert))
