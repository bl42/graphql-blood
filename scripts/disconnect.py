"""Disconnect after a resolver starts, then use another request as a completion barrier."""
import http.client
import json
from pathlib import Path
import select
import socket
import subprocess
import sys

from configured import port, ready


def wire(query, *, close=False):
    body = json.dumps({"query": query}).encode()
    return (b"POST /graphql HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
            + (b"Connection: close\r\n" if close else b"")
            + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)


def exercise(binary, mode):
    number = port()
    proc = subprocess.Popen([binary, str(number), mode], stderr=subprocess.PIPE, bufsize=0)

    def line():
        assert select.select([proc.stderr], [], [], 4)[0], "resolver did not run"
        return proc.stderr.readline().strip()

    try:
        ready(proc, number)
        queries = mode in ("queries", "both")
        mutations = mode in ("mutations", "both")
        for query, grouped, effects, cancel in [
            ("{slow later}", False, [b"later"], queries),
            ("mutation {write commit}", False, [b"commit"], mutations),
            ("{items(slowAt:0){checked} later}", True, [b"later"], queries),
            ("{items(slowAt:9){loaded} later}", True, [b"flush", b"later"], queries),
            ("mutation {change{checked} commit}", True, [b"commit"], mutations),
        ]:
            with socket.create_connection(("127.0.0.1", number), timeout=4) as client:
                client.sendall(wire(query))
                assert line() == b"started"
            assert line() == b"finished"
            if grouped:
                assert line() == b"group finished"
            conn = http.client.HTTPConnection("127.0.0.1", number, timeout=4)
            conn.request("POST", "/graphql", '{"query":"{hello}"}', {"Content-Type": "application/json"})
            assert json.loads(conn.getresponse().read()) == {"data": {"hello": "world"}}
            conn.close()
            if not cancel:
                for effect in effects:
                    assert line() == effect
            assert not select.select([proc.stderr], [], [], 0)[0], (mode, query, line())

        # A queued request makes the socket readable without disconnecting.
        with socket.create_connection(("127.0.0.1", number), timeout=4) as client:
            client.sendall(wire("{slow later}"))
            assert line() == b"started"
            client.sendall(wire("{hello}"))
            assert line() == b"finished" and line() == b"later"
            data = b""
            while b'"hello":"world"' not in data:
                chunk = client.recv(8192)
                assert chunk
                data += chunk
            assert b'"later":true' in data and data.count(b"HTTP/1.1 200") == 2

        # A healthy check after the first resolver must not hide a later disconnect.
        # Reuse this socket across two requests, then force the next client to run
        # long enough to check its own connection too.
        if mode in ("queries", "both"):
            with socket.create_connection(("127.0.0.1", number), timeout=4) as client:
                client.sendall(wire("{slow later}") + wire("{slow second:slow later}"))
                assert line() == b"started" and line() == b"finished" and line() == b"later"
                assert line() == b"started" and line() == b"finished" and line() == b"started"
            assert line() == b"finished"
        # Connection: close asks for a final response before closing the socket.
        with socket.create_connection(("127.0.0.1", number), timeout=4) as client:
            client.sendall(wire("{slow later}", close=True))
            assert line() == b"started" and line() == b"finished" and line() == b"later"
            with client.makefile("rb") as response:
                assert response.read().endswith(b'{"data":{"slow":true,"later":true}}')
        print(f"{mode}: query, mutation, groups, batches, fresh connection, pipeline and Connection: close passed")
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def timeout(binary):
    number = port()
    proc = subprocess.Popen([binary, str(number), "timeout"], stderr=subprocess.PIPE)
    conn = http.client.HTTPConnection("127.0.0.1", number, timeout=4)
    cases = [
        ("{slow later}", ["slow"]),
        ("{slow}", ["slow"]),
        ("mutation {write commit}", ["write"]),
        ("mutation {change{checked} commit}", ["change", 19, "checked"]),
        ("{items(slowAt:0){checked} later}", ["items", 19, "checked"]),
        ("{items(slowAt:9){loaded} later}", ["items", 19, "loaded"]),
    ]
    try:
        ready(proc, number)
        for query, path in [*cases, ("{hello}", None)]:
            conn.request("POST", "/graphql", json.dumps({"query": query}), {"Content-Type": "application/json"})
            response = conn.getresponse()
            assert response.status == 200
            result = json.loads(response.read())
            if path is None:
                assert result == {"data": {"hello": "world"}}
            else:
                assert result["data"] is None
                assert result["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED"
                assert result["errors"][0]["path"] == path, result
    finally:
        conn.close()
        proc.terminate()
        _, log = proc.communicate(timeout=5)
    # Each group finishes, but no follow-up field, mutation or bulk read starts.
    call = [b"started", b"finished"]
    assert log.splitlines() == call * 3 + (call + [b"group finished"]) * 3, log
    print("timeout: groups shared a deadline, later fields, writes and reads stopped")


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve()
    for mode in ["queries", "mutations", "both", "off", "empty"]:
        exercise(binary, mode)
    timeout(binary)
