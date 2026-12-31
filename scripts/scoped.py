"""A parked request must retain authentication, plugin state and loader ownership."""
import hashlib
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
import https_fixture

mode = sys.argv[2] if len(sys.argv) > 2 else "http"
context = None


def connect():
    if context:
        return http.client.HTTPSConnection("127.0.0.1", port, timeout=4, context=context)
    return http.client.HTTPConnection("127.0.0.1", port, timeout=4)


def send(viewer, query, extensions=None, accept="application/json", variables=None):
    conn = connect()
    headers = {"Content-Type": "application/json", "Accept": accept, "Origin": "https://app.example"}
    if viewer:
        headers["X-Viewer"] = viewer
    body = query if isinstance(query, list) else ({"query": query} if query else {})
    if extensions:
        body["extensions"] = extensions
    if variables is not None:
        body["variables"] = variables
    conn.request("POST", "/graphql", json.dumps(body), headers)
    return conn


def read(conn, status=200):
    with conn.getresponse() as reply:
        body = reply.read()
        assert reply.status == status, (reply.status, body)
        assert reply.getheader("X-Scoped") == "yes"
        assert reply.getheader("X-Site") == "shared"
        assert reply.getheader("Access-Control-Allow-Origin") == "https://app.example"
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
tmp = tempfile.TemporaryDirectory()
cmd = [sys.argv[1], str(port), mode]
if mode == "tls":
    cert, key = https_fixture.identity(tmp.name)
    context = https_fixture.client(cert)
    cmd.extend([cert, key])
