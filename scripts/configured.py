"""Run the configured example over loopback, optionally with a disposable Redis."""
import argparse
from contextlib import contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ready(process, number):
    deadline = time.monotonic() + 5
    while process.poll() is None and time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", number), timeout=1):
                return
        except ConnectionRefusedError:
            time.sleep(0.01)
    raise RuntimeError(f"listener on {number} failed to start")


@contextmanager
def redis(enabled):
    if not enabled:
        yield None
        return
    number = port()
    with tempfile.TemporaryDirectory() as directory:
        proc = subprocess.Popen(["redis-server", "--bind", "127.0.0.1", "--port", str(number),
                                 "--save", "", "--appendonly", "no", "--dir", directory],
                                stdout=subprocess.DEVNULL)
        try:
            ready(proc, number)
            yield number
        finally:
            proc.terminate()
            proc.wait(timeout=5)


def redis_command(number, *args):
    return subprocess.check_output(
        ["redis-cli", "-h", "127.0.0.1", "-p", str(number), "--raw", *args],
        text=True, timeout=3).strip()


def apq_client(number):
    clients = [dict(field.split("=", 1) for field in row.split())
               for row in redis_command(number, "CLIENT", "LIST").splitlines()]
    ids = [client["id"] for client in clients if client["name"] == "apq-test"]
    assert len(ids) == 1, f"expected one live APQ connection, found {ids}"
    return ids[0]


def bind_failure(binary):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        env = os.environ.copy()
        env.pop("GRAPHQL_REDIS_URL", None)
        result = subprocess.run([binary, str(sock.getsockname()[1]), "500"], env=env,
                                capture_output=True, text=True, timeout=10)
        assert result.returncode != 0
        assert result.stderr.splitlines()[:2] == ["graphql starting", "graphql stopped"], result.stderr


def exercise(binary, backend, restarted):
    number = port()
    env = os.environ.copy()
    env.pop("GRAPHQL_REDIS_URL", None)
    if backend:
        env["GRAPHQL_REDIS_URL"] = f"redis://127.0.0.1:{backend}?client_name=apq-test"
    proc = subprocess.Popen([binary, str(number), "1500"], env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    conn = http.client.HTTPConnection("127.0.0.1", number, timeout=4)
    origin = "https://app.example"
    query = "query Hi($who:String!){hello(name:$who)}"
    digest = hashlib.sha256(query.encode()).hexdigest()
    extension = {"persistedQuery": {"version": 1, "sha256Hash": digest}}
    statuses = []

    def post(status, **params):
        conn.request("POST", "/graphql", json.dumps(params),
                     {"Content-Type": "application/json", "Origin": origin})
        reply = conn.getresponse()
        body = json.loads(reply.read())
        assert reply.status == status, (reply.status, body)
        assert reply.getheader("Access-Control-Allow-Origin") == origin
        assert reply.getheader("Cache-Control") == "no-store"
        statuses.append(status)
        return body

    try:
        ready(proc, number)
        conn.request("OPTIONS", "/graphql", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
        preflight = conn.getresponse()
        assert preflight.status == 204 and preflight.read() == b""
        assert preflight.getheader("Access-Control-Allow-Credentials") == "true"
        assert post(400, query="{__schema{types{name}}}")["errors"][0]["extensions"]["code"] == "GRAPHQL_VALIDATION_FAILED"
        if not restarted:
            miss = post(200, extensions=extension)
            assert miss["errors"][0]["extensions"]["code"] == "PERSISTED_QUERY_NOT_FOUND"
            if backend:
                first = apq_client(backend)
            assert post(200, query=query, extensions=extension, variables={"who": "first"}) == {"data": {"hello": "Hello, first!"}}
        assert post(200, extensions=extension, variables={"who": "private-value"}) == {"data": {"hello": "Hello, private-value!"}}
        if backend and not restarted:
            assert apq_client(backend) == first
            assert redis_command(backend, "CLIENT", "KILL", "ID", first) == "1"
            assert post(200, extensions=extension, variables={"who": "read"}) == {"data": {"hello": "Hello, read!"}}
            second = apq_client(backend)
            assert second != first
            key = f"demo:apq:{digest}"
            assert redis_command(backend, "DEL", key) == "1"
            # A Redis WRONGTYPE error is a miss on a still-usable connection.
            assert redis_command(backend, "LPUSH", key, "wrong-type") == "1"
            miss = post(200, extensions=extension)
            assert miss["errors"][0]["extensions"]["code"] == "PERSISTED_QUERY_NOT_FOUND"
            assert apq_client(backend) == second
            assert redis_command(backend, "CLIENT", "KILL", "ID", second) == "1"
            assert post(200, query=query, extensions=extension, variables={"who": "write"}) == {"data": {"hello": "Hello, write!"}}
            assert redis_command(backend, "GET", key) == query
            assert 0 < int(redis_command(backend, "TTL", key)) <= 300
            assert apq_client(backend) != second
            print("Redis reused one connection and recovered killed sockets on lookup and save")
        if backend and restarted:
            redis_command(backend, "SHUTDOWN", "NOSAVE")
            miss = post(200, extensions=extension)
            assert miss["errors"][0]["extensions"]["code"] == "PERSISTED_QUERY_NOT_FOUND"
            assert post(200, query=query, extensions=extension, variables={"who": "offline"}) == {"data": {"hello": "Hello, offline!"}}
            print("Unavailable Redis returned a miss and preserved the registration response")
        conn.close()
        out, err = proc.communicate(timeout=10)
        assert proc.returncode == 0, err
        assert f"graphql_requests_total {len(statuses)}\n" in out and "graphql_request_errors_total 1\n" in out
        assert err.count("graphql status=") == len(statuses)
        assert err.splitlines()[0] == "graphql starting" and err.splitlines()[-1] == "graphql stopped"
        assert all(value not in out + err for value in ("private-value", "$who", digest))
        spans = json.loads(out.splitlines()[-1])["resourceSpans"][0]["scopeSpans"][0]["spans"]
        assert len(spans) == len(statuses)
        assert all(span["name"] == "graphql.request" for span in spans)
        print(f"{len(statuses)} operations: CORS, validation, APQ, metrics, spans and clean shutdown passed")
    finally:
        conn.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--redis", action="store_true", help="requires redis-server and redis-cli on PATH")
    args = parser.parse_args()
    bind_failure(args.binary.resolve())
    with redis(args.redis) as backend:
        exercise(args.binary.resolve(), backend, False)
        if backend:
            exercise(args.binary.resolve(), backend, True)
            print("Redis retained the document across server restarts")
