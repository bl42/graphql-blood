"""Alternate two revisions on one Linux CPU, checking every sample's exact JSON."""
import argparse
import csv
import io
import os
from pathlib import Path
from statistics import median
import subprocess as sp
import tarfile
import tempfile

import engines
import run

CASES = [("titles","blood",13000), ("repeated","blood",8000),
         ("repeated","blood-loader",8000), ("unique","blood-loader",5000),
         ("hello","blood",100000)]


def build(rev, directory, fixture=None):
    sha = sp.check_output(["git","rev-parse","--verify","--end-of-options",rev+"^{commit}"], text=True).strip()
    source = directory.with_suffix(".src")
    archive = sp.check_output(["git","archive",sha,"graphql","dataloader","plugins","examples","workspace.blood","package.lock"])
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(source, filter="data")
    original = run.ROOT
    try:
        run.ROOT = source
        run.build_native(directory, fixture=fixture)
    finally:
        run.ROOT = original
    return sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("candidate", nargs="?", default="HEAD")
    parser.add_argument("--cpu",type=int,default=max(os.sched_getaffinity(0)))
    parser.add_argument("--rounds",type=int,default=24)
    parser.add_argument("--csv",type=Path,required=True)
    args = parser.parse_args()
    if args.rounds < 2 or args.rounds % 2:
        parser.error("use a positive even number of rounds")
    with tempfile.TemporaryDirectory() as work, args.csv.open("x",newline="") as output:
        dirs = [Path(work)/name for name in ("base","candidate")]
        # Use identical benchmark code that only requires the base API.
        base = sp.check_output(["git","rev-parse","--verify","--end-of-options",args.base+"^{commit}"], text=True).strip()
        archive = sp.check_output(["git","archive",base,"benchmarks/native"])
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(work, filter="data")
        fixture = Path(work)/"benchmarks/native"
        revisions = [build(rev,d,fixture) for rev,d in zip([args.base,args.candidate],dirs)]
        writer = csv.writer(output,lineterminator="\n")
        writer.writerow(["revision","case","mode","round","cpu","iterations","elapsed_ns"])
        for case,mode,count in CASES:
            size,distinct,cost,*_ = engines.CASES[case]
            query,expected = engines.fixture(case)
            cmd,env = run.command(args.cpu,mode,size,distinct,cost,False,"engine",False)
            samples = [[],[]]
            for i in range(args.rounds):
                for index in (i%2,1-i%2):
                    warm,elapsed,body = sp.check_output([*cmd,query,str(count//5),str(count)],
                        cwd=dirs[index],env=env,text=True,timeout=60).splitlines()
                    if body != expected or min(int(warm),int(elapsed)) <= 0:
                        raise ValueError((case,mode,i,index))
                    writer.writerow([revisions[index],case,mode,i+1,args.cpu,count,elapsed])
                    samples[index].append(int(elapsed)/count)
            before,after = map(median,samples)
            print(f"{case} {mode}: {before:.1f} -> {after:.1f} ns/op ({after/before-1:+.2%})")


if __name__ == "__main__":
    main()
