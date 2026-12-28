"""Alternate two revisions on one Linux CPU, checking every sample's exact JSON."""
import argparse
import csv
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess as sp
import tarfile
import tempfile

import engines
import run

CASES = [("titles","blood",13000), ("repeated","blood",8000),
         ("repeated","blood-loader",8000), ("unique","blood-loader",5000),
         ("hello","blood",100000)]


def build(rev, directory, fixture=None, lto=None, *, standalone=False, compiler="blood"):
    sha = sp.check_output(["git","rev-parse","--verify","--end-of-options",rev+"^{commit}"], text=True).strip()
    source = directory.with_suffix(".src")
    paths = ["graphql","dataloader"]
    if not standalone:
        paths += ["plugins","examples","workspace.blood","package.lock"]
    archive = sp.check_output(["git","archive",sha,*paths], cwd=run.ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(directory if standalone else source, filter="data")
    if standalone:
        # .Blood pins follow the compiler. Leave unrelated plugins and examples
        # out of both builds when comparing revisions across toolchain releases.
        shutil.copytree(fixture,directory/"bench")
        (directory/"workspace.blood").write_text("""Workspace {
    members: ["graphql","dataloader","bench"]
    grants: [
        Grant { via: ["http", "schedule"], caps: [.Clock] }
        Grant { via: ["http", "tls"], caps: [.Fs] }
        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
    ]
}
""")
        sp.run(["blood","pkg","lock"],cwd=directory,check=True)
        flags = ["--lto",lto] if lto else []
        sp.run(["blood","build","bench.main","--release",*flags,"-o","server"],cwd=directory,check=True)
        return sha
    original = run.ROOT
    try:
        run.ROOT = source
        run.build_native(directory, fixture=fixture, lto=lto, compiler=compiler)
    finally:
        run.ROOT = original
    return sha


def runners(directory, compiler="blood"):
    """Inspect compiler output for the common fixture; this is a diagnostic, not a timing gate."""
    sp.run([compiler,"build","bench.main","--release","--emit","ir","-o","ir"], cwd=directory,check=True)
    bodies = {"Direct": [], "Loaded": [], "Timed": []}
    pattern = re.compile(r"^define [^\n]*?@blood\$bench_bench\.(Direct|Loaded|Timed)\.Runner_[^\n]+\n.*?^\}", re.M|re.S)
    stream_methods = set()
    for shard in (directory/"ir").glob("*.ll"):
        text = shard.read_text()
        for name in re.findall(r"^define .*?@blood\$graphql_graphql\.([A-Za-z0-9_.]+)", text, re.M):
            if re.search(r"stream|patch|live_turn|list_delivery|read_rows|advance_lists|resume_live", name, re.I):
                stream_methods.add(name)
        for match in pattern.finditer(text):
            bodies[match[1]].append(re.sub(r"[a-f0-9]{16,}", "HASH", match[0]))
    print(directory.name, "named GraphQL stream definitions:", sorted(stream_methods))
    return bodies


def runner_body(definition):
    """Compare instructions separately from linkage and bounds trap source locations."""
    body = re.sub(r"^define (hidden|internal|available_externally) ", "define ", definition)
    return re.sub(r"(__blood_trap_bounds\(ptr @\.site_\.fn_HASH_)\d+", r"\1SITE", body)


def ordinary_fixture(fixture):
    """Keep identical engine/profile code but remove every reference to reactor and worker entry points."""
    source = fixture / "main.blood"
    text = source.read_text()
    text = text[:text.index("priv struct Read {")] + text[text.index("@derive(graphql.Api)"):]
    text = text[:text.index("priv layer Workers(")] + text[text.index("// Profile in process"):]
    text = text[:text.index("        if args.len() != 6 { return 1 }")] + "    }\n    1\n}\n"
    text = "".join(line for line in text.splitlines(keepends=True) if "Timed.Live" not in line)
    if "ReactorApi" in text or "Timed." in text or "serve_" in text:
        raise ValueError("expected the synchronous benchmark fixture")
    source.write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("candidate", nargs="?", default="HEAD")
    parser.add_argument("--cpu",type=int,default=max(os.sched_getaffinity(0)))
    parser.add_argument("--rounds",type=int,default=24)
    parser.add_argument("--lto", choices=("off", "thin", "full"), help="apply the same link-time optimization mode to both builds")
    parser.add_argument("--csv",type=Path,required=True)
    parser.add_argument("--base-blood", type=Path, help="compiler executable for the base revision's locked workspace")
    parser.add_argument("--inspect-runners",action="store_true",help="compare generated LLVM runner definitions ignoring long hexadecimal identifiers")
    parser.add_argument("--ordinary-only",action="store_true",help="exclude reactor and worker entry points from both executables")
    parser.add_argument("--standalone",action="store_true",help="build only graphql, dataloader and the base fixture with the running compiler's packages")
    args = parser.parse_args()
    if args.standalone and not args.ordinary_only:
        parser.error("--standalone requires --ordinary-only")
    if args.standalone and args.base_blood:
        parser.error("--standalone uses the same compiler and packages for both revisions")
    if args.lto and args.inspect_runners:
        parser.error("runner inspection compares pre-link IR; run it separately without --lto")
    if args.rounds < 2 or args.rounds % 2:
        parser.error("use a positive even number of rounds")
    with tempfile.TemporaryDirectory() as work, args.csv.open("x",newline="") as output:
        dirs = [Path(work)/name for name in ("base","candidate")]
        # Use identical benchmark code that only requires the base API.
        base = sp.check_output(["git","rev-parse","--verify","--end-of-options",args.base+"^{commit}"], text=True).strip()
        archive = sp.check_output(["git","archive",base,"benchmarks/native"], cwd=run.ROOT)
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(work, filter="data")
        fixture = Path(work)/"benchmarks/native"
        if args.ordinary_only:
            ordinary_fixture(fixture)
        compilers = [args.base_blood.resolve() if args.base_blood else "blood", "blood"]
        revisions = [build(rev,d,fixture,args.lto,standalone=args.standalone,compiler=compiler)
                     for rev,d,compiler in zip([base,args.candidate],dirs,compilers)]
        if args.standalone and (dirs[0]/"package.lock").read_bytes() != (dirs[1]/"package.lock").read_bytes():
            raise ValueError("different standalone dependencies")
        for d in dirs:
            binary = (d/"server").read_bytes()
            print(d.name, len(binary), "bytes, sha256:", hashlib.sha256(binary).hexdigest())
        if args.inspect_runners:
            left, right = map(runners, dirs, compilers)
            for name, bodies in left.items():
                if args.ordinary_only and name == "Timed":
                    if bodies or right[name]:
                        raise ValueError("unexpected reactor runner")
                    continue
                print(name, len(bodies), len(right[name]), "matching normalized runner definitions:",
                      bool(bodies) and sorted(bodies) == sorted(right[name]))
                print(name, "matching after ignoring linkage and bounds trap sites:",
                      bool(bodies) and sorted(map(runner_body,bodies)) == sorted(map(runner_body,right[name])))
        writer = csv.writer(output,lineterminator="\n")
        writer.writerow(["revision","case","mode","round","cpu","iterations","elapsed_ns"] + (["lto"] if args.lto else []))
        for case,mode,count in CASES:
            size,distinct,cost,*_ = engines.CASES[case]
            query,expected = engines.fixture(case)
            trace,env = run.command(args.cpu,mode,size,distinct,cost,True,"engine",False)
            reads = [] if case in ("hello","titles") else ([distinct] if mode.endswith("-loader") else [1]*size)
            profile = ["./server","profile","loader" if mode.endswith("-loader") else "direct",
                       str(size),str(distinct),"100",query]
            for d in dirs:
                events = sp.check_output([*trace,query,"1"],cwd=d,env=env,text=True,timeout=60).splitlines()
                if events[-1] != expected or list(map(int,events[:-2])) != ([0]+reads)*2:
                    raise ValueError((case,mode,d.name,"wrong author reads or JSON"))
                print(case,mode,d.name,sp.check_output(profile,cwd=d,text=True).strip())
            cmd,env = run.command(args.cpu,mode,size,distinct,cost,False,"engine",False)
            samples = [[],[]]
            for i in range(args.rounds):
                for index in (i%2,1-i%2):
                    warm,elapsed,body = sp.check_output([*cmd,query,str(count//5),str(count)],
                        cwd=dirs[index],env=env,text=True,timeout=60).splitlines()
                    if body != expected or min(int(warm),int(elapsed)) <= 0:
                        raise ValueError((case,mode,i,index))
                    writer.writerow([revisions[index],case,mode,i+1,args.cpu,count,elapsed] + ([args.lto] if args.lto else []))
                    samples[index].append(int(elapsed)/count)
            before,after = map(median,samples)
            print(f"{case} {mode}: {before:.1f} -> {after:.1f} ns/op ({after/before-1:+.2%})")


if __name__ == "__main__":
    main()
