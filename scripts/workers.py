"""Check independent read overlap within one operation and across HTTP requests."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
import socket
import subprocess
import sys
import time

with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]


def request(query, status=200, method="POST", path="/graphql", media="application/json"):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        client.request(method, path, json.dumps({"query": query}) if method == "POST" else None,
                       {"Content-Type": media} if media else {})
        reply = client.getresponse()
        body = reply.read()
        assert reply.status == status, (reply.status, body)
        if status == 200:
            return json.loads(body)
    finally:
        client.close()


def read(i):
    assert request(f"{{read(id:{i})}}") == {"data": {"read": f"item {i}"}}


server = subprocess.Popen([sys.argv[1], str(port)], env=dict(os.environ, BLOOD_THREADS="4"))
try:
    deadline = time.monotonic() + 10
    while True:
        try:
            assert request("{read(id:0)}") == {"data": {"read": "cached"}}
            break
        except ConnectionRefusedError:
            if server.poll() is not None or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)
    assert request("{a:read(id:1) b:read(id:2)}") == {"data": {"a": "item 1", "b": "item 2"}}
    with ThreadPoolExecutor(2) as clients:
        list(clients.map(read, range(1, 51)))
    request("", 400, "GET", "/graphql?query=%7Bread(id:0)%7D", "")
    request("", 405, "PUT")
    request("", 404, path="/other")
    request("", 415, media="text/plain")
    print("Worker HTTP overlap, request isolation and transport checks passed")
finally:
    server.terminate()
    server.wait(timeout=5)
