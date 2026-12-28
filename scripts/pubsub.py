"""Check ordered delivery, replay and recovery through an isolated Redis."""
import json, os, select, socket, subprocess as sp, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

def line(proc):
    assert select.select([proc.stdout], [], [], 5)[0], "subscriber stalled"
    data = proc.stdout.readline()
    assert data, ("subscriber exited", proc.poll())
    return data

def lose_append_reply(listener, stall):
    # The test writer uses RESP2 with no handshake. Let Redis commit the
    # one append, then drop the reply or hold it past the writer's deadline.
    with listener.accept()[0] as writer, socket.create_connection(("127.0.0.1",port), 3) as db:
        writer.settimeout(3)
        while True:
            ready, _, _ = select.select([writer, db], [], [], 3)
            assert ready, "append stalled"
            if db in ready:
                assert db.recv(1) == b"$", "expected Redis stream ID"
                if stall:
                    assert writer.recv(1) == b"", "expected writer to time out without resending"
                return
            data = writer.recv(4096)
            assert data, "writer disconnected before append"
            db.sendall(data)

def recovery(rounds):
    assert 0 < rounds <= 50000
    gap = 16
    deliveries = (gap+1)*rounds
    with (socket.socket() as listener, socket.create_connection(("127.0.0.1",port), 3) as admin,
          admin.makefile("rb") as wire):
        listener.bind(("127.0.0.1",0))
        listener.listen()
        listener.settimeout(5)
        def command(text):
            admin.sendall((text+"\r\n").encode())
            return wire.readline()
        def publish(i, expected):
            assert command(f"PUBLISH blog:events:sequence {i}") == f":{expected}\r\n".encode()
        def event(proc, i):
            assert json.loads(line(proc)) == {"data":{"sequence":i}}

        affected = dict(env, GRAPHQL_REDIS_URL=env["GRAPHQL_REDIS_URL"]+"&client_name=recovering",
                        LOST_REPLY_URL=f"redis://127.0.0.1:{listener.getsockname()[1]}?protocol=2&read_timeout_ms=250")
        healthy = sp.Popen([sys.argv[1],"subscribe",str(deliveries)],env=env,stdout=sp.PIPE,bufsize=0)
        readers.append(healthy)
        assert line(healthy) == b"ready\n"
        client = sp.Popen([sys.argv[1],"recovery",str(rounds)],env=affected,stdin=sp.PIPE,stdout=sp.PIPE,bufsize=0)
        readers.append(client)
        assert line(client) == b"recovery\n"
        for n in range(rounds):
            lose_append_reply(listener, stall=n%2 == 1)
            event(client,n)
            # Interrupt only this consumer's log and PubSub connections.
            header = command("CLIENT LIST")
            assert header.startswith(b"$"), header
            clients = wire.read(int(header[1:])).splitlines()
            assert wire.read(2) == b"\r\n"
            ids = [int(row.split()[0][3:]) for row in clients if b"name=recovering" in row.split()]
            assert len(ids) == 2, clients
            for cid in ids:
                assert command(f"CLIENT KILL ID {cid}") == b":1\r\n"
            start = (gap+1)*n
            for i in range(start,start+gap):
                publish(i,1)
            client.stdin.write(b"resume\n")
            event(client,n)  # unacknowledged retained event, same ID
            assert line(client) == b"ready\n"
            assert command("PUBLISH other:events:sequence -1") == b":0\r\n"
            publish(start+gap,2)
            event(client,start+gap)
            for i in range(start,start+gap+1):
                event(healthy,i)
        client.stdin.close()
        for proc in (client,healthy):
            assert proc.wait(timeout=5) == 0
            assert proc.stdout.read() == b""
            proc.stdout.close()
            readers.remove(proc)
        assert command("XLEN graphql:log:recovery:events:sequence") == f":{rounds}\r\n".encode()
        print(f"{rounds} committed appends with lost replies (timeouts: {rounds//2}), "
              f"replay and resubscription passed; {deliveries} uninterrupted deliveries")

with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
count = int(os.getenv("EVENTS", "2000"))
env = dict(os.environ, GRAPHQL_REDIS_URL=f"redis://127.0.0.1:{port}?read_timeout_ms=5000")
with tempfile.TemporaryDirectory() as home, ThreadPoolExecutor(2) as pool:
    redis = sp.Popen(["redis-server", "--bind", "127.0.0.1", "--port", str(port),
                      "--save", "", "--appendonly", "no"], cwd=home, stdout=sp.DEVNULL)
    readers = []
    try:
        for _ in range(100):
            assert redis.poll() is None
            try:
                with socket.create_connection(("127.0.0.1",port), .1):
                    break
            except OSError:
                time.sleep(.02)
        sp.run([sys.argv[1], "cache-write"], env=env, check=True, timeout=5)
        sp.run([sys.argv[1], "cache-read"], env=env, check=True, timeout=5)
        print("Redis response cache shared and invalidated across processes")
        replay = sp.Popen([sys.argv[1], "replay"], env=env, stdout=sp.PIPE, stdin=sp.PIPE)
        readers.append(replay)
        assert replay.stdout.readline() == b"checkpoint\n"
        with socket.create_connection(("127.0.0.1",port), 2) as admin:
            admin.sendall(b"CLIENT KILL TYPE normal SKIPME yes\r\n")
            assert admin.recv(64) == b":2\r\n"
        output, _ = replay.communicate(b"resume\n", timeout=10)
        assert replay.returncode == 0
        assert list(map(json.loads, output.splitlines())) == [{"data":{"sequence": i}} for i in (2, 2, 3)]
        readers.remove(replay)
        print("Redis replay across socket loss, redelivery, acknowledgement and trimming passed")
        recovery(int(os.getenv("RECOVERY_ROUNDS","3")))
        for mode in ("reconnect", "subscribe"):
            p = sp.Popen([sys.argv[1], mode, str(count)], env=env, stdout=sp.PIPE)
            readers.append(p)
            if mode == "reconnect":
                assert p.stdout.readline() == b"subscribed\n"
                with socket.create_connection(("127.0.0.1",port), 2) as admin:
                    admin.sendall(b"CLIENT KILL TYPE pubsub SKIPME yes\r\n")
                    assert admin.recv(64) == b":1\r\n"
            assert p.stdout.readline() == b"ready\n"
        outputs = [pool.submit(p.stdout.read) for p in readers]
        start = time.perf_counter()
        sp.run([sys.argv[1], "publish", str(count)], env=env, timeout=15, check=True)
        for p in readers:
            assert p.wait(10) == 0
        elapsed = time.perf_counter() - start
        for output in outputs:
            assert list(map(json.loads, output.result().splitlines())) == [
                {"data": {"sequence": i}} for i in range(count)]
        print(f"{2*count} ordered deliveries, {2*count/elapsed:.0f} deliveries/s")
    finally:
        for p in [*readers, redis]:
            p.terminate()
            p.wait(5)
