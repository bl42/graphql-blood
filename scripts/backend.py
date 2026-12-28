"""Cancel live upstream waits. A PostgreSQL disconnect alone leaves pg_sleep running."""
from pathlib import Path
import http.client, json, os, select, socket, subprocess as sp, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from postgres import cluster, free_port
import https_fixture

def overlap(server, env):
    port = free_port()
    proc = sp.Popen([sys.argv[1], 'serve', port], env={**env,'BLOOD_THREADS':'1'})
    def send(query, **headers):
        conn = http.client.HTTPConnection('127.0.0.1',int(port),timeout=3)
        conn.request('POST','/graphql',json.dumps({'query':query}),{'Content-Type':'application/json',**headers})
        return conn
    try:
        deadline = time.monotonic()+3
        while True:
            try:
                pending = send('{slow}')
                break
            except ConnectionRefusedError:
                assert proc.poll() is None and time.monotonic()<deadline
                time.sleep(.01)
        with server.accept()[0] as peer:
            peer.settimeout(3)
            assert b'GET /wait' in peer.recv(4096)
            start = time.monotonic()
            fast = send('{fast}')
            assert json.load(fast.getresponse()) == {'data':{'fast':'from database'}}
            fast.close()
            print('PostgreSQL completed while HTTP was stalled:',round((time.monotonic()-start)*1000,2),'ms')
            peer.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\ndone')
            assert json.load(pending.getresponse()) == {'data':{'slow':'done'}}
            pending.close()
        abandoned = send('{slow}')
        with server.accept()[0] as peer:
            peer.settimeout(1)
            assert b'GET /wait' in peer.recv(4096)
            abandoned.close()
            assert peer.recv(1) == b''
        pending = send('{delayed}')
        active = "SELECT count(*) FROM pg_stat_activity WHERE application_name='graphql-poll' AND state='active' AND query='SELECT pg_sleep(3)'"
        deadline = time.monotonic()+1
        while sql(active) != '1':
            assert time.monotonic()<deadline, 'delayed query never started'
        pending.close()
        deadline = time.monotonic()+1
        while sql(active) != '0':
            assert time.monotonic()<deadline, 'disconnect left delayed query running'
        print('Disconnect stopped pending HTTP and PostgreSQL work')
        timed = send('{slow}', **{'X-Short-Deadline':'1'})
        with server.accept()[0] as peer:
            peer.settimeout(1)
            assert b'GET /wait' in peer.recv(4096)
            assert json.load(timed.getresponse())['errors'][0]['extensions']['code'] == 'EXECUTION_LIMIT_EXCEEDED'
            assert peer.recv(1) == b''
            timed.close()
        invalid = send('{unknown}')
        assert invalid.getresponse().status == 400
        invalid.close()
        check = send('{released fast}')
        assert json.load(check.getresponse()) == {'data':{'released':6,'fast':'from database'}}
        check.close()
        print('All six requests released exactly once, including deadline and validation failure')
        assert proc.poll() is None
    finally:
        proc.terminate()
        proc.wait(timeout=3)

