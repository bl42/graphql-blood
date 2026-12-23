"""Exercise the same API through all three native loopback listeners."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import http.client, json, os, socket, subprocess, sys, time, urllib.parse

REPEATS=60
def check(mode):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    env=dict(os.environ,BLOOD_RT_NOCACHE="1",BLOOD_RT_SCRUB="1",BLOOD_THREADS="4")
    p=subprocess.Popen([sys.argv[1],mode,str(port)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    def send(query,principal="one",get=False):
        c=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
        try:
            headers={"x-test-principal":principal,"content-type":"application/json","apollo-require-preflight":"true"}
            if get:
                c.request("GET","/graphql?"+urllib.parse.urlencode({"query":query}),headers=headers)
            else:
                body=json.dumps({"query":query,"context":{"tenant":"spoof"},"limits":{"max_items":99999,"max_keys":99999}})
                c.request("POST","/graphql",body=body,headers=headers)
            r=c.getresponse()
            return r.status,json.loads(r.read())
        finally:
            c.close()
    posts="{feed:posts{by:author{name} again:author{name}}}"
    def full(i):
        status,res=send(posts,["one","two"][i%2], i%3==1)
        assert status==200,(mode,i,status,res)
        viewer=["north","south-tenant-with-a-long-owned-name"][i%2] if mode=="request" else "fixed"
        assert res["data"]=={"feed":[{a:{"name":f"{viewer}:{k}"} for a in ["by","again"]} for k in (1,2,1)]+[None,None]},res
        assert len(res["errors"])==4,res
        assert {(tuple(e["path"]),e["extensions"]["code"]) for e in res["errors"]}=={
            (("feed",j,a),reason) for j,reason in ((3,"FORBIDDEN"),(4,"NOT_FOUND")) for a in ("by","again")
        },res
    try:
        until=time.monotonic()+8
        while True:
            try:
                with socket.create_connection(("127.0.0.1",port),timeout=1):
                    break
            except OSError:
                if p.poll() is not None or time.monotonic()>until: raise
        status,res=send("{posts{title author @skip(if:true){name}}}")
        assert status==200 and res=={"data":{"posts":[{"title":f"Post {i}"} for i in [1,2,1,7,9]]}},(status,res)
        if mode=="limited":
            status,res=send("{a:posts{title} b:posts{title}}")
            assert status==400 and "data" not in res and res["errors"][0]["extensions"]["code"]=="OPERATION_LIMIT",res
            status,res=send(posts)
            assert status==200 and res["data"] is None and res["errors"][0]["path"]==["feed",0,"by"],res
        else:
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(full,range(REPEATS)))
        if mode=="request":
            status,res=send(posts,"unknown")
            assert status==401 and "data" not in res,res
            status,res=send("{posts{by:author{name} again:author{name} extra:author{name}}}")
            assert status==200 and res["data"] is None and res["errors"][0]["extensions"]["code"]=="OPERATION_LIMIT",res
            status,res=send("{posts{author_id}}")
            assert status==400 and "data" not in res,res
    finally:
        p.terminate()
        out,err=p.communicate(timeout=4)
        if err: print(err[:1200],file=sys.stderr)
    if mode=="request":
        counts=Counter(out.splitlines())
        assert counts==Counter({"200 0 0":2,"400 0 0":1,"200 10 1":REPEATS}),counts
        print("request log:",counts)
    print(mode,"ok")
for name in ("default","limited","request"):
    check(name)
