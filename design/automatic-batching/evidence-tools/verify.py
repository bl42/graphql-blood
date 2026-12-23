"""Check the offline design evidence with Python 3.10+ (no external packages)."""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from textwrap import indent
import csv
import hashlib
import json
import re
import runpy
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
FILES = set()

def path_for(name):
    FILES.add(name)
    return ROOT / name

def load(path):
    return path_for(path).read_text()

def identical(*paths):
    first=path_for(paths[0]).read_bytes()
    for other in paths[1:]:
        assert path_for(other).read_bytes()==first, (paths[0],other)
    return first.decode()

def contains(file,*strings):
    body=load(file)
    for s in strings:
        assert s in body, (file,s)
    return body

def passed(file,count):
    contains(file,f"picked={count} executed={count} passed={count} failed=0 skipped=0 refused=0")

def errors(record):
    return sorted(json.dumps([e["path"],e["message"],e["locations"],e["extensions"]["code"]])
                  for e in record.get("errors", []))

def read_cases(path,peak=None):
    rows=[]
    workers=set()
    events=[]
    for line in load(path).splitlines():
        n, worker, start, end, status, guard, live, old, writes, groups, body = line.split("\t")
        assert int(n)==len(rows)
        workers.add(worker)
        assert int(start)<=int(end)
        events.extend(((int(start),1),(int(end),-1)))
        rows.append((int(status), int(guard), int(live), int(old), writes,
                     groups.split("|") if groups else [], body))
    if peak is not None:
        running=high=0
        for _,delta in sorted(events):
            running+=delta
            high=max(high,running)
        assert len(workers)==high==peak and running==0, (path,len(workers),high)
    return rows

def compare():
    base = "owner-stop/"
    documents=load("final-contract/queries.txt").splitlines()
    expected=list(map(json.loads,load("final-contract/oracle.ndjson").splitlines()))
    raised=list(map(json.loads,load("final-contract/raised.ndjson").splitlines()))
    contains(base+"compared.log","unexplained differences=0","threads=8 peak=8 fetches=3655")
    control=read_cases(base+"matched.tsv",1)
    one=read_cases(base+"grouped-one.tsv",1)
    eight=read_cases(base+"grouped-eight.tsv",8)
    assert one==read_cases(base+"group-evidence.tsv")
    assert control==read_cases(base+"match-evidence.tsv")
    old=read_cases("bridge/tested-grouped-one.tsv")
    assert len(documents)==len(set(documents))==2048
    assert one==eight, "worker-dependent data, errors, effects or fetches"
    stats=Counter()
    changes=Counter()
    for i,(doc,want,seen,row,raw,prior) in enumerate(zip(documents,expected,raised,one,control,old,strict=True)):
        status,g,p,h,w,groups,body=row
        assert (status,g,p,h,w)==(200,seen["g"],seen["pol"],seen["old"],seen["writes"])==raw[:5]==prior[:5]
        assert body==raw[-1]
        got=json.loads(body)
        before=json.loads(prior[-1])
        assert got["data"]==want["data"]==before["data"]
        assert json.dumps(got["data"])==json.dumps(want["data"])
        assert errors(got)==errors(seen)
        assert not (Counter(errors(want))-Counter(errors(got)))
        assert len({tuple(e["path"]) for e in got.get("errors",[])})==len(errors(got))
        extra=Counter(errors(got))-Counter(errors(want))
        for err in extra:
            path=json.loads(err)[0]
            assert any(e["path"][0]==path[0] and
                       ((path[0]=="strict" and want["data"] is None) or
                        (e["path"][1]==path[1] and want["data"][path[0]][path[1]] is None))
                       for e in want["errors"])
        stats["exact"]+=int(not extra)
        stats["added"]+=sum(extra.values())
        stats["guards"]+=g
        stats["policies"]+=p+h
        stats["grouped"]+=len(groups)
        stats["control"]+=len(raw[-2])
        changes[len(groups)-len(prior[-2])]+=1
        if body!=prior[-1]:
            for b in (got,before):
                b["errors"].sort(key=lambda e:json.dumps(e,sort_keys=True))
            assert got==before
            stats["order"]+=1
        if not doc.startswith("mutation"):
            keys=set()
            for group in groups:
                source,viewer,ids=group.split(":")
                assert viewer==f"customer-{i}-with-a-distinct-heap-backed-account"
                for key in ids.split(","):
                    assert key!="8" and (source,key) not in keys
                    keys.add((source,key))
    assert stats==Counter(exact=1594,added=1479,guards=8763,policies=21898,grouped=3655,control=20246,order=51)
    assert changes==Counter({0:1844,-1:194,-2:10})
    print("2,048 documents:",dict(stats), "changes in fetch count:",dict(changes))
    for label,expected_count in [("fixed",28),("controls",36)]:
        rows=identical(*(base+label+"-"+suffix+".log" for suffix in ("one","eight","mem")))
        assert len(rows.splitlines())==expected_count and "failed " not in rows
    for i,line in enumerate(rows.splitlines()):
        assert line.startswith(f"control {i} ")
        _,status,doc=line.split(" status=")[0],*line.split(" status=")[1].split(" ",1)
        data=json.loads(doc)
        paths=[tuple(e["path"]) for e in data.get("errors",[]) if "path" in e]
        assert len(paths)==len(set(paths))
        if status!="200":
            assert "data" not in data and not paths
        if i>=30:
            assert status=="200" and data["data"] is None and paths==[("a",)]
            assert ("write:" in line)==(i<34)
            assert "guard:" not in line
            if i<32:
                assert "live:a:1|cancel|write:x|policy:1|live:x:1" in line
                assert data["errors"][0]["extensions"]["code"]=="OPERATION_CANCELLED"
            else:
                assert data["extensions"]=={"stopped":"OPERATION_CANCELLED"}
                assert data["errors"][0]["extensions"]["code"]==("FORBIDDEN" if i<34 else "INTERNAL_SERVER_ERROR")
    feed=identical(*(f"final-feed/{name}.log" for name in ("one","eight","mem")))
    assert len(re.findall(r"^case \d: 0 ",feed,re.M))==9
    assert len(re.findall(r"^budget \d:",feed,re.M))==6 and len(re.findall(r"^cancel \d:",feed,re.M))==2
    assert "case 3: 113" in load("final-feed/matched.log")
    print("28 fixed runs, 36 controls, 7 migrated contracts and 8 additional scenarios agree at 1/8 workers and under Valgrind.")

