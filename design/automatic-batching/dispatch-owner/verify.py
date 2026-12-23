"""Check the location of a stop when two independent read sources are ready."""
import itertools
import json
from pathlib import Path
import sys


def query(warm, reverse):
    live = "by:author{name}"
    history = "old:reviewer{name}"
    fields = [history, live] if reverse else [live, history]
    return "{" + ("seed:user(id:1){name} " if warm else "") + \
        "p:page{list:picks{" + " ".join(fields) + " again:author{name} copy:reviewer{name}}}}"


def inspect(path, broken=False):
    cases = list(itertools.product((4, 8, 16), (False, True), (False, True), range(1, 5)))
    wrong = []
    rows = path.read_text().splitlines()
    assert len(rows) == len(cases), (path, len(rows))
    for i, ((width, warm, reverse, mode), line) in enumerate(zip(cases, rows, strict=True)):
        n, operation, dispatches, status, body = line.split("\t")
        assert (int(n), operation, status) == (i, query(warm, reverse), "200")
        calls = dispatches.split("|")
        if warm:
            assert calls.pop(0) == "live:a:1"
        live = "live:a:2" if warm else "live:a:1,2"
        old = "old:a:1,2"
        stop_live = mode in (1, 3)
        fired = live if stop_live else old
        assert calls[-1] == fired and set(calls) <= {live, old} and len(calls) == len(set(calls))
        if width == 4:
            order = [old, live] if reverse else [live, old]
            assert calls == order[:order.index(fired)+1]
        # Index 0 is absent, 1 cannot load and 2 is absent. With a seed,
        # live(1) at index 3 is already complete. The archive is independent.
        owner = ["p", "list", 4 if warm and stop_live else 3, "by" if stop_live else "old"]
        reply = json.loads(body)
        assert set(reply) == {"data", "errors"} and reply["data"] is None
        stopped = [e for e in reply["errors"] if e["extensions"]["code"] == "OPERATION_CANCELLED"]
        assert len(stopped) == 1 and stopped[0]["message"] == "Operation cancelled"
        if stopped[0]["path"] != owner:
            wrong.append((i, owner, stopped[0]["path"]))
        for error in reply["errors"]:
            key = error["path"][-1]
            assert error["locations"] == [{"line": 1, "column": operation.index(key+":")+1}]
        others = [e for e in reply["errors"] if e not in stopped]
        denied = [] if width == 4 and reverse and not stop_live else ["by"]
        if width == 16:
            denied.append("again")
        assert [e["path"] for e in others] == [["p", "list", 1, key] for key in denied], (i, body, denied)
        assert all(e["extensions"]["code"] == "FORBIDDEN" and e["message"] == "Forbidden" for e in others)
    if broken:
        assert wrong
    else:
        assert not wrong, wrong
    return wrong


if __name__ == "__main__":
    for name in sys.argv[1:]:
        inspect(Path(name))
        print(f"{name}: 48/48 dispatch cancellations located at the first waiter of the affected source.")
