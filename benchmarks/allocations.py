"""Profile the typed executor in process, without the HTTP client or listener."""
import argparse
from pathlib import Path
import subprocess as sp
import tempfile

from run import build_native


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sites", choices=["direct", "loader", "cache"],
                        help="show Blood's allocation sites for one mode")
    parser.add_argument("--posts", type=int, default=100)
    parser.add_argument("--authors", type=int, default=10)
    parser.add_argument("--rounds", type=int, default=500)
    parser.add_argument("--query", default="{posts{title author{name}}}")
    args = parser.parse_args()
    if args.posts < 0 or args.authors < 1 or args.rounds < 1:
        parser.error("posts must be nonnegative; authors and rounds must be positive")
    with tempfile.TemporaryDirectory() as tmp:
        build_native(Path(tmp))
        params = [str(args.posts), str(args.authors), str(args.rounds), args.query]
        if args.sites:
            sp.run(["blood", "profile", "bench.main", "--release", "--alloc", "--",
                    "profile", args.sites, *params], cwd=tmp, check=True)
            return
        for mode in ["direct", "loader", "cache"]:
            result = sp.check_output(["./server", "profile", mode, *params], cwd=tmp, text=True)
            print(f"{mode}: {result.strip()}")


if __name__ == "__main__":
    main()
