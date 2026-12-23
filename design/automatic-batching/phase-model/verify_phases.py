"""Check complete responses, authorization counts, effects and backend requests."""
import json
from pathlib import Path
import sys


LIMIT = "OPERATION_LIMIT"
CANCEL = "OPERATION_CANCELLED"
MISSING = "NOT_FOUND"
DENIED = "FORBIDDEN"
UNAVAILABLE = "INTERNAL_SERVER_ERROR"
INVALID = "GRAPHQL_VALIDATION_FAILED"
MESSAGE = {LIMIT: "Operation limit exceeded", CANCEL: "Operation cancelled",
           MISSING: "User not found", DENIED: "Forbidden", UNAVAILABLE: "Try again later",
           INVALID: "Cannot query field unknown on type Receipt."}


def parse(file):
    rows = []
    for line in Path(file).read_text().splitlines():
        case, status, checks, reads, calls, effects, body = line.split("\t")
        assert int(case) == len(rows), case
        if 37 <= int(case) <= 40:
            prefix, total, width = calls.split(":")
            assert prefix == "summary"
            groups = int(total), int(width)
        else:
            groups = [list(map(int, call.split(","))) for call in calls.split("|")] if calls else []
            assert all(8 not in ids for ids in groups), ("denied key", case)
        rows.append((int(status), int(checks), int(reads), groups, effects, json.loads(body)))
    assert len(rows) == 42
    return rows


def error(code, path=None, column=None):
    record = {"message": MESSAGE[code], "extensions": {"code": code}}
    if path is not None:
        record["path"] = path.split(".")
    if column is not None:
        record["locations"] = [{"line": 1, "column": column}]
    return record


def stopped(code=LIMIT, path="first", column=10):
    return {"data": None, "errors": [error(code, path, column)]}


def receipt(v, *aliases):
    current = f"v{v + 1}:1"
    return {"before": f"v{v}:1,v{v}:2,v{v}:1", "after": current,
            **{key: {"name": current} for key in aliases}}


