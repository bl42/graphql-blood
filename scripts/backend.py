"""Cancel live upstream waits. A PostgreSQL disconnect alone leaves pg_sleep running."""
from pathlib import Path
import os, socket, subprocess as sp, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from postgres import cluster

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
        env.update(UPSTREAM=str(server.getsockname()[1]),BLOOD_THREADS="4")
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