def surface():
    passed("origin/front-r4.log",808)
    for engine in ("release","guarded"):
        contains(f"stop-stock/{engine}.log","executed=171 passed=167 failed=4 skipped=0 refused=0",
                 "2 != 1","1 != 3","7 != 1")
        passed(f"native-stop/{engine}.log",171)
        assert load(f"native-stop/{engine}-link.log").count("sources=3 suspensions=5")==2
        passed(f"http-stop/{engine}.log",5)
        passed(f"sqlite-stop/{engine}.log",3)
        passed(f"owner-stop/all-{engine}.log",7)
        passed(f"owner-stop/{engine}.log",4)
        passed(f"application/{engine}.log",18)
        passed(f"transaction/{engine}.log",4)
        passed(f"site-id/{engine}.log",6)
        contains(f"site-id/control-{engine}.log","executed=6 passed=5 failed=1 skipped=0 refused=0",
                 "two independent directories with the same provider and fetch must both spend a key")
        contains(f"site-id/{engine}-link.log","sources=2 suspensions=3","sources=2 suspensions=2")
        passed(f"unwind-edge/{engine}.log",28)
        passed(f"public-cost/{engine}.log",1)
        for case in ("foreign-input","foreign-probe"):
            passed(f"{case}/{engine}.log",3)
    for folder in ("first-query","sources","fetch-target","native-stop","stop-stock","owner-stop","dispatch-owner","http-stop","sqlite-stop","phase-model",
                   "application","transaction","tx-auto","site-id","key-check","foreign-input","foreign-probe","phase-direct","unwind-edge","public-cost"):
        contains(folder+"/check.log","ok: check")
        assert all("advice" in line for line in load(folder+"/lint.log").splitlines() if line.strip()),folder
    def inputs(name):
        root=ROOT/name
        return {str(p.relative_to(root)) for p in root.glob("*/*.blood") if not p.parent.name.startswith(".")}
    assert inputs("native-stop")==inputs("stop-stock")
    assert len(inputs("native-stop"))==36
    for test in sorted(inputs("native-stop") | {"package.lock","workspace.blood"}):
        identical("native-stop/"+test,"stop-stock/"+test)
    # The stock examples have the same executor except for the newer limit
    # representation. The hand-lowered model also exchanges remaining credits.
    for p in (ROOT/"owner-stop/graphql").glob("*.blood"):
        original=identical(*(f"{name}/graphql/{p.name}" for name in (
            "owner-stop","dispatch-owner","native-stop","sqlite-stop","http-stop","owner-cost")))
        latest=load(f"application/graphql/{p.name}")
        model=load(f"phase-model/graphql/{p.name}")
        if p.name=="internal.blood":
            original=original.replace("dataloader.Limits","dataloader.Capacity")
        if p.name=="frontier.blood":
            original=original.replace(".Limit(_)=>FieldError",".Limit(_) | .OuterLimit(_)=>FieldError")
            model=model.replace("""// This fixture transfers sole control of the operation credits for one phase.
pub fn take_budget(mut p:Progress) -> u64 {std.mem.replace(mut p.frame.remaining,0)}
pub fn return_budget(mut p:Progress,left:u64) {p.frame.remaining=left}
""","")
        assert original==latest==model,p.name
    identical("application/dataloader/limits.blood","phase-model/dataloader/limits.blood","transaction/dataloader/limits.blood")
    assert load("native-stop/tests.screen").count("refused=0")==7
    contains("native-stop/plans.log","specializations: 2")
    contains("upgrade/reject.log","Remove @dataloader.using","Return T instead of dataloader.Load<T>")
    contains("reuse/red-grouped.log","manual status=200 calls=2")
    contains("typed-handle/mismatch-red.log","executed=1 passed=0 failed=1")
    contains("typed-handle/handle-attempt.log","unbound_name: graphql.internal.Runner")
    contains("rejected-derived/external-red.log","executed=2 passed=0 failed=2","200 != 500")
    contains("rejected-derived/external-negative.log","unbound_name: graphql.run_projected")
    contains("rejected-derived/constructor-negative.log","privacy_violation","web.Blog.RunState")
    contains("public-cases/invalid.log","privacy_violation","sealed_field_write: schema","sealed_field_write: limits")
    assert load("public-cases/shareability.log").count("no impl of `Shareable`")==4
    root=identical(*(f"final-root/{s}.log" for s in ("one","eight","mem")))
    assert re.findall(r"calls=(\d+)",root)==["0","1","2","3","3"]
    assert root.startswith("manual status=500") and '"path":["b"]' in root
    wide=identical(*(f"final-wide/{s}.log" for s in ("one","eight","mem")))
    assert [r.split(" ",1)[0] for r in wide.splitlines()]==["200","200","400","200","200","before=0"]
    assert wide.endswith("before=0 after=1\n")
    contains("final-wide/handle.lower.log","mask=2,1,2")
    contains("http-stop/grouped.log","default ok","limited ok","request ok","'200 10 1': 60")
    contains("http-stop/sample.screen","verified=3042 ","groups=1 refused=0")
    contains("owner-stop/run.screen","verified=2395 ","groups=7 refused=0")
    assert load("owner-stop/run.lower.log").count("sources=2 suspensions=")==7
    print("Native suite 167/171 → 171/171 (release and guarded); two Feed specializations. Sealed APIs, 130 operations and HTTP logs checked.")

def batch():
    contains("owner-red/red-tests.log","executed=4 passed=2 failed=2 skipped=0 refused=0")
    red=load("owner-red/wrong.tsv").splitlines()
    positive=identical(*(f"owner-stop/{s}.tsv" for s in ("stock","matched-batch","one","eight","memory"))).splitlines()
    assert len(positive)==len(red)==14
    assert [i for i,(a,b) in enumerate(zip(red,positive,strict=True)) if a!=b]==[0,2,7,9]
    cancel=("OPERATION_CANCELLED","Operation cancelled")
    denied=("FORBIDDEN","Forbidden")
    missing=("NOT_FOUND","User not found")
    length=("INTERNAL_SERVER_ERROR","Invalid batch result length")
    outage=("INTERNAL_SERVER_ERROR","Unable to read users")
    outcomes=[{3:denied,1:cancel},{1:denied},{3:missing,1:cancel},{1:denied,3:missing},
              {1:length,3:length},{1:outage,3:outage},{1:cancel}]
    for i,row in enumerate(positive):
        read,mode,status,raw=row.split("\t")
        assert (read,mode,status)==("true" if i>=7 else "false",str(i%7),"200")
        result=json.loads(raw)
        assert result["data"] is None
        expected=outcomes[i%7]
        got={}
        for err in result["errors"]:
            index=err["path"][2]
            assert index not in got and err["path"]==["p","list",index,"value"]
            assert err["locations"]==[{"line":1,"column":20}]
            got[index]=(err["extensions"]["code"],err["message"])
        assert got==expected
        if expected[1]==cancel:
            assert "extensions" not in result
        else:
            assert result["extensions"]=={"stopped":cancel[0]}
    print("14 mixed-batch cases: immediate and grouped plans; first live owner, all sibling errors and exact locations verified.")

