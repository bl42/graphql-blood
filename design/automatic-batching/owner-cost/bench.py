"""Run on one CPU; compare identical prebuilt typed schemas and exact output."""
import csv, json, os, random, statistics, subprocess, sys
from pathlib import Path

folder=Path(sys.argv[1]+'-ir')
rounds=int(sys.argv[2]) if len(sys.argv)>2 else 7
tag=sys.argv[3] if len(sys.argv)>3 else sys.argv[1]
cpu=int(os.environ.get('BENCH_CPU','13'))
deferred=Path(os.environ.get('DEFERRED_BINARY','../public-cost/deferred'))
os.sched_setaffinity(0,{cpu})
env=dict(os.environ,BLOOD_THREADS='1')
for k in ['BLOOD_RT_NOCACHE','BLOOD_RT_SCRUB']:
    env.pop(k,None)
runways={'direct':('grouped','direct'),'legacy':('grouped','legacy'),
         'stock':('matched','modern'),'grouped':('grouped','modern')}
samples=[
    ('plain',20,20,0,4000),('feed',1,1,0,4500),('feed',20,20,0,2900),
    ('feed',100,10,0,950),('feed',100,100,0,780),('sibling',100,10,0,650),
    ('cousin',100,100,0,450),('feed',1000,1000,0,80),
    ('feed',100,10,25000,38),('sibling',100,10,25000,20),
]
keys='n ns median_ns p95_ns allocations bytes copies fetches keys response_bytes rss inherited_peak'.split()
def invoke(mode,sample,n):
    binary,kind=runways[mode]
    # Use unmodified graphql and dataloader sources at public 3f7022e.
    path=deferred if mode=='legacy' else folder/binary
    cmd=[str(path),kind,*map(str,sample[:4]),str(n)]
    out=subprocess.check_output(cmd,env=env,timeout=35)
    if n==0: return out
    return dict(zip(keys,map(int,out.strip().split(b',')),strict=True))

def golden(kind,size,unique,delay,n):
    def posts(fields):
        items=[]
        for i in range(size):
            p={}
            for f in fields:
                p[f]=f'Post {i}' if f=='title' else {'name':f'Name user-{i%unique}'}
            items.append(p)
        return items
    data={'feed':posts({'plain':['title'],'sibling':['title','a','b']}.get(kind,['title','author']))}
    if kind=='cousin': data={'a':data['feed'],'b':posts(['author'])}
    return json.dumps({'data':data},separators=(',',':')).encode()

for sample in samples:
    for mode in runways:
        actual=invoke(mode,sample,0)
        assert actual==golden(*sample), (mode,sample,actual[:300])
print('verified exact JSON:',len(samples)*len(runways),flush=True)

outrows=[]
rng=random.Random(78172)
with open(tag+'.csv','w') as f:
    wr=csv.DictWriter(f,fieldnames=['round','mode','kind','size','unique','cost','qps',*keys])
    wr.writeheader()
    for r in range(rounds):
        for sample in rng.sample(samples,len(samples)):
            kind,size,unique,cost,n=sample
            for mode in rng.sample(list(runways),len(runways)):
                if cost: n=sample[4] if mode in ('direct','stock') else 700
                d=invoke(mode,sample,n)
                nfields=0 if kind=='plain' else 2 if kind in ('sibling','cousin') else 1
                grouped=mode in ('legacy','grouped')
                assert d['fetches']==(int(nfields>0) if grouped else nfields*size), (mode,sample,d)
                assert d['keys']==(min(size,unique) if grouped and nfields else nfields*size), (mode,sample,d)
                row=dict(round=r,mode=mode,kind=kind,size=size,unique=unique,cost=cost,qps=round(1e9*n/d['ns']),**d)
                outrows.append(row)
                wr.writerow(row)
        f.flush()

for kind,size,unique,cost,_ in samples:
    line=f'{kind:8} n={size:4} u={unique:4} delay={cost:5}'
    for mode in runways:
        rows=[r for r in outrows if (r['kind'],r['size'],r['unique'],r['cost'],r['mode'])==(kind,size,unique,cost,mode)]
        def m(k):return round(statistics.median(r[k] for r in rows))
        line+=f' {mode}: {m("qps"):6}/s {m("p95_ns")/1000:6.1f}us {m("allocations"):4}a {m("bytes")/1024:7.1f}KiB {m("fetches")}f;'
    print(line)
