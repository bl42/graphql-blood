"""A parked request must retain authentication, plugin state and loader ownership."""
import hashlib
import http.client
import json
import os
import socket
import subprocess
import sys
import time


def send(viewer, query, extensions=None, accept="application/json"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    headers = {"Content-Type": "application/json", "Accept": accept}
    if viewer:
        headers["X-Viewer"] = viewer
    body = {"query": query} if query else {}
    if extensions:
        body["extensions"] = extensions
    conn.request("POST", "/graphql", json.dumps(body), headers)
    return conn


def read(conn, status=200):
    with conn.getresponse() as reply:
        body = reply.read()
        assert reply.status == status, (reply.status, body)
        assert reply.getheader("X-Scoped") == "yes"
        assert reply.getheader("Cache-Control") == "no-store"
    conn.close()
    return json.loads(body)


def expect(stats):
    until = time.monotonic() + 2
    while (actual := read(send("observer", "{stats}"))["data"]["stats"]) != stats:
        assert time.monotonic() < until, (actual, stats)


with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
proc = subprocess.Popen([sys.argv[1], str(port)], env=dict(os.environ, BLOOD_THREADS="1"))
try:
    deadline = time.monotonic() + 4
    while True:
        try:
            expect("0/0/0/0/0")
            break
        except ConnectionRefusedError:
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(.01)
    query = "{posts{author title copy:author}}"
    ext = {"persistedQuery":{"version":1, "sha256Hash":hashlib.sha256(query.encode()).hexdigest()}}
    read(send(None, "mutation{edit{id}}"), 401)
    read(send("fast", "mutation{edit{id}}", accept="text/plain"), 406)
    read(send("fast", "{__schema{queryType{name}}}"), 400)
    assert read(send("fast", None, ext))["errors"][0]["extensions"]["code"] == "PERSISTED_QUERY_NOT_FOUND"
    slow = send("slow", query, ext)
    expect("2/1/0/4/0")
    assert read(send("fast", query, ext)) == {"data":{"posts":[{"author":"fast","title":"title-fast","copy":"fast"}]*2}}
    assert read(send("other", None, ext))["data"]["posts"][0]["author"] == "other"
    expect("6/5/0/12/0")
    dropped = send("slow", "{posts{author}}")
    expect("7/5/0/14/0")
    dropped.close()
    expect("7/5/1/14/0")
    expired = read(send("expires", "{posts{author}}"))
    assert expired["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", expired
    expect("8/5/2/16/0")
    writes = send("slow", "mutation{a:edit{author} b:edit{author}}")
    expect("9/5/2/17/1")
    assert read(send("fast", "mutation{release}"))["data"]["release"]
    assert read(writes) == {"data":{"a":{"author":"slow"},"b":{"author":"slow"}}}
    row = read(slow)["data"]["posts"][0]
    assert list(row) == ["author","title","copy"] and row == {"author":"slow","title":"title-slow","copy":"slow"}
    expect("10/8/2/18/2")
    denied = read(send("denied", "{posts{author}}"))
    assert [e["extensions"]["code"] for e in denied["errors"]] == ["FORBIDDEN"]*2
    expect("10/8/2/20/2")
    error = read(send("error", "{posts{a:author}}"))
    assert [e["path"] for e in error["errors"]] == [["posts",0,"a"],["posts",1,"a"]]
    assert "private" not in str(error)
    limited = read(send("limited", "{posts{author}}"))
    assert limited["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", limited
    expect("11/9/2/23/2")
    held = send("held", "{posts{author}}")
    expect("12/9/2/25/2")
    assert read(send("fast", "mutation{shutdown}"))["data"]["shutdown"]
    assert proc.wait(timeout=4) == 0
    held.close()
    print("Scoped reactor: identities, APQ, masking, deduplication, cancellation, budgets, mutation barriers, tracing and shutdown passed")
finally:
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=4)