def dispatch():
    check = runpy.run_path(str(path_for("dispatch-owner/verify.py")))["inspect"]
    before = path_for("dispatch-owner/before.tsv")
    after = path_for("dispatch-owner/one.tsv")
    wrong = check(before, broken=True)
    assert [i for i,_,_ in wrong] == [17,19,20,22,25,27,28,30,33,35,36,38,41,43,44,46]
    assert not check(after)
    identical(*(f"dispatch-owner/{n}.tsv" for n in ("one", "eight", "memory")))
    def comparable(line):
        n, operation, calls, status, body = line.split("\t")
        response = json.loads(body)
        response["errors"] = [e for e in response["errors"] if e["extensions"]["code"] != "OPERATION_CANCELLED"]
        return n, operation, calls, status, response
    changed = []
    for i,(a,b) in enumerate(zip(before.read_text().splitlines(),after.read_text().splitlines(),strict=True)):
        assert comparable(a) == comparable(b), i
        if a != b:
            changed.append(i)
    assert changed == [i for i,_,_ in wrong]
    stock = load("dispatch-owner/stock.tsv").splitlines()
    assert len(stock)==48
    assert sum(len(r.split("\t")[2].split("|")) for r in stock)==168
    for plain,grouped in zip(stock,after.read_text().splitlines(),strict=True):
        n,q,dispatches,status,raw = plain.split("\t")
        assert [n,q]==grouped.split("\t")[:2] and status=="200"
        assert all("," not in keys for keys in dispatches.split("|"))
        response = json.loads(raw)
        assert response["data"] is None and "private" not in raw
        # A singleton finishes its own resolver step. If that step already
        # produced a mapped field error, the stop goes in the response extension.
        live=int(n)%2==0
        failed=int(n)%4>=2
        owner=["p","list",4 if live else 3,"by" if live else "old"]
        last=response["errors"][-1]
        assert last["path"]==owner and last["locations"]==[{"line":1,"column":q.index(owner[-1]+":")+1}]
        assert last["extensions"]["code"]==("INTERNAL_SERVER_ERROR" if failed else "OPERATION_CANCELLED")
        assert response.get("extensions")==({"stopped":"OPERATION_CANCELLED"} if failed else None)
        assert len(response["errors"])==(1 if not live and q.index("old:")<q.index("by:") else 2)
        for e in response["errors"][:-1]:
            assert e["path"]==["p","list",1,"by"] and e["extensions"]["code"]=="FORBIDDEN"
    for mode in ("release", "guarded"):
        stock_mode="guard" if mode=="guarded" else mode
        contains(f"dispatch-owner/stock-{stock_mode}.log", "executed=7 passed=4 failed=3 skipped=0 refused=0",
                 "a later window retains original list indices", "a cancelled archive fetch", "a cancelled author fetch")
        contains(f"dispatch-owner/before-{mode}.log", "executed=7 passed=4 failed=3 skipped=0 refused=0",
                 "a cached author cannot own", "a cancelled archive fetch", "a cancelled author fetch")
        passed(f"dispatch-owner/{mode}.log", 7)
        for prefix in ("before-", ""):
            contains(f"dispatch-owner/{prefix}{mode}-link.log", "sources=2 suspensions=5")
        contains(f"dispatch-owner/stop-stock-{mode}.log", "executed=171 passed=167 failed=4 skipped=0 refused=0")
        passed(f"dispatch-owner/native-stop-{mode}.log", 171)
        assert load(f"dispatch-owner/native-stop-{mode}-link.log").count("sources=3 suspensions=5") == 2
    assert load("dispatch-owner/tests.screen").count("groups=1 refused=0") == 4
    assert load("dispatch-owner/corpus.lower.log").count("sources=2 suspensions=") == 7
    contains("dispatch-owner/before-lower.log","sources=2 suspensions=5")
    contains("dispatch-owner/lower.log","sources=2 suspensions=5")
    contains("dispatch-owner/corpus.screen","groups=7 refused=0")
    contains("dispatch-owner/cost.screen","groups=2 refused=0")
    contains("dispatch-owner/cost.lower.log","sources=1 suspensions=")
    contains("dispatch-owner/plans.log","specializations: 1")
    digest = "6fc92d524e754f1cc60b148b4c5c27b24908a5b282fc31c9ee07bf702e825dd1"
    contains("dispatch-owner/prior-refusal.log", "unverified DataLoader implementation", digest)
    assert digest not in contains("dispatch-owner/index-refusal.log", "unverified DataLoader implementation")
    contains("dispatch-owner/audit.log",digest,"verified=2037 ","groups=1 refused=0")
    contains("tooling/compiler/drive/inspect_cert.blood",digest,"5006e33b90ac2bbf231d8d00c7fcd3c9b0e52aadc83ba83edfae5fdcfae342c4")
    for file in ("model.blood", "fixture.blood"):
        identical("owner-stop/forum/"+file, "dispatch-owner/forum/"+file)
    identical("dispatch-owner/reference.log", "evidence-tools/reference.log")
    print("48 two-source stops: 16 wrong aliases or indices repaired. All earlier denials and fetches unchanged.")