proc = subprocess.Popen(cmd, env=dict(os.environ, BLOOD_THREADS="4"))
try:
    deadline = time.monotonic() + 4
    while True:
        try:
            expect("0/0/0/0/0")
            break
        except ConnectionRefusedError:
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(.01)
    scalar = 'query Echo($d:Date!){day(value:$d)}'
    for day, status in [('2024-02-29',200),('2025-02-29',400),('2026-01-01',200)]:
        result = read(send('reader',scalar,variables={'d':day}),status)
        if status == 200:
            assert result == {'data':{'day':day}}, result
        else:
            assert result['errors'] and 'data' not in result, result
    if context:
        # An incomplete handshake must not prevent another client from connecting.
        with socket.create_connection(("127.0.0.1", port), timeout=2) as stalled:
            with closing(connect()) as client:
                client.connect()
                assert client.sock.version() == "TLSv1.3"
                assert client.sock.selected_alpn_protocol() == "http/1.1"
                connection = client.sock
                for viewer in ("first", "second"):
                    client.request("POST", "/graphql", '{"query":"{echo(value:\\"tls\\")}"}',
                                   {"Content-Type":"application/json", "X-Viewer":viewer})
                    assert json.load(client.getresponse()) == {"data":{"echo":viewer+":tls"}}
                    assert client.sock is connection
            assert stalled.recv(1) == b"", "incomplete handshake survived its deadline"
        with socket.create_connection(("127.0.0.1", port), timeout=2) as plain:
            plain.sendall(b"GET /graphql?query=%7Bstats%7D HTTP/1.1\r\nHost: localhost\r\n\r\n")
            try:
                assert not plain.recv(128).startswith(b"HTTP/")
            except ConnectionResetError:
                pass
    for origin in ("https://app.example", "https://other.example"):
        conn = connect()
        conn.request("OPTIONS", "/graphql", headers={"Origin":origin, "Access-Control-Request-Method":"POST"})
        with conn.getresponse() as response:
            assert response.getheader("X-Scoped") == "yes"
            if origin == "https://app.example":
                assert response.status == 204 and response.read() == b""
                assert response.getheader("Access-Control-Allow-Origin") == origin
                assert response.getheader("Access-Control-Allow-Credentials") == "true"
            else:
                assert response.getheader("Access-Control-Allow-Origin") is None
        conn.close()
    for viewer, value in (("first", "a"), ("second", "b")):
        echo = "query($v:String!){echo(value:$v)}"
        assert read(send(viewer, echo, variables={"v":value})) == {"data":{"echo":viewer+":"+value}}
    read(send("second", echo, variables={"v":None}), 400)
    operations = [{"query":echo,"variables":{"v":"one"}}, {"query":echo,"variables":{"v":None}},
                  {"query":echo,"variables":{"v":"two"}}]
    read(send(None, operations), 401)
    read(send("reader", operations * 2), 413)
    batch = read(send("reader", operations), 400)
    assert batch[0] == {"data":{"echo":"reader:one"}} and "errors" in batch[1] and batch[2] == {"data":{"echo":"reader:two"}}
    # A failed registration must never overwrite a previous operation's APQ text.
    def persisted(text):
        return {"persistedQuery":{"version":1,"sha256Hash":hashlib.sha256(text.encode()).hexdigest()}}
    registration = {"query":echo,"extensions":persisted(echo),"variables":{"v":"one"}}
    lookup = {"extensions":persisted(echo),"variables":{"v":"two"}}
    invalid = {"query":"{missing}","extensions":persisted("{missing}")}
    registered, failed, found, absent = read(send("reader", [registration,invalid,lookup,{"extensions":invalid["extensions"]}]), 400)
    assert registered == batch[0] and "errors" in failed and found == batch[2]
    assert absent["errors"][0]["extensions"]["code"] == "PERSISTED_QUERY_NOT_FOUND"
    read(send(None, "{notices}"), 401)
    notices = send("subscriber", [{"query":"{stats}"}, {"query":"{notices}"}, {"query":"{stats}"}])
    for _ in range(50):
        if read(send("publisher", "mutation{finishNotices}"))["data"]["finishNotices"]:
            break
    assert read(notices) == [{"data":{"stats":"0/0/0/0/0"}}, {"data":{"notices":["subscriber"]}}, {"data":{"stats":"0/0/0/0/0"}}]
    query = "{posts{author title copy:author}}"
    ext = {"persistedQuery":{"version":1, "sha256Hash":hashlib.sha256(query.encode()).hexdigest()}}
    read(send(None, "mutation{edit{id}}"), 401)
    read(send("fast", "mutation{edit{id}}", accept="text/plain"), 406)
    discovery = "{__schema{queryType{name}}}"
    assert read(send("admin", discovery))["data"]["__schema"]["queryType"]["name"] == "Query"
    read(send("fast", discovery), 400)
    assert read(send("fast", None, ext))["errors"][0]["extensions"]["code"] == "PERSISTED_QUERY_NOT_FOUND"
    slow = send("slow", query, ext)
    expect("2/1/0/4/0")
    with closing(connect()) as client:
        client.connect()
        connection = client.sock
        for path, status, body in [("/health", 200, b"ok"), ("/posts/42", 200, b"post 42"), ("/report", 200, b"report"),
                                   ("/graphql/missing", 404, None), ("/posts", 404, None)]:
            client.request("GET", path, headers={"Origin": "https://app.example"})
            with client.getresponse() as response:
                actual = response.read()
                assert response.status == status and (body is None or actual == body), (path, response.status, actual)
                assert response.getheader("X-Scoped") is None
                assert response.getheader("X-Site") == "shared"
                assert response.getheader("Access-Control-Allow-Origin") is None
        client.request("PUT", "/graphql")
        with client.getresponse() as reply:
            assert reply.status == 200 and reply.read() == b"updated"
            assert reply.getheader("X-Scoped") is None
        client.request("DELETE", "/graphql", headers={"Origin":"https://app.example"})
        with client.getresponse() as reply:
            reply.read()
            assert reply.status == 405 and reply.getheader("X-Scoped") == "yes"
            assert set(reply.getheader("Allow").split(", ")) == {"GET","POST","PUT","OPTIONS"}
        client.request("POST", "/graphql", '{"query":"{stats}"}',
                       {"Content-Type":"application/json", "X-Viewer":"observer"})
        assert json.load(client.getresponse()) == {"data":{"stats":"2/1/0/4/0"}}
        assert client.sock is connection
    assert read(send("fast", query, ext)) == {"data":{"posts":[{"author":"fast","title":"title-fast","copy":"fast"}]*2}}
    assert read(send("other", None, ext))["data"]["posts"][0]["author"] == "other"
    expect("6/5/0/12/0")
    dropped = send("slow", [{"query":"{posts{author}}"}, {"query":"mutation{edit{id}}"}])
    expect("7/5/0/14/0")
    dropped.close()
    expect("7/5/1/14/0")
    expired, after = read(send("expires", [{"query":"{posts{author}}"}, {"query":"{stats}"}]))
    assert expired["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", expired
    assert after == {"data":{"stats":"8/5/2/16/0"}}
    expect("8/5/2/16/0")
    writes = send("slow", [{"query":"mutation{a:edit{author} b:edit{author}}"}, {"query":"{stats}"}])
    expect("9/5/2/17/1")
    assert read(send("fast", "mutation{release}"))["data"]["release"]
    edited, stats = read(writes)
    assert edited == {"data":{"a":{"author":"slow"},"b":{"author":"slow"}}}
    assert stats["data"]["stats"].endswith("/2")
    row = read(slow)["data"]["posts"][0]
    assert list(row) == ["author","title","copy"] and row == {"author":"slow","title":"title-slow","copy":"slow"}
    expect("10/8/2/18/2")
    denied = read(send("denied", "{posts{author}}"))
    assert [e["extensions"] for e in denied["errors"]] == [{"code":"FORBIDDEN","retryable":False}]*2
    expect("10/8/2/20/2")
    error = read(send("error", "{posts{a:author}}"))
    assert [e["path"] for e in error["errors"]] == [["posts",0,"a"],["posts",1,"a"]]
    assert [e["extensions"] for e in error["errors"]] == [{"code":"INTERNAL_SERVER_ERROR"}]*2
    assert "private" not in str(error)
    limited = read(send("limited", "{posts{author}}"))
    assert limited["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", limited
    expect("11/9/2/23/2")
    assert read(send("legacy", "{posts{author}}"))["data"]["posts"][0]["author"] == "legacy"
    held = send("held", "{posts{author}}")
    expect("13/10/2/27/2")
    # One stalled read and one incomplete HTTP request share the 500 ms drain.
    with closing(connect()) as partial:
        partial.connect()
        incomplete = partial.sock
        incomplete.sendall(b"POST /graphql HTTP/1.1\r\nHost: localhost\r\nContent-Length: 50\r\n\r\n{")
        start = time.monotonic()
        assert read(send("fast", "mutation{shutdown}"))["data"]["shutdown"]
        with send("fast", "mutation{edit{id}}").getresponse() as reply:
            assert reply.status == 503
        assert proc.wait(timeout=3) == 0
        elapsed = time.monotonic() - start
        assert .45 <= elapsed < .85, ("expected a single drain deadline", elapsed)
    held.close()
    print(f"Scoped reactor ({mode}): HTTP batches, CORS, identities, cached plans, APQ, masking, deduplication, cancellation, budgets, mutation barriers, tracing and shutdown passed")
finally:
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=4)
    tmp.cleanup()
