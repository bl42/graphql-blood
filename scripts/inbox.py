"""Run the inbox as a separate HTTP process against an isolated database."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess as sp
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from postgres import cluster, free_port


def execute(token, query, status=200, **extra):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = {"query": query, **extra} if query else extra
    try:
        conn.request("POST", "/graphql", json.dumps(body), headers)
        with conn.getresponse() as response:
            result = json.load(response)
            assert response.status == status, (response.status, result)
            assert response.getheader("Cache-Control") == "no-store"
            return result
    finally:
        conn.close()


def check(sql, data, db_port):
    query = "{messages{subject sender copy:sender}}"
    extension = {"persistedQuery":{"version":1, "sha256Hash":hashlib.sha256(query.encode()).hexdigest()}}
    deadline = time.monotonic() + 4
    while True:
        try:
            execute(None, query, 401)
            break
        except ConnectionRefusedError:
            assert server.poll() is None and time.monotonic() < deadline
            time.sleep(.01)
    execute(secrets.token_hex(32), query, 401)
    execute(north, "{__schema{queryType{name}}}", 400)
    execute(north, "{messages{sender_id}}", 400)
    assert sql("SELECT count(*) FROM pg_stat_statements WHERE userid='reader'::regrole") == "0"

    def message(subject, sender):
        return {"subject":subject, "sender":sender, "copy":sender}

    a = [message("Schedule posted","Ada"), message("New venue",None), message("Welcome","Ada")]
    b = [message("Final results","Lin")]
    assert execute(north, query, extensions=extension) == {"data":{"messages":a}}
    assert execute(south, None, extensions=extension) == {"data":{"messages":b}}
    with ThreadPoolExecutor(4) as clients:
        keys = [north,south] * 12
        for key, result in zip(keys, clients.map(lambda token: execute(token, None, extensions=extension), keys)):
            assert result == {"data":{"messages":a if key == north else b}}, result
    reads = sql("""SELECT sum(calls) FILTER (WHERE query LIKE '%FROM inbox_messages%'),
                          sum(calls) FILTER (WHERE query LIKE '%JOIN inbox_senders%'),
                          sum(rows) FILTER (WHERE query LIKE '%JOIN inbox_senders%')
                   FROM pg_stat_statements WHERE userid='reader'::regrole""")
    assert reads == "26|26|39", reads
    pages = """query Page($before:Int) {
      latest:messages {cursor}
      older:messages(before:$before) {cursor subject sender}
      empty:messages(before:1) {cursor}
    }"""
    assert execute(north, pages, variables={"before":3}) == {"data":{
        "latest":[{"cursor":3},{"cursor":2},{"cursor":1}],
        "older":[{"cursor":2,"subject":"New venue","sender":None},
                 {"cursor":1,"subject":"Welcome","sender":"Ada"}], "empty":[]}}
    assert execute(south, pages, variables={"before":1}) == {"data":{
        "latest":[{"cursor":1}],"older":[],"empty":[]}}
    assert execute(north, "{messages(before:0){cursor}}")["errors"][0]["extensions"]["code"] == "BAD_USER_INPUT"
    assert sql("""SELECT sum(calls) FROM pg_stat_statements
                  WHERE userid='reader'::regrole AND query LIKE '%FROM inbox_messages%'""") == "28"
    mutation = "mutation($n:Int!){a:setPageSize(size:2) b:setPageSize(size:$n)}"
    execute(None, mutation, 401, variables={"n":1})
    assert execute(north, mutation, variables={"n":1}) == {"data":{"a":2,"b":1}}
    assert execute(north, "mutation{setPageSize(size:0)}")["errors"][0]["extensions"]["code"] == "BAD_USER_INPUT"
    assert execute(north, query) == {"data":{"messages":a[:1]}}
    assert execute(north, "{messages(before:3){cursor}}") == {"data":{"messages":[{"cursor":2}]}}
    assert execute(south, "{pageSize}") == {"data":{"pageSize":20}}
    # Hold one page read across a preference change and SIGTERM. Its sender
    # batch must still finish under the original mailbox and page size.
    with sp.Popen(["psql","-XqAt","-v","ON_ERROR_STOP=1","-h",data,"-p",db_port,"-U","admin","-d","postgres"],
                  stdin=sp.PIPE, stdout=sp.PIPE, text=True) as owner, ThreadPoolExecutor(1) as client:
        print("BEGIN; LOCK inbox_messages IN ACCESS EXCLUSIVE MODE; SELECT 1;", file=owner.stdin, flush=True)
        assert owner.stdout.readline().strip() == "1"
        pending = client.submit(execute, north, query)
        try:
            deadline = time.monotonic() + 1
            while sql("SELECT count(*) FROM pg_stat_activity WHERE usename='reader' AND wait_event_type='Lock'") != "1":
                assert time.monotonic() < deadline, "page did not reach PostgreSQL"
            assert execute(north, "mutation{setPageSize(size:2)}") == {"data":{"setPageSize":2}}
            server.terminate()
        finally:
            print("ROLLBACK;", file=owner.stdin, flush=True)
        assert pending.result() == {"data":{"messages":a[:1]}}
    assert server.wait(timeout=4) == 0
    print("Inbox: authentication, isolated APQ and SQL, absent senders, batching, settings and graceful shutdown passed")


with tempfile.TemporaryDirectory() as tmp, cluster(Path(tmp), str(min(os.sched_getaffinity(0)))) as (sql, env):
    sql((ROOT / "examples/inbox/seed.sql").read_text())
    sql("ALTER ROLE reader SET statement_timeout='2s';")
    north, south = secrets.token_hex(32), secrets.token_hex(32)
    port = int(free_port())
    env = env.copy()
    env.update(INBOX_NORTH=north, INBOX_SOUTH=south, INBOX_DB_PORT=env.pop("BENCH_PORT"),
               INBOX_PASSWORD=env.pop("BENCH_SECRET"), BLOOD_THREADS="1")
    server = sp.Popen([sys.argv[1], str(port)], env=env)
    try:
        check(sql, Path(tmp)/"data", env["INBOX_DB_PORT"])
    finally:
        if server.poll() is None:
            server.kill()
            server.wait(timeout=4)