def phases():
    contains("phase-model/unlowered.log","executed=16 passed=1 failed=15 skipped=0 refused=0")
    contains("phase-model/simultaneous-red.log","executed=20 passed=19 failed=1 skipped=0 refused=0")
    contains("phase-model/private-red.log","executed=30 passed=20 failed=10 skipped=0 refused=0",
             "70000 hints","no hints")
    contains("phase-model/standalone-red.log","executed=33 passed=30 failed=3 skipped=0 refused=0",
             '"4 hints" != "no hints"')
    contains("unwind-model/red-all.log","executed=8 passed=0 failed=8")
    contains("unwind-edge/red.log","executed=4 passed=1 failed=3")
    passed("phase-direct/latest.log",11)
    passed("phase-direct/guard11.log",11)
    contains("phase-direct/assign.units","selected=20 linked=1874")
    for mode in ("release","guard"):
        passed(f"phase-model/complete-{mode}.log",62)
    contains("phase-model/post.units","selected=209 linked=2202")
    contains("phase-model/build.log","ok: built mixed.main")
    model=runpy.run_path(str(path_for("phase-model/verify_phases.py")))
    runs=[f"phase-model/{s}.tsv" for s in ("one","eight","memory")]
    identical(*runs)
    model["verify"](path_for("phase-model/direct.tsv"),*map(path_for,runs))
    nested=runpy.run_path(str(path_for("phase-model/verify.py")))
    red,_=nested["read"](path_for("nested-stock/red.tsv"))
    identical(*(f"phase-model/nested-{s}.tsv" for s in ("one","eight","mem")))
    nested["verify"](path_for("phase-model/nested-one.tsv"),red)
    standalone=identical(*(f"phase-model/standalone-{s}.out" for s in ("one","eight","mem")))
    assert standalone.splitlines()==["no hints -> v1:1; calls=1 checks=3 writes=1",
                                     "unavailable; calls=1,2 checks=4 writes=0"]
    print("62/62 typed model tests in both modes, including 12 cleanup, 30 mutation and three standalone tests.")

def application():
    contains("application/immediate.log","2 != 4","executed=18 passed=17 failed=1")
    contains("application/optional-red.log","refused=1","max_items:.Some(2)")
    contains("application/hints-red.log","executed=3 passed=2 failed=1","cancellation cannot be handled")
    contains("application/web.units","selected=12 linked=1893")
    contains("application/cli.units","selected=9 linked=1301")
    contains("application/web-build.log","ok: built app.main")
    contains("application/cli-build.log","ok: built report.main")
    web=identical("application/web.out","application/web-mem.out").splitlines()
    assert web[::2]==["Query: 200 checks=10 reads=8 writes=0","Query: 200 checks=7 reads=5 writes=0",
                      "Mutation: 200 checks=5 reads=4 writes=1"]
    immediate=load("application/immediate.out").splitlines()
    assert immediate[0]=="Query: 200 checks=8 reads=7 writes=0"
    assert immediate[2:]==web[2:]
    feed,people,write=map(json.loads,web[1::2])
    person=lambda i:{"name":f"east:{i}"}
    assert feed["data"]==json.loads(immediate[1])["data"]=={
        "feed":[{"by":person(i),"again":person(i)} for i in (1,2,1)]+[None,None]}
    assert len(json.loads(immediate[1])["errors"])==2
    assert len(feed["errors"])==4
    assert {(tuple(e["path"]),e["extensions"]["code"]) for e in feed["errors"]}=={
        (("feed",i,key),code) for key in ("by","again") for i,code in ((3,"FORBIDDEN"),(4,"NOT_FOUND"))}
    first=[person(2),None,person(2)]
    assert people=={"data":{"posts":[{"reviewers":items} for items in (first,[person(1)],first,[],[])]}}
    assert write=={"data":{"choose":"east:2,east:2,east:1 -> saved:2"}}
    assert identical("application/cli.out","application/cli-mem.out","ergonomic/unlowered.log").strip()==\
        "posts=3 checks=6 dispatches=2|2|1|9|1"
    for file in ("domain/users.blood","data/users.blood","directory/assign.blood",
                 "directory/reviewers.blood","dataloader/direct.blood"):
        identical("application/"+file,"transaction/"+file)
    contains("transaction/unwrapped.log","executed=4 passed=3 failed=1","rolls back both writes")
    contains("transaction/post.units","selected=22 linked=7126")
    contains("transaction/build.log","ok: built demo.main")
    assert identical("transaction/example.out","transaction/memory.out").strip()==\
        "committed: east:2,east:2,east:1 -> saved:2; after rollback: east=2,2,1 west=1"
    print("18 application and four SQLite transaction tests: stock Blood, singleton reads; the web example supplies its own selection mask.")

def transactions():
    for name in ("domain/users.blood","data/users.blood","directory/assign.blood","directory/reviewers.blood",
                 "demo/store.blood","demo/transaction_tests.blood","dataloader/direct.blood",
                 "dataloader/limits.blood","package.lock"):
        identical("transaction/"+name,"tx-auto/"+name)
    check_failures=runpy.run_path(str(path_for("evidence-tools/replay.py")))["check_failures"]
    expected=path_for("tx-auto/ordered-red.log")
    contains("tx-auto/ordered-red.log","executed=7 passed=0 failed=7 skipped=0 refused=0")
    for mode in ("release","guard"):
        for variant,count in (("canonical",11),("adapted",14)):
            name=f"tx-auto/{variant}-{mode}.log"
            contains(name,f"executed={count} passed={count-7} failed=7 skipped=0 refused=0")
            check_failures(path_for(name).read_bytes(),expected,7)
    contains("tx-auto/audit.log","verified=7236 ","groups=1 refused=0","directory:directory.reviewers",
             "domain:domain.Authorize","data:data.Live")
    contains("tx-auto/lower.log","directory.reviewers domain.Authorize data.Live",
             "sources=1 suspensions=1 group=376 B state=48 B")
    assert load("tx-auto/tests.screen").count("groups=1 refused=0")==11
    contains("tx-auto/plans.log","specializations: 2")
    for mode in ("release","guarded"):
        passed(f"tx-auto/{mode}.log",14)
        log=contains(f"tx-auto/{mode}-link.log","group=288 B state=24 B","group=376 B state=48 B")
        assert log.count("sources=1 suspensions=1")==2
    identical("tx-auto/canonical.tsv","tx-auto/canonical-mem.tsv")
    identical("tx-auto/matched.tsv","tx-auto/matched-eight.tsv","tx-auto/matched-mem.tsv")
    grouped=["tx-auto/"+name+".tsv" for name in ("one","eight","grouped-mem")]
    identical(*grouped)
    compare=runpy.run_path(str(path_for("tx-auto/verify.py")))
    assert compare["inspect"](path_for("tx-auto/canonical.tsv"),"canonical")==(228,235)
    assert compare["inspect"](path_for("tx-auto/matched.tsv"),"matched")==(224,229)
    assert compare["inspect"](path_for("tx-auto/one.tsv"),"grouped")==(14,235)
    compare["verify"](path_for("tx-auto/canonical.tsv"),path_for("tx-auto/matched.tsv"),*map(path_for,grouped))

