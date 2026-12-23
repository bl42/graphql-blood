"""Compare all real SQL reads, every error and every attempted read on outage."""
import json, sys
from pathlib import Path

def inspect(path, grouped):
    result=[]
    lines=Path(path).read_text().splitlines()
    assert len(lines)==3
    for who,line in zip(("north","south-tenant-with-a-long-owned-name",None),lines,strict=True):
        checks,calls,body=line.split(" ",2)
        assert checks=="checks=10"
        assert calls==("groups=1,2,9" if grouped else "groups=1|2|1|9|1|2|1|9"),calls
        assert "private diagnostic" not in body
        response=json.loads(body)
        root="feed" if who else "posts"
        posts=[{alias:{"name":f"{who}:{id}"} for alias in ("by","again")} for id in (1,2,1)]+[None,None]
        assert response["data"]=={root:posts if who else [None]*5}
        errors={}
        for e in response["errors"]:
            path=tuple(e["path"])
            assert path not in errors and len(e["locations"])==1
            errors[path]=(e["message"],e["extensions"]["code"])
        expected={}
        for alias in ("by","again"):
            expected[root,3,alias]=("Forbidden","FORBIDDEN")
            if who:
                expected[root,4,alias]=("User not found","NOT_FOUND")
            else:
                for pos in (0,1,2,4):
                    expected[root,pos,alias]=("Users unavailable","INTERNAL_SERVER_ERROR")
        assert errors==expected,(expected,errors)
        result.append(body)
    return result

if __name__=="__main__":
    assert __debug__ and len(sys.argv)>=3
    control=inspect(sys.argv[1],False)
    for file in sys.argv[2:]:
        assert inspect(file,True)==control
    print("SQLite: 2 tenants and an outage; 30 checks, 24 → 3 dispatches, 18 errors, identical responses.")
