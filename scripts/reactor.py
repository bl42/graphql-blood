"""One typed listener: a second request must be able to unlock the first."""
import http.client
import json
import os
import socket
import subprocess
import sys
import time
import urllib.parse


def send(query, method="POST", **headers):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    if method == "GET":
        conn.request(method, "/graphql?" + urllib.parse.urlencode({"query": query}), headers=headers)
    else:
        conn.request(method, "/graphql", json.dumps({"query": query}),
                     {"Content-Type": "application/json", **headers})
    return conn


def receive(conn, status=200):
    with conn.getresponse() as reply:
        body = reply.read()
        assert reply.status == status, (reply.status, body)
    conn.close()
    return json.loads(body)


def counts(expected):
    until = time.monotonic() + 3
    while True:
        actual = receive(send("{counts}"))["data"]["counts"]
        if actual == expected:
            return
        assert time.monotonic() < until, (expected, actual)


with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
proc = subprocess.Popen([sys.argv[1], str(port)], env={**os.environ, "BLOOD_THREADS": "1"})
try:
    deadline = time.monotonic() + 4
    while True:
        try:
            counts("0/0/0/0/0")
            break
        except ConnectionRefusedError:
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(.01)
    preflight = {"Apollo-Require-Preflight": "true"}
    receive(send("mutation{allow}", "GET", **preflight), 405)
    receive(send("{counts}", "GET"), 400)
    receive(send("mutation{allow}", Accept="text/plain"), 406)
    receive(send("{unknown}"), 400)
    pending = send("{rows(id:1){id name read again:name}}")
    counts("1/1/2/0/0")
    fast = receive(send("{rows(id:2){id name read again:name}}", "GET", **preflight))
    assert fast == {"data":{"rows":[{"id":2,"name":"key-2","read":"key-2","again":"key-2"}]*2}}, fast
    abandoned = send("{rows(id:3){read}}")
    counts("3/2/6/2/0")
    abandoned.close()
    counts("3/2/6/2/2")
    writes = send("mutation{first:write(id:1){read} second:write(id:2){read}}")
    counts("4/2/7/2/2")
    assert receive(send("mutation{allow}")) == {"data":{"allow":True}}
    slow = receive(pending)
    assert slow == {"data":{"rows":[{"id":1,"name":"key-1","read":"key-1","again":"key-1"}]*2}}, slow
    assert list(slow["data"]["rows"][0]) == ["id","name","read","again"]
    assert receive(writes) == {"data":{"first":{"read":"key-1"},"second":{"read":"key-2"}}}
    counts("5/2/8/6/2")
    result = receive(send("{rows(id:-1){bad:read id}}"))
    assert [e["path"] for e in result["errors"]] == [["rows",0,"bad"],["rows",1,"bad"]], result
    assert result["data"]["rows"] == [{"bad":None,"id":-1}]*2
    assert receive(send("{rows(id:0){read}}"))["data"]["rows"] == [{"read":None}]*2
    counts("7/2/12/8/2")
    print("Typed serve: overlap, loader isolation, cancellation, ordering, mutation barriers and HTTP checks passed")
finally:
    proc.terminate()
    proc.wait(timeout=3)

with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
proc = subprocess.Popen([sys.argv[1], str(port), "limited"], env={**os.environ, "BLOOD_THREADS": "1"})
try:
    deadline = time.monotonic() + 4
    while True:
        try:
            counts("0/0/0/0/0")
            break
        except ConnectionRefusedError:
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(.01)
    expired = receive(send("{rows(id:1){read}}"))
    assert expired["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", expired
    counts("1/0/2/0/2")
    limited = receive(send("{rows(id:3){a:read b:read}}"))
    assert limited["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", limited
    counts("2/0/4/0/4")
    print("Typed serve_on: suspended deadline and call limits cancel each unfinished read once")
finally:
    proc.terminate()
    proc.wait(timeout=3)