def grouped_example(folder, total, roots, layout, units):
    stock = "run" if folder == "first-query" else "stock"
    direct = identical(*(f"{folder}/{label}.log" for label in (stock,"matched","matched-eight")))
    grouped = identical(*(f"{folder}/{label}.log" for label in ("one","eight","mem")))
    audit = contains(folder+"/audit.log",f"verified={units} leaves=0 linked={units} ",
                     "groups=1 refused=0","group-proof ","read-proof ")
    contains(folder+"/lower.log", layout)
    contains(folder+"/plans.log","specializations: 1")
    assert load(folder+"/tests.screen").count("groups=1 refused=0") == roots
    for mode in ("release","guarded"):
        prefix = "grouped-" if folder == "first-query" else ""
        passed(f"{folder}/{prefix}{mode}.log", total)
        assert load(f"{folder}/{mode}-link.log").count(layout) == 1
    return direct, grouped, [row.split() for row in audit.splitlines() if row.startswith("read-proof ")]

def first_query():
    doc = load("proposal/README.md")
    examples = re.findall(r"^```blood\n(.*?)\n```",doc,re.M|re.S)
    query = re.search(r"^```graphql\n(.*?)\n```",doc,re.M|re.S)[1]
    program = contains("first-query/forum/main.blood",indent(examples[0],"    "),examples[1],examples[2],
                       'query: "'+query+'"')
    assert program.count("dataloader.load(") == 1
    assert indent(examples[3].partition("    //")[0],"    ") in program
    # The cross-package extracts use additional whitespace for readability.
    def excerpt(source, text):
        def compact(s):
            return re.sub(r"\s|//[^\n]*","",s)
        assert compact(text) in compact(load(source)), source
    domain, web = examples[4].split("// web.Live:")
    excerpt("application/domain/users.blood", domain)
    excerpt("application/web/blog.blood", web.partition("\n")[2])
    excerpt("application/directory/reviewers.blood", examples[5])
    excerpt("application/web/blog.blood", examples[6])
    excerpt("application/report/main.blood", examples[7])
    excerpt("application/directory/hints.blood", examples[9])
    excerpt("transaction/demo/store.blood", examples[10])
    contains("first-query/build.log","ok: built forum.main")
    for mode in ("release","guarded"):
        passed(f"first-query/{mode}.log",5)
    single, shared, proof = grouped_example("first-query",5,2,
        "sources=1 suspensions=1 group=272 B state=16 B",1880)
    assert len(proof) == 1 and proof[0][-3] == "direct"
    contains("first-query/lower.log","Blog.Compiled.execute mask=4","forum.Blog.Live forum.Users.Policy forum.Users.Live")
    prefix = "checks=10 groups="
    assert single.startswith(prefix+"1|2|1|9|1|2|1|9 ") and shared.startswith(prefix+"1,2,9 ")
    assert single.split(" ",2)[2] == shared.split(" ",2)[2]
    response = json.loads(shared.split(" ",2)[2])
    assert response["data"] == {"feed":[{a:{"name":f"east:{i}"} for a in ("by","again")}
                                          for i in (1,2,1)]+[None,None]}
    expected = {"errors":[{"path":["feed",i,alias],"locations":[{"line":1,"column":query.index(alias+":")+1}],
                          "message":message,"extensions":{"code":code}}
                        for alias in ("by","again") for i,code,message in (
                            (3,"FORBIDDEN","Forbidden"),(4,"NOT_FOUND","User not found"))]}
    assert errors(response) == errors(expected)
    print("Opening resolver, declarations, repository and query match the program. 5/5 in both native modes; eight reads → one, ten checks and four error paths.")