def batches(server, env, reject_tls=False, stalled_tls=None):
    port = free_port()
    context = https_fixture.client(env["BENCH_CERT"]) if "BENCH_CERT" in env else None
    proc = sp.Popen([sys.argv[1], 'batches', port], env={**env, 'BLOOD_THREADS':'1'})
    def connect():
        if context:
            return http.client.HTTPSConnection("127.0.0.1", int(port), timeout=4, context=context)
        return http.client.HTTPConnection("127.0.0.1", int(port), timeout=4)
    def request(query, who):
        conn = connect()
        conn.request("POST", "/graphql", json.dumps({"query":query}),
                     {"Content-Type":"application/json","X-Viewer":who})
        return conn
    def send(fields, who="reader"):
        return request("{posts{"+fields+"}}",who)
    def read(conn):
        with conn.getresponse() as r:
            body = json.load(r)
            assert r.status == 200, body
        conn.close()
        return body
    def peer():
        sock = server.accept()[0]
        sock.settimeout(2)
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(4096)
            assert chunk and len(data) < 16384
            data += chunk
        assert data.startswith(b'GET /titles?ids=user-1,user-0 ')
        return sock
    def sessions(n):
        deadline = time.monotonic()+1.5
        while sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='graphql-poll' AND state='active' AND query LIKE '%pg_sleep(3)%'") != str(n):
            assert time.monotonic() < deadline, ("active batch reads", n)
    def idle():
        return sql("SELECT pid FROM pg_stat_activity WHERE usename='reader' AND state='idle' ORDER BY pid")
    def one_idle():
        pids = idle().splitlines()
        assert len(pids) == 1, ("expected one reusable database connection", pids)
        return int(pids[0])
    try:
        deadline = time.monotonic()+4
        while True:
            try:
                first = send("author") if reject_tls or stalled_tls else send("title author copy:author", "slow")
                break
            except ConnectionRefusedError:
                assert proc.poll() is None and time.monotonic()<deadline
                time.sleep(.01)
        if reject_tls or stalled_tls:
            if stalled_tls:
                with stalled_tls.accept()[0] as peer:
                    peer.settimeout(2)
                    with peer.makefile("rb") as wire:
                        assert wire.read(8) == bytes.fromhex("0000000804d2162f")  # SSLRequest
                        peer.sendall(b"S")
                        record = wire.read(5)
                        assert len(record) == 5 and record[0] == 22
                        assert wire.read(int.from_bytes(record[3:],"big"))[0] == 1  # ClientHello
                        assert read(send("id")) == {"data":{"posts":[{"id":"user-"+i} for i in ("1","0","1")]}}
                        assert not select.select([first.sock], [], [], 0)[0], "stalled read blocked an independent request"
                        assert read(first)["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED"
                        assert wire.read(1) == b"", "handshake leaked past deadline"
            else:
                reply = read(first)
                assert "errors" in reply and reply["errors"][0]["message"] == "Database read failed", reply
            assert not idle()
            assert read(request("mutation{shutdown}", "operator")) == {"data":{"shutdown":True}}
            assert proc.wait(timeout=2) == 0
            return
        with peer() as held:
            sessions(1)
            fast = read(send("author copy:author"))
            rows = [{"author":"Name user-"+i,"copy":"Name user-"+i} for i in ("1","0","1")]
            assert fast == {"data":{"posts":rows}}, fast
            other = send("title author")
            with peer() as fresh:
                rejected = read(send("title"))
                assert rejected["errors"][0]["extensions"]["code"] == "OVERLOADED", rejected
                first.close()
                assert held.recv(1) == b''
                sessions(0)
                payload = b'{"user-0":"zero","user-1":"one"}'
                fresh.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n"%len(payload)+payload)
                result = read(other)
                assert result == {"data":{"posts":[{"title":title,"author":row["author"]}
                    for title,row in zip(["one","zero","one"],rows)]}}, result
        assert read(send("author copy:author","change-session")) == {"data":{"posts":rows}}
        pid = one_idle()
        if "BENCH_TLS_NAME" in env:
            assert sql(f"SELECT ssl,version FROM pg_stat_ssl WHERE pid={pid}") == "t|TLSv1.3"
        assert read(send("author copy:author")) == {"data":{"posts":rows}}
        assert one_idle() == pid, "expected reuse after resetting the previous viewer's search_path"
        for who in ("change-role", "change-password"):
            denied = read(send("author",who))
            assert denied["errors"][0]["message"] == "Database configuration changed", denied
            assert one_idle() == pid
        assert read(send("author","broken"))["errors"][0]["message"] == "Database read failed"
        assert read(send("author copy:author")) == {"data":{"posts":rows}}
        replacement = one_idle()
        assert replacement != pid, "failed query returned its session to the pool"
        assert sql(f"SELECT pg_terminate_backend({replacement}, 1000)") == "t"
        # A stale socket can fail the current operation; never replay its query.
        stale = read(send("author copy:author"))
        if "errors" in stale:
            assert stale["errors"][0]["message"] == "Database read failed", stale
        else:
            assert stale == {"data":{"posts":rows}}
        assert read(send("author copy:author")) == {"data":{"posts":rows}}
        before_timeout = one_idle()
        assert before_timeout != replacement
        timed = send("title author","timeout")
        with peer() as pending:
            sessions(1)
            assert read(timed)["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED"
            assert pending.recv(1) == b''
            sessions(0)
        assert read(send("author copy:author")) == {"data":{"posts":rows}}
        assert one_idle() != before_timeout, "timed-out session was reused"
        print("Session reset, reuse and replacement after SQL error, termination and timeout passed")
        full = [send("author","slow") for _ in range(4)]
        sessions(4)
        assert read(send("author","timeout"))["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED"
        sessions(4)
        # Use the independent title request to observe admission before
        # closing a queued client. Neither queued read has a connection yet.
        sql("SELECT pg_stat_statements_reset()")
        queued = send("title author","slow")
        with peer() as abandoned:
            next_read = send("title author copy:author")
            with peer() as waiting:
                assert read(send("author"))["errors"][0]["extensions"]["code"] == "OVERLOADED"
                queued.close()
                assert abandoned.recv(1) == b''
                full[1].close()
                sessions(3)
                waiting.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n"%len(payload)+payload)
                result = read(next_read)
                assert result == {"data":{"posts":[{"title":title, **row}
                    for title,row in zip(["one","zero","one"],rows)]}}, result
        assert sql("""SELECT sum(calls) FROM pg_stat_statements
                      WHERE userid='reader'::regrole AND query LIKE '%FROM authors%'""") == "1"
        # A single-source operation queued behind four occupied leases must
        # still time out, disconnect, and resume after the head is cancelled.
        last = send("author","slow")
        sessions(4)
        assert read(send("author","serial"))["errors"][0]["extensions"]["code"] == "EXECUTION_LIMIT_EXCEEDED"
        head = send("author","serial")
        tail = send("author copy:author","serial")
        assert read(send("author","serial"))["errors"][0]["extensions"]["code"] == "OVERLOADED"
        head.close()
        last.close()
        assert read(tail) == {"data":{"posts":rows}}
        for conn in full:
            conn.close()
        sessions(0)
        # Lose a live lease while the other three are occupied. The two
        # queued operations must retain their own viewer and session policy.
        rounds = int(os.environ.get("RECOVERY_ROUNDS", "3"))
        assert rounds > 0
        for index in range(rounds):
            sql("SELECT pg_stat_statements_reset()")
            victim = send("author","slow")
            sessions(1)
            pid = int(sql("""SELECT pid FROM pg_stat_activity WHERE usename='reader'
                             AND state='active' AND query LIKE '%pg_sleep(3)%'"""))
            busy = [send("author","slow") for _ in range(3)]
            sessions(4)
            changed = send("author copy:author","change-session")
            denied = send("author", "change-password" if index%2 else "change-role")
            assert read(send("author"))["errors"][0]["extensions"]["code"] == "OVERLOADED"
            assert sql(f"SELECT pg_terminate_backend({pid}, 1000)") == "t"
            assert read(victim)["errors"][0]["message"] == "Database read failed"
            assert read(changed) == {"data":{"posts":rows}}
            assert read(denied)["errors"][0]["message"] == "Database configuration changed"
            sessions(3)
            replacement = one_idle()
            assert replacement != pid
            assert read(send("author copy:author")) == {"data":{"posts":rows}}
            assert one_idle() == replacement, "recovered session was not reset and reused"
            assert sql("""SELECT sum(calls) FROM pg_stat_statements WHERE
                          userid='reader'::regrole AND query LIKE '%FROM authors%'""") == "2"
            for conn in busy:
                conn.close()
            sessions(0)
        print(f"{rounds} active database failures under saturation: queued viewers, resets and cancellation passed")
        for _ in range(int(os.environ.get("BATCH_ABORTS", "8"))):
            dropped = send("title")
            with peer() as abandoned:
                dropped.close()
                assert abandoned.recv(1) == b''
        oversized = send("title")
        with peer() as upstream:
            upstream.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 4097\r\n\r\n"+b"x"*4097)
            assert read(oversized)["errors"][0]["message"] == "Upstream body too large"
        start = time.monotonic()
        bulk = read(request("{bulk{author}}","reader"))
        assert bulk == {"data":{"bulk":[{"author":f"Name user-{i}"} for i in range(1024)]}}, str(bulk)[:300]
        print("1,024 distinct authors:",round((time.monotonic()-start)*1000,2),"ms")
        samples = int(os.environ.get("BATCH_SAMPLES", "0"))
        if samples:
            # One persistent client and one warm lease. Verify every result
            # and account for both the lookup and the session reset.
            pid = one_idle()
            sql("SELECT pg_stat_statements_reset()")
            elapsed = []
            conn = connect()
            body = json.dumps({"query":"{posts{author copy:author}}"})
            for _ in range(samples):
                start = time.monotonic_ns()
                conn.request("POST","/graphql",body,{"Content-Type":"application/json","X-Viewer":"reader"})
                with conn.getresponse() as response:
                    data = response.read()
                    elapsed.append(time.monotonic_ns()-start)
                    assert response.status == 200 and not response.will_close
                    assert json.loads(data) == {"data":{"posts":rows}}
            conn.close()
            assert one_idle() == pid
            calls = sql("""SELECT sum(calls) FILTER (WHERE query LIKE '%FROM authors%'),
                                  sum(calls) FILTER (WHERE query = 'DISCARD ALL')
                           FROM pg_stat_statements WHERE userid='reader'::regrole""")
            assert calls == f"{samples}|{samples}", calls
            elapsed.sort()
            print(f"{samples} pooled requests, ms p50/p95/p99:",
                  *(round(elapsed[(samples*p-1)//100]/1e6,3) for p in (50,95,99)))
        held = send("author title","slow")
        with peer() as upstream:
            also_held = [send("author","slow") for _ in range(3)]
            sessions(4)
            queued = [send("author","slow") for _ in range(2)]
            assert read(send("author"))["errors"][0]["extensions"]["code"] == "OVERLOADED"
            assert read(request("mutation{shutdown}", "reader")) == {"data":{"shutdown":False}}
            sessions(4)
            assert read(request("mutation{shutdown}", "operator")) == {"data":{"shutdown":True}}
            assert proc.wait(timeout=2) == 0
            assert upstream.recv(1) == b''
            sessions(0)
        for conn in [held, *also_held, *queued]:
            conn.close()
        deadline = time.monotonic()+1
        while sql("SELECT count(*) FROM pg_stat_activity WHERE usename='reader'") != "0":
            assert time.monotonic() < deadline, "shutdown left a database session"
        print("Typed DataLoader: live HTTP + PostgreSQL, duplicate keys, overlap, overload, selective cancellation, timeout and shutdown passed")
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=4)

def tls_batches(path, server, env):
    data = Path(path) / "data"
    def openssl(*args):
        sp.run(["openssl", *args], cwd=data, check=True, stdout=sp.DEVNULL, stderr=sp.PIPE)
    for name in ("trusted", "unrelated"):
        openssl("req", "-new", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-nodes", "-keyout", name+".key", "-out", name+".crt", "-subj", "/CN="+name,
                "-days", "1", "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-nodes", "-keyout", "server.key", "-out", "server.csr", "-subj", "/CN=db.test")
    (data/"server.key").chmod(0o600)
    (data/"server.ext").write_text("subjectAltName=DNS:db.test\nextendedKeyUsage=serverAuth\n"
                                   "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n")
    openssl("x509", "-req", "-in", "server.csr", "-CA", "trusted.crt", "-CAkey", "trusted.key",
            "-CAcreateserial", "-out", "server.crt", "-days", "1", "-extfile", "server.ext")
    secure = dict(env, BENCH_TLS_NAME="db.test", BENCH_TLS_CA=(data/"trusted.crt").read_text())
    for invalid in (dict(secure, BENCH_TLS_NAME="127.0.0.1"), dict(secure, BENCH_TLS_CA="")):
        assert sp.run([sys.argv[1], "batches", free_port()], env=invalid, timeout=3).returncode == 54
    with socket.socket() as stalled_tls:
        stalled_tls.bind(("127.0.0.1",0))
        stalled_tls.listen()
        stalled_tls.settimeout(3)
        batches(server, dict(secure, BENCH_PORT=str(stalled_tls.getsockname()[1])), stalled_tls=stalled_tls)
    batches(server, secure, reject_tls=True)  # peer refuses SSLRequest, cleartext would succeed
    sql("ALTER SYSTEM SET ssl='on';")
    sql("SELECT pg_reload_conf()")
    deadline = time.monotonic()+3
    while sql("SHOW ssl") != "on":
        assert time.monotonic() < deadline
    batches(server, dict(secure, BENCH_TLS_NAME="wrong.test"), reject_tls=True)
    batches(server, dict(secure, BENCH_TLS_CA=(data/"unrelated.crt").read_text()), reject_tls=True)
    batches(server, secure)
    print("Verified TLS 1.3, refusal, hostname, issuer and stalled handshake checks passed")

def stalled(server):
    with server.accept()[0] as peer:
        peer.settimeout(3)
        assert b'GET /wait' in peer.recv(4096)
        peer.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\npartial')
        start=time.monotonic()
        assert peer.recv(1)==b''
        return (time.monotonic()-start)*1000

with tempfile.TemporaryDirectory() as path, cluster(Path(path),str(min(os.sched_getaffinity(0)))) as (sql,env):
    sql("ALTER ROLE reader SET statement_timeout='4s';")
    with socket.socket() as server, ThreadPoolExecutor(1) as pool:
        server.bind(('127.0.0.1',0))
        server.listen()
        server.settimeout(5)
        env.pop("BENCH_TLS_NAME",None)
        env.pop("BENCH_TLS_CA",None)
        env.pop("BENCH_CERT",None)
        env.pop("BENCH_KEY",None)
        if "--https" in sys.argv[2:]:
            sys.argv.remove("--https")
            env["BENCH_CERT"], env["BENCH_KEY"] = https_fixture.identity(path)
        env.update(UPSTREAM=str(server.getsockname()[1]),BLOOD_THREADS="4")
        if sys.argv[2:] == ["--tls"]:
            tls_batches(path,server,env)
            sys.exit(0)
        if sys.argv[2:] == ["--batches-only"]:
            batches(server,env)
            sys.exit(0)
        for mode in ('deadline','disconnect'):
            closed=pool.submit(stalled,server)
            sql('SELECT pg_stat_statements_reset();')
            proc=sp.run([sys.argv[1],mode],env=env,text=True,capture_output=True,timeout=10)
            assert proc.returncode==0,(mode,proc.returncode,proc.stderr)
            ms=closed.result()
            assert 10 < ms < 1000,ms
            assert sql("SELECT count(*) FROM pg_stat_activity WHERE state='active' AND usename='reader'")=='0'
            assert sql("SELECT sum(calls) FROM pg_stat_statements WHERE query LIKE '%pg_cancel_backend%' AND userid='reader'::regrole")=='1'
            print(mode,'HTTP closed after',round(ms,2),'ms;',proc.stdout.strip())
        sp.run([sys.argv[1],'pipeline'],env=env,check=True,timeout=30)
        chunks = sp.check_output([sys.argv[1], 'cursor'], env=env, timeout=10)
        initial, tail = map(json.loads, chunks.splitlines())
        assert initial == {"data": {"feed": [{"name": "1"}]}, "pending": [{"id": "0", "path": ["feed"]}], "hasNext": True}
        assert tail == {"incremental": [{"id": "0", "items": [{"name": "2"}]}], "hasNext": True}
        print('Stopped a million-row PostgreSQL cursor after two rows')
        with sp.Popen([sys.argv[1],'poll'],env=env) as proc:
            active = "SELECT count(*) FROM pg_stat_activity WHERE application_name='graphql-poll' AND state='active' AND query='SELECT pg_sleep(2)'"
            deadline = time.monotonic() + 5
            while proc.poll() is None and time.monotonic() < deadline:
                if sql(active) == '1':
                    break
            else:
                raise AssertionError(('missing cancellable query',proc.poll()))
            assert proc.wait(timeout=1) == 0
            # The kernel can accept CancelRequest just before the server processes it.
            deadline = time.monotonic() + .5
            while sql(active) != '0':
                assert time.monotonic() < deadline, 'cancelled query still running'
            print('Observed and cancelled the live two-second query')
        overlap(server,env)
        batches(server,env)