def expected():
    ids = list(range(100, 300))
    data = {"first": {"before": ",".join(f"v0:{i}" for i in ids), "after": "v1:100"}}
    assign = "guard:assign"
    write = assign + "|write:1"
    for width in (200, 32, 32):
        calls = [ids[i:i+width] for i in range(0, len(ids), width)] + [[100]]
        yield (200, 201, 201, calls, write, {"data": data})
    for _ in range(3):
        yield (400, 0, 0, [], "", {"errors": [error(LIMIT)]})
    yield (200, 0, 0, [], "guard:touch|write:1", {"data": {"last": 1}})
    local_null = {"data": {"first": None, "last": 1}}
    latched = {**stopped(DENIED), "extensions": {"stopped": LIMIT}}
    yield (200, 0, 0, [], assign + "|caught:items", stopped())
    yield (200, 0, 0, [], assign + "|caught:items|guard:touch|write:1", local_null)
    yield (200, 2, 0, [], assign + "|caught:keys|caught:keys", latched)
    yield (200, 3, 1, [[3]], assign + "|caught:keys|guard:touch|write:1",
           {**local_null, "errors": [error(UNAVAILABLE, "first", 10)]})
    yield (200, 4, 0, [[1, 2]], assign + "|caught:cancel", stopped(CANCEL))
    yield (200, 5, 1, [[1, 2], [1]], assign + "|caught:cancel|write:1", stopped(CANCEL))
    yield (200, 3, 1, [[1]], assign + "|caught:keys|write:1", stopped())
    yield (200, 2, 0, [], assign + "|caught:keys|late-cancel", stopped())
    phase = [[1, 2], [1], [1]]
    yield (200, 13, 11, phase * 2, write + "|guard:assign|write:2",
           {"data": {"first": receipt(0, "a", "b"), "second": receipt(1, "a")}})
    for checks in (6, 5):
        yield (200, checks, 4, phase[:2], write, stopped(path="first.a", column=51))
    for checks, why in ((5, "keys"), (4, "items")):
        yield (200, checks, 3, phase[:1], write + "|caught:" + why, stopped())
    for checks, why in ((6, "items"), (8, "keys")):
        yield (200, checks, 5, phase, write + "|guard:assign|caught:" + why,
               stopped(path="second", column=55))
    yield (200, 3, 2, [[1, 9, 2]], assign + "|guard:touch|write:1",
           {"data": {"first": None, "last": 1}, "errors": [error(MISSING, "first", 10)]})
    yield (200, 2, 0, [[9]], assign + "|guard:assign|caught:keys",
           {"data": None, "errors": [error(MISSING, "broken", 10), error(LIMIT, "first", 41)]})
    for why in ("window", "frames"):
        yield (200, 0, 0, [], assign + "|caught:" + why + "|guard:touch|write:1", local_null)
    yield (200, 2, 0, [], assign + "|caught:cancel", stopped(CANCEL))
    yield (200, 5, 3, phase[:2], write + "|caught:cancel", stopped(CANCEL))
    yield (200, 6, 5, phase, write + "|guard:touch|write:2",
           {"data": {"first": receipt(0, "a"), "last": 2}})
    yield (400, 0, 0, [], "", {"errors": [error(INVALID, column=32)]})
    yield (200, 4, 2, [[1], [1]], "guard:touch|write:1|guard:assign|caught:keys|write:2|guard:touch|write:3",
           {"data": {"prior": 1, "first": {**receipt(1, "a"), "before": "no hints"}, "last": 3}})
    yield (200, 2, 0, [], assign + "|caught:keys",
           {**stopped(UNAVAILABLE), "extensions": {"stopped": LIMIT}})
    yield (200, 0, 0, [], assign + "|caught:items", stopped())
    yield (200, 2, 0, [], assign + "|caught:keys|caught:keys", latched)
    yield (200, 2, 0, [], assign + "|caught:keys|caught:items", latched)
    yield (200, 2, 0, [], assign + "|caught:keys|late-cancel", stopped(CANCEL))
    yield (200, 2, 0, [], assign + "|caught:cancel", stopped(CANCEL))
    large = {"data": {"first": {"before": "70000 hints", "after": "v1:100"}, "last": 2}}
    def success(width):
        return (200, 70001, 70001, ((70000 + width - 1) // width + 1, width),
                write + "|guard:touch|write:2", large)
    yield success(2048)
    yield (200, 0, 0, (0, 0), assign + "|caught:items|guard:touch|write:1", local_null)
    yield success(512)
    yield (200, 0, 0, (0, 0), assign + "|caught:items", stopped())
    yield (200, 4, 0, [], assign + "|caught:keys|caught:keys", latched)


def verify(control, *runs):
    direct = parse(control)
    for path in runs:
        actual = parse(path)
        for i, (got, want) in enumerate(zip(actual, expected(), strict=True)):
            assert got == want, (path, i, got, want)
            if 37 <= i <= 40:
                assert direct[i][3] == (70001, 1)
            else:
                assert all(len(keys) == len(set(keys)) for keys in got[3])
            if i in (0, 1, 2, 3, 6, 15, 22, 28, 29, 37, 39):
                assert got[:3] + got[4:] == direct[i][:3] + direct[i][4:], i
        for i in (0, 1, 2):
            assert direct[i][3] == [[key] for key in range(100, 300)] + [[100]]
        assert direct[4][4].endswith("write:2") and actual[4][4] == ""
        assert direct[9][4].endswith("write:2") and "write:" not in actual[9][4]
    print(f"Mutation phases: {len(runs)} × 42 cases; 200 → 1 or 7 and 70,000 → 35 or 137 pre-write dispatches; "
          "local recovery, inherited budgets, guards, writes, paths, errors and stops agree.")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) < 3:
        raise SystemExit("Run with assertions: python3 verify_phases.py direct.tsv one.tsv [other.tsv ...]")
    verify(*sys.argv[1:])