def readers():
    def failed(folder, tag, mode, total, names):
        text=contains(f"{folder}/{tag}-{mode}.log",
                      f"executed={total} passed={total-len(names)} failed={len(names)} skipped=0 refused=0")
        actual=re.findall(r"^people\.([^\n]+?) \(depth [^\n]+\n  fail cases=",text,re.M)
        assert sorted(actual) == sorted(names), (folder,tag,mode,actual)

    base="sources"
    helper="sources/variants/installed"
    for folder,total in ((base,7),(helper,8)):
        direct,grouped,proofs=grouped_example(folder,total,total-3,"sources=3 suspensions=3",574)
        assert len(proofs)==3
        assert {line[-3] for line in proofs}=={"parameter" if folder==helper else "direct"}
        sites={(p[1],p[4]) for p in proofs}
        assert len(sites)==(1 if folder==helper else 2)
        assert len({p[-1] for p in proofs})==2
        expected=[]
        for order in ("false","true"):
            for route in ("forwarded","archive","rewrapped","reinstalled"):
                if route=="rewrapped" and folder==base:
                    continue
                one="limited" if route in ("archive","reinstalled") else "allowed"
                both="52,52,52,52"
                if route=="archive":
                    both="52,252,52,252" if order=="false" else "252,52,252,52"
                expected.append(f"{route} direct-first={order} one={one} two={both}")
        assert grouped.splitlines()==expected
        assert direct==grouped.replace("one=limited","one=allowed")
        for mode in ("release","guarded"):
            failed(folder,"control",mode,total,[
                "current and archived balances cannot both fit one key credit",
                "two independent stateless installations need two credits for account 42"])
    contains(base+"/build.log","ok: built people.main")
    for name,reason in (("missing-direct","an inspection report is required"),
                        ("unrelated-direct","group missing from the inspection report")):
        contains(f"{base}/{name}-before.log","group accounts:","sources=3 suspensions=3")
        contains(f"{base}/{name}.log","refused: "+reason)
    contains(helper+"/wrapper_tests.blood","a second directory over the original balance reader still costs one credit")
    contains(helper+"/repository.blood","dataloader.load(id, fetch)")
    contains(helper+"/before.log","unidentified source","groups=1 refused=1")

    folder="fetch-target"
    contains(folder+"/build.log","ok: built people.main")
    direct,grouped,proofs=grouped_example(folder,7,4,"sources=4 suspensions=5 group=1024 B state=48 B",578)
    cases=[("current",1,[52,52,52]),("archive-last",2,[52,52,252]),("archive-first",2,[252,52,52]),
           ("two-expressions",2,[52,52,52]),("combined",4,[52,52,52,52,252,52])]
    assert grouped.splitlines()==[f"{name} credits={n} values={','.join(map(str,values))} one-less=limited"
                                  for name,n,values in cases]
    assert direct==grouped.replace("one-less=limited","one-less=allowed")
    assert {p[-3] for p in proofs}=={"parameter"}
    current,alias,archive,first,second=proofs
    assert current[:-2]==alias[:-2]==archive[:-2]
    assert current[-2]!=alias[-2] and current[-1]==alias[-1]!=archive[-1]
    assert first[1]==second[1] and first[4]!=second[4] and first[-2:]==second[-2:]
    assert first[-1]==current[-1]
    assert len({(p[1],p[4],p[5],p[-1]) for p in proofs})==4
    contains(folder+"/before.log","unidentified source","groups=1 refused=1")
    contains(folder+"/adapter-lower.log","sources=4 suspensions=5")
    for mode in ("release","guarded"):
        independent="two independent reads with one forwarded callback still spend two credits"
        failed(folder,"control",mode,7,[independent,
            "a reader pays once for each of four independent account answers",
            "account 42 has a different archived balance through the same installed helper"])
        failed(folder,"adapter",mode,7,[independent,
            "two methods passing the current directory to one helper share one credit"])
        contains(f"{folder}/adapter-{mode}-link.log","sources=4 suspensions=5")
    for variant,reason in (("forwarded","forwarded fetch has no installed read binding"),
                           ("wrapped","wrapped fetch parameter has no verified source identity"),
                           ("capture","unresolved or nonterminal fetch parameter"),
                           ("indirect","unresolved or nonterminal fetch parameter"),
                           ("schedules","unresolved or nonterminal fetch parameter")):
        root="sources" if variant in ("wrapped","forwarded") else folder
        path=f"{root}/variants/{variant}/"
        load(path+"repository.blood")
        contains(path+"audit.log",reason,"  ! people/repository.blood:","refused=1")
    for name,reason in (("absent","an inspection report is required"),
                        ("unrelated","group missing from the inspection report"),
                        ("lost","unverified fetch for this group and expression"),
                        ("swapped","IR and BIR disagree on the resolved fetch target"),
                        ("merged","unidentified read site")):
        contains(f"{folder}/{name}.log","refused: "+reason)
    print("Account 42: 6 stateless, 8 installed-helper and 5 fetch-target outcomes; 7/7, 8/8 and 7/7 grouped. Five callback and seven inspection failures verified.")

def lists_and_sources():
    for mode in ("release","guard"):
        passed(f"key-check/{mode}.log",4)
    bad=load("key-check/people/main.blood")
    good=load("key-check/variants/pure/main.blood")
    assert bad[bad.index("@derive"):]==good[good.index("@derive"):]
    contains("key-check/prior.log","screened people:people.report","groups=2 refused=0")
    contains("key-check/audit.log","refused people:people.report","people:people.normalize",
             "nested group","groups=2 refused=1")
    contains("key-check/pure.log","screened people:people.report","groups=1 refused=0")
    contains("key-check/lower.log","group report: people.report people.Accounts.Live","sources=1 suspensions=1")
    for case,total in (("safe-cases",17),("admission",8),("flow-probes",11)):
        contains(f"{case}/first-context.log","dataloader:dataloader.dispatch",f"groups={total} refused={total}")
    print("Reentrant key comparison refused; pure variant accepted. Previously safe callbacks retained.")
    contains("ergonomic/before.log","executed=7 passed=5 failed=2")
    for log in ("review","guard"):
        passed(f"ergonomic/{log}.log",7)
    contains("ergonomic/unlowered.log","posts=3 checks=6 dispatches=2|2|1|9|1")
    contains("ergonomic/web.units","selected=19 linked=1885")
    contains("ergonomic/report.units","selected=15 linked=1339")
    for log in ("release","guard"):
        passed(f"joined-final/{log}.log",16)
    contains("joined-final/post.units","selected=127 linked=2089")
    nested=runpy.run_path(str(path_for("joined-final/verify.py")))
    red,_=nested["read"](path_for("nested-stock/red.tsv"))
    identical(*(f"joined-final/{s}.tsv" for s in ("one","eight","memory")))
    nested["verify"](path_for("joined-final/one.tsv"),red)
    sql=runpy.run_path(str(path_for("sqlite-stop/verify.py")))["inspect"]
    identical("sqlite-stop/matched.log","sqlite-stop/match-mem.log")
    identical("sqlite-stop/one.log","sqlite-stop/eight.log","sqlite-stop/mem.log")
    assert sql(path_for("sqlite-stop/matched.log"),False)==sql(path_for("sqlite-stop/one.log"),True)
    contains("sqlite-stop/sample.screen","verified=5643 ","callables=180 incoming=184","groups=1 refused=0")
    contains("foreign-probe/ordinary.log","implementations: exit=0")
    report=contains("foreign-probe/inspected.log","verified=1305 ","refused client:client.magnitudes",
                    "sources=0 cuts=0","groups=3 refused=2")
    assert report.count("opaque foreign call abs")==2
    contains("foreign-input/snap.screen","verified=559 ","groups=1 refused=0")
    contains("foreign-input/snap.lower.log","sources=1 suspensions=1")
    assert load("foreign-input/matched.log").strip()=="snapshot: values=20,10,20 dispatches=3"
    assert identical(*(f"foreign-input/{f}.log" for f in ("one","eight","mem"))).strip()==\
        "snapshot: values=20,10,20 dispatches=1"
    assert "dispatches=1" in identical(*(f"driversafe/{s}.log" for s in ("one","eight","mem")))
    contains("driversafe/singleton.log","dispatches=5")
    contains("driversafe/installed.screen","groups=3 refused=0")
    contains("driversafe/layer-only-refusal.log","non-scalar or oversized capture chain")
    contains("stability/matched.log","before=10 again=20 fresh=20 calls=3 writes=1")
    contains("stability/grouped.log","before=10 again=20 calls=2 writes=1","before=10 again=10 fresh=20 calls=2 writes=1")
    contains("cross-report/matched.log","checks=5 groups=1|2|1|9")
    contains("cross-report/grouped.log","checks=5 groups=1,2,9")
    contains("composite/grouped.log","four rows: calls=1 distinct keys=3")
    providers=contains("providers-new/providers.log","shared=true","shared=false")
    for line in providers.splitlines():
        if line.startswith("shared="):
            assert ("fetches=1" if line.startswith("shared=true") else "fetches=2") in line
            assert "guards=2 policies=4" in line
    contains("site-id/audit.log","verified=557 ","groups=2 refused=0")
    contains("site-id/lower.log","sources=2 suspensions=3","sources=2 suspensions=2")
    assert load("site-id/tests.screen").count("groups=1 refused=0")==3
    output="one credit: alias=allowed archive=limited; two credits: archive=allowed; prices=224,222,224\n"
    assert identical(*(f"site-id/{s}.log" for s in ("one","eight","mem")))==output
    assert identical("site-id/stock.log","site-id/matched.log")==output.replace("limited","allowed")
    for variant in ("ref","branch"):
        folder="site-id/variants/"+variant+"/"
        assert load(folder+"main.blood").count("dataloader.load(key, rows)")==2
        contains(folder+"audit.log","groups=2 refused=0")
        contains(folder+"lower.log","sources=2 suspensions=")
        assert identical(*(folder+s+".log" for s in ("grouped","eight","mem")))==output
        identical(folder+"matched.log","site-id/matched.log")
    for log in ("single","eight"):
        rows=load(f"validated/{log}.log").splitlines()
        assert len(rows)==11
        assert "batches=1 keys=3 checked=10000" in rows[0] and "batches=313 keys=10000" in rows[2]
        assert rows[-1].endswith("elapsed=20ms")
    print("Web/CLI helpers, unlowered control, 16 nested tests, isolation, stability, callbacks and SQLite (24 → 3) checked.")

