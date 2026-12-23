"""Check outcomes at the GraphQL and standalone caller boundaries."""
from pathlib import Path
import json,sys

BASE = Path(__file__).resolve().parent

def read(file):
    graph=[]
    cli=[]
    for row in Path(file).read_text().splitlines():
        if row.startswith("cli "):
            cli.append(row)
            continue
        if row.startswith("failed "):
            continue
        k,status,published,begins,ends,checks,reads,batch,groups,body=row.split("\t")
        assert int(k)==len(graph)
        graph.append((int(status),tuple(map(int,[published,begins,ends,checks,reads,batch])),
                      [list(map(int,f.split(","))) for f in groups.split("|")] if groups else [],
                      json.loads(body)))
    return graph,cli

def verify(path,red):
    graph,cli=read(path)
    assert len(graph)==18 and len(cli)==6
    assert len(red[1][2])==200 and all(len(q)==1 for q in red[1][2])
    assert len(graph[1][2])==1, f"expected one fetch for 200 reviewers; got {len(graph[1][2])}"
    for i in (0,1,2,7,8,9,10,11,14,16,17):
        status,effects,groups,body=graph[i]
        assert (status,effects,body)==(*red[i][:2],red[i][3]),i
        keys=[k for dispatch in groups for k in dispatch]
        assert 8 not in keys and len(set(keys))==len(keys),i
    assert graph[0][2]==[[1,2,3]]
    assert graph[1][2]==[list(range(100,300))]
    assert graph[1][1]==(1,1,1,200,200,0)
    assert graph[2][1]==(1,6,6,18,16,1) and graph[2][2]==[[1,2,3]]
    assert graph[8][2]==[[1],[2],[3]]
    assert graph[9][2]==[] and graph[9][1]==(1,0,0,0,0,0)
    assert graph[7][2]==[[9,2,7]] and graph[7][3]["data"]["posts"]==[None,None,{"r":[]}]
    assert [e["path"] for e in graph[7][3]["errors"]]==[["posts",0,"r"],["posts",1,"r"]]
    assert graph[10][2]==[[1,9]]
    assert [(e["path"],e["extensions"]["code"]) for e in graph[10][3]["errors"]]==[
        (["posts",1,"featured"],"NOT_FOUND"),(["posts",2,"featured"],"FORBIDDEN")]
    assert graph[11][2]==[[1,3,2]]
    assert [len(q) for q in graph[14][2]]==[32]*6+[8]
    assert graph[16][1]==(1,2000,2000,8000,6000,0)
    assert sorted(k for g in graph[16][2] for k in g)==[1,2,3,4]
    assert graph[17][2]==[[1,2,3]]
    for i,index,alias in [(3,1,"r"),(4,1,"r"),(5,0,"r"),(6,0,"reviewers"),(12,0,"featured"),(15,2,"author")]:
        status,effects,groups,body=graph[i]
        assert status==200 and body["data"] is None and len(body["errors"])==1,i
        e=body["errors"][0]
        assert e["path"]==["posts",index,alias] and len(e["locations"])==1,(i,e)
        assert e["extensions"]["code"]==("OPERATION_CANCELLED" if i==5 else "OPERATION_LIMIT"),i
        if i in (3,4,6,12):
            assert groups==[],i
        if i in (4,6,12):
            assert effects[3]==0,i
        if i==5:
            assert groups==[[1,2,3]] and effects[4]==0
        if i==15:
            assert groups==[[1],[3]] and effects[1]==0
    assert graph[13][0]==400 and graph[13][1]==(0,0,0,0,0,0)
    assert "data" not in graph[13][3] and "path" not in graph[13][3]["errors"][0]
    assert cli[0]=="cli 18 ok starts=6 ends=5 groups=1,2,3"
    assert cli[1]=="cli 19 ok starts=6 ends=5 groups=1|2|3"
    assert cli[2].startswith("cli 20 keys ") and cli[2].endswith("ends=0 groups=")
    assert cli[3]=="cli 21 items starts=0 ends=0 groups="
    assert cli[4]=="cli 22 cancel starts=6 ends=0 groups=1,2,3"
    assert cli[5]=="cli 23 ok starts=200 ends=200 groups="+",".join(map(str,range(100,300)))
    assert "\nfailed " not in Path(path).read_text()
    print(f"{Path(path).name}: 18 GraphQL + 6 CLI; 200 → 1 fetch; window 32 → 7; 2,000 posts, 8,000 checks, 4 keys")

if __name__=="__main__":
    assert __debug__
    red,_=read(BASE.parent/"nested-stock/red.tsv")
    for f in sys.argv[1:]:
        verify(f,red)
