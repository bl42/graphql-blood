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
    stream = send("{live}")
    deadline = time.monotonic() + 3
    while not receive(send("{waiting}"))["data"]["waiting"]:
        assert time.monotonic() < deadline
    assert receive(send("mutation{publish}")) == {"data":{"publish":True}}
    assert receive(stream) == {"data":{"live":[10,20]}}
    print("One-thread reactor: partial list resumed by an independent mutation")
    custom = send("{rows(id:1){label read copy:label}}")
    counts("1/1/2/0/0")
    other = receive(send("{rows(id:2){label read copy:label}}"))
    assert other == {"data":{"rows":[{"label":"label-2","read":"key-2","copy":"label-2"}]*2}}, other
    counts("2/2/4/2/0")
    custom.close()
    counts("2/2/4/2/2")
    custom = send("{rows(id:1){label read copy:label}}")
    counts("3/3/6/2/2")
    pending = send("{rows(id:1){id name read again:name}}")
    counts("4/4/8/2/2")
    fast = receive(send("{rows(id:2){id name read again:name}}", "GET", **preflight))
    assert fast == {"data":{"rows":[{"id":2,"name":"key-2","read":"key-2","again":"key-2"}]*2}}, fast
    # Disconnect before the next selection dispatches its gathered keys.
    abandoned = send("{rows(id:3){read name}}")
    counts("6/5/12/4/2")
    abandoned.close()
    counts("6/5/12/4/4")
    writes = send("mutation{first:write(id:1){read} second:write(id:2){read}}")
    counts("7/5/13/4/4")
    assert receive(send("mutation{allow}")) == {"data":{"allow":True}}
    slow = receive(pending)
    resumed = receive(custom)
    assert resumed == {"data":{"rows":[{"label":"label-1","read":"key-1","copy":"label-1"}]*2}}, resumed
    assert slow == {"data":{"rows":[{"id":1,"name":"key-1","read":"key-1","again":"key-1"}]*2}}, slow
    assert list(slow["data"]["rows"][0]) == ["id","name","read","again"]
    assert receive(writes) == {"data":{"first":{"read":"key-1"},"second":{"read":"key-2"}}}
    counts("8/5/14/10/4")
    result = receive(send("{rows(id:-1){bad:read id}}"))
    assert [e["path"] for e in result["errors"]] == [["rows",0,"bad"],["rows",1,"bad"]], result
    assert result["data"]["rows"] == [{"bad":None,"id":-1}]*2
    assert receive(send("{rows(id:0){read}}"))["data"]["rows"] == [{"read":None}]*2
    counts("10/5/18/12/4")
    print("Typed exchange: overlap, loader isolation, cancellation, ordering, mutation barriers and HTTP checks passed")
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
    expired = receive(send("{live}"))
    assert expired["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", expired
    assert receive(send("mutation{publish}")) == {"data":{"publish":False}}
    expired = receive(send("{rows(id:1){read}}"))
    assert expired["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", expired
    counts("1/0/2/0/2")
    limited = receive(send("{rows(id:3){a:read b:read}}"))
    assert limited["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED", limited
    counts("2/0/4/0/4")
    print("Typed exchange with limits: suspended deadline and call limits cancel each unfinished read once")
finally:
    proc.terminate()
    proc.wait(timeout=3)