def public_baseline():
    # Recorded `git ls-tree -r 3f7022e -- graphql dataloader`. The standalone
    # public benchmark uses the runtime sources and manifests, without test files.
    files={}
    for line in load("public-cost/public.tree").splitlines():
        kind,name=line.split("\t")
        if name.endswith(".blood") and not name.endswith("_tests.blood"):
            files[name]=kind.split()[-1]
    actual={str(p.relative_to(ROOT/"public-cost")) for pkg in ("graphql","dataloader")
            for p in (ROOT/"public-cost"/pkg).glob("*.blood")}
    assert len(files)==17 and actual==files.keys()
    for name,blob in files.items():
        data=path_for("public-cost/"+name).read_bytes()
        assert hashlib.sha1(b"blob %d\0"%len(data)+data).hexdigest()==blob,name
    contains("public-cost/build.log","ok: built timing.main")
    contains("public-cost/aligned.log","Matching target and flags; combining 29 modules, retaining 17 objects")
    contains("owner-cost/cost.screen","verified=1935 ","groups=2 refused=0")
    manifests=[load(p).splitlines()[:6] for p in
               ("public-cost/deferred-ir/MANIFEST.txt","owner-cost/cost-ir/MANIFEST.txt","dispatch-owner/MANIFEST.txt")]
    assert len(manifests[0])==6 and manifests[0]==manifests[1]==manifests[2]
    print("17 public runtime and manifest files match the recorded Git tree at 3f7022e.")

def price(tag):
    base=("dispatch-owner/" if tag=="updated" else "owner-cost/")+tag
    measurements=defaultdict(lambda:defaultdict(list))
    logged=contains(base+".log","verified exact JSON: 40").splitlines()[1:]
    assert len(logged)==10
    response_sizes=defaultdict(set)
    for row in csv.DictReader(load(base+".csv").splitlines()):
        key=tuple(row[k] for k in ("kind","size","unique","cost"))
        response_sizes[key].add(int(row["response_bytes"]))
        rows=measurements[key][row["mode"]]
        assert int(row["round"])==len(rows)
        assert int(row["qps"])==round(1e9*int(row["n"])/int(row["ns"]))
        fields={"plain":0,"sibling":2,"cousin":2}.get(key[0],1)
        count=fields*int(key[1])
        grouped=row["mode"] in ("legacy","grouped")
        assert int(row["fetches"])==(int(count>0) if grouped else count)
        assert int(row["keys"])==(min(int(key[2]),count) if grouped else count)
        rows.append(tuple(int(row[s]) for s in ("qps","p95_ns","allocations","bytes","fetches")))
    assert len(measurements)==10
    assert all(len(v)==1 and min(v)>0 for v in response_sizes.values())
    print(base+": median operations/s, p95 ns, allocations: direct, deferred, grouped")
    for key,variants in sorted(measurements.items()):
        assert set(variants)=={"stock","direct","legacy","grouped"}
        assert all(len(rows)==17 for rows in variants.values())
        kind,n,u,cost=key
        summary=f"{kind:8} n={int(n):4} u={int(u):4} delay={int(cost):5}"
        medians={k:tuple(map(median,zip(*variants[k]))) for k in ("direct","legacy","stock","grouped")}
        for mode,(qps,p95,alloc,size,calls) in medians.items():
            summary+=f" {mode}: {qps:6}/s {p95/1000:6.1f}us {alloc:4}a {size/1024:7.1f}KiB {calls}f;"
        assert summary in logged,summary
        wins=sum(g[0]>d[0] for g,d in zip(variants["grouped"],variants["legacy"],strict=True))
        if tag=="paired":
            assert wins==(0 if kind=="plain" or n=="1" else 17)
        if tag=="updated":
            expected_wins = {("plain","20","20"):3,("feed","1","1"):3,
                             ("feed","20","20"):16,("feed","100","100"):16,
                             ("feed","1000","1000"):15}
            assert wins == expected_wins.get((kind,n,u),17)
        print(" ".join(key), *(medians[k][:3] for k in ("direct","legacy","grouped")),f"won {wins}/17 vs deferred")
    return response_sizes

