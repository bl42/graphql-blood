"""Verify configured workers over TCP, including concurrent APQ hits and disconnects."""
from configured import port, ready
from concurrent.futures import ThreadPoolExecutor
import hashlib, http.client, json, os, socket, subprocess, sys, time

number = port()
proc = subprocess.Popen([sys.argv[1], str(number)], stderr=subprocess.PIPE, text=True)
origin = "https://app.example"
query = "query Hi($name:String!){hello(name:$name)}"
ext = {"persistedQuery":{"version":1,"sha256Hash":hashlib.sha256(query.encode()).hexdigest()}}

def request(conn, status=200, **body):
    conn.request("POST", "/graphql", json.dumps(body), {"Content-Type":"application/json","Origin":origin})
    res = conn.getresponse()
    data = json.loads(res.read())
    assert res.status == status and res.getheader("Access-Control-Allow-Origin") == origin, data
    return data

def connection():
    return http.client.HTTPConnection("127.0.0.1", number, timeout=5)

def run(worker):
    c = connection()
    try:
        for i in range(n):
            name = f"{worker}-{i}"
            assert request(c, extensions=ext, variables={"name":name}) == {"data":{"hello":name}}
    finally:
        c.close()

try:
    ready(proc, number)
    c = connection()
    c.request("OPTIONS","/graphql", headers={"Origin":origin,"Access-Control-Request-Method":"POST"})
    pre = c.getresponse()
    assert pre.status == 204 and pre.read() == b"" and pre.getheader("Access-Control-Allow-Origin") == origin
    assert request(c,400,query="{__schema{types{name}}}")["errors"]
    assert request(c,extensions=ext)["errors"][0]["extensions"]["code"] == "PERSISTED_QUERY_NOT_FOUND"
    assert request(c,query=query,extensions=ext,variables={"name":"first"}) == {"data":{"hello":"first"}}
    with socket.create_connection(("127.0.0.1",number)) as client:
        body = b'{"query":"{wait mark}"}'
        client.sendall(b"POST /graphql HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s"%(len(body),body))
        for _ in range(100):
            if request(c,query="{started}")["data"]["started"]: break
            time.sleep(.005)
        else: raise AssertionError("worker never started")
    time.sleep(.22)
    assert request(c,query="{marked}") == {"data":{"marked":False}}
    n = int(os.getenv("TRIALS","100"))
    with ThreadPoolExecutor(8) as pool:
        start = time.perf_counter()
        list(pool.map(run, range(8)))
        print(f"{8*n} checked requests, {8*n/(time.perf_counter()-start):.0f} requests/s")
    assert request(c,query="mutation{stop}") == {"data":{"stop":True}}
    c.close()
    assert proc.wait(5) == 0
    assert proc.stderr.read().splitlines() == ["started","stopped"]
finally:
    proc.kill()
    proc.wait()
