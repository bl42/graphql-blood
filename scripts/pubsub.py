"""Check ordered GraphQL delivery through an isolated Redis and two native readers."""
import json, os, socket, subprocess as sp, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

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