def portable():
    fixtures=runpy.run_path(str(path_for("evidence-tools/replay.py")))["FIXTURES"]
    lines=load("evidence-tools/replay.log").splitlines()
    assert lines[0].startswith("blood 0.0.19 ") and len(lines)==len(fixtures)+1==20
    for line,(name,(count,_)) in zip(lines[1:],fixtures.items(),strict=True):
        if name=="stop-stock":
            assert line=="stop-stock: 167/171 in both modes; reproduced the four expected failures without grouping."
        elif name=="site-id":
            assert line.startswith("site-id: 5/6 in both modes; reproduced missing key accounting")
        elif name=="sources":
            assert line.startswith("sources: 5/7 and 6/8 with an installed helper in both modes;")
        elif name=="fetch-target":
            assert line.startswith("fetch-target: 4/7 in both modes;")
        elif name=="dispatch-owner":
            assert line.startswith("dispatch-owner: 4/7 in both modes; reproduced the singleton failures")
        elif name=="tx-auto":
            assert line.startswith("tx-auto: 4/11 in both modes; reproduced the seven grouping failures")
        else:
            assert line.startswith(f"{name}: {count}/{count} release + guarded; check, lint, build succeeded;")
    print(f"{len(fixtures)} stock Blood workspaces replayed, including the expected grouping, migration, cancellation and source-identity failures.")

def owners():
    paths=["owner-stop/primary.mem","owner-stop/control.mem","owner-stop/batch.mem","final-feed/handle.mem",
           "final-root/handle.mem","final-wide/handle.mem","sqlite-stop/sample.mem","sqlite-stop/match.mem",
            "phase-model/phases.mem","phase-model/nested.mem","application/web.mem","application/cli.mem",
            "phase-model/standalone.mem","transaction/transaction.mem","tx-auto/canonical.mem","site-id/identity.mem",
            "tx-auto/matched.mem","tx-auto/grouped.mem","key-check/key.mem",
            "site-id/variants/ref/identity.mem","site-id/variants/branch/identity.mem","dispatch-owner/dispatch.mem",
            "foreign-input/snapshot.mem","first-query/query.mem","sources/sources.mem",
            "sources/variants/installed/identity.mem","fetch-target/identity.mem",
           "driversafe/installed.mem","stability/proof.mem","joined-final/nested.mem",
           "providers-new/providers.mem","composite/grouped.mem"]
    for case in ("array","vector"):
        folder=f"checked-facts/{case}-gen/"
        for engine in ("release","guarded"):
            assert "executed=8 passed=8 failed=0" in load(folder+engine+".log")
        contains(folder+"post14.units","selected=44 ")
        contains(f"checked-facts/{case}/proof14.log","verified=1415 ","typed cases=2 emitted local=receipt")
        for file in ("main.blood","cancel.blood"):
            identical(folder+"cli/"+file,f"checked-facts/{case}-r14/cli/"+file)
        paths.extend(folder+name+".mem" for name in ("normal","cancel","limit"))
    for path in paths:
        mem=load(path)
        assert "in use at exit: 0 bytes in 0 blocks" in mem and "ERROR SUMMARY: 0 errors" in mem,path
        a,f=re.search(r"([\d,]+) allocs, ([\d,]+) frees",mem).groups()
        assert a==f,path
    for name in ("group","match"):
        contains(f"owner-stop/{name}-evidence.mem","definitely lost: 0 bytes","indirectly lost: 0 bytes",
                 "possibly lost: 0 bytes","still reachable: 73,728 bytes","std.rt.pool_start_init_body","ERROR SUMMARY: 0 errors")
    for name in ("grouped","stock"):
        mem=load(f"validated/{name}.mem")
        assert "definitely lost: 0 bytes" in mem and "possibly lost: 576 bytes in 2 blocks" in mem
    contains("checked-facts/array/blocked14.log","requires a typed cancellation drop")
    contains("checked-facts/corrupt/proof14.log","refused: receipt is [str;3]")
    contains("stale-pair/stale14.log","refused: 1 changed definitions")
    contains("proof-seal/rejected11.log","unverified DataLoader implementation")
    contains("origin/rejected-forged.log","the compiler supplies the source identity")
    contains("safe-cases/review14.screen","groups=17 refused=13")
    contains("admission/after14.screen","groups=8 refused=7")
    contains("flow-probes/check14.log","groups=11 refused=8","screened client:client.safe_callback","refused client:client.unsafe_fetch")
    print(f"2 typed fixtures, {len(paths)} zero-byte reports. Two full runs retain 73,728 bytes; timeout controls each show 576 bytes possibly lost.")

def links():
    count=0
    for file in [ROOT/"README.md", *sorted((ROOT/"proposal").glob("*.md"))]:
        text=load(str(file.relative_to(ROOT)))
        for target in re.findall(r"\]\(([^)]+)\)",text):
            if target.startswith("https://"):
                continue
            path,_,anchor=unquote(target).partition("#")
            location=(file.parent/path).resolve() if path else file.resolve()
            name=str(location.relative_to(ROOT))
            # The assembler imports reference chapters and license files
            # from the pinned upstream checkouts. Check those in the bundle.
            if file.parent == ROOT:
                if (ROOT/"SHA256SUMS").is_file():
                    assert location.is_file(), (file,target)
            else:
                assert path_for(name).is_file(),(file,target)
            if anchor:
                headings=re.findall(r"^#+ (.+)$",load(name),re.M)
                assert anchor in [re.sub(r"[^\w\- ]","",h.lower()).replace(" ","-") for h in headings],target
            count+=1
    print(f"{count} local links and anchors resolve.")
    page=path_for("index.html").read_bytes().decode("utf-8")
    main, embedded=page.split('<script type="application/json" id="files">')
    files=json.loads(embedded.split("</script>",1)[0])
    assert set(files)==set(re.findall(r'data-source="([^"]+)"',main))
    anchors=re.findall(r' id="([^"]+)"',main)
    assert len(anchors)==len(set(anchors))
    references=re.findall(r'href="#([^"]+)"',main)
    assert set(references)<=set(anchors)
    for name,body in files.items():
        assert not Path(name).is_absolute() and ".." not in Path(name).parts
        assert body.encode("utf-8")==path_for(name).read_bytes(),name
    print(f"Offline reader: {len(files)} embedded files match the originals; {len(references)} internal links resolve.")

def verify():
    if not __debug__:
        raise RuntimeError("Use Python with assertions enabled")
    compare()
    surface()
    batch()
    dispatch()
    phases()
    application()
    first_query()
    readers()
    transactions()
    lists_and_sources()
    public_baseline()
    assert price("compared")==price("paired")==price("updated")
    portable()
    owners()
    links()

if __name__=="__main__":
    verify()
