"""Verify reads, writes, cancellation and committed rows in all ten transactions."""
from pathlib import Path
import sys


def expected(n, mode):
    many = list(range(100, 300))
    ids = {1: [1, 9, 2], 2: [7], 3: [2, 6], 6: many}.get(n, [2, 7, 2, 1])
    visible = [i for i in ids if i != 7]
    tenant = "west" if n == 9 else "east"
    cancelled = n in (4, 7, 8)
    before = n in (4, 7)
    attempted = n in (0, 3, 5, 6, 8, 9)
    reread = attempted and n != 3
    saved = reread and n != 5
    checks = len(ids) + int(reread)
    csv = lambda seq: ",".join(map(str, seq))
    if mode == "grouped":
        queries = [csv(dict.fromkeys(visible))] if visible else []
    elif mode == "matched" and before:
        # The earlier map running singletons checks cancellation after each
        # child. The stock proposed surface only checks its group boundary.
        queries = [str(visible[0])]
        checks = 1
    else:
        queries = list(map(str, visible))
    if reread:
        queries.append(str(visible[0]))
    first, second, east, west = "east:1", "east:2", "3", "1"
    if saved:
        names = csv("inside" if key == 1 else f"{tenant}:{key}" for key in visible)
        outcome = f"{names} -> saved:{visible[0]}"
        if tenant == "east":
            east = csv(visible)
            first = "saved:1" if 1 in visible else "inside"
            if 2 in visible:
                second = "saved:2"
        else:
            west = csv(visible)
    else:
        outcome = {1: "missing", 2: "denied"}.get(n, "unavailable")
    return [str(n), outcome, str(cancelled).lower(), str(checks), str(int(attempted)),
            "|".join(queries), east, west, first, second]


def inspect(path, mode):
    assert mode in ("canonical", "matched", "grouped")
    rows = [line.split("\t") for line in Path(path).read_text().splitlines()]
    assert len(rows) == 10, path
    for n, row in enumerate(rows):
        want = expected(n, mode)
        assert row == want, (path, n, row, want)
    return sum(len(row[5].split("|")) for row in rows if row[5]), sum(int(row[3]) for row in rows)


def verify(canonical, matched, *grouped):
    control = inspect(canonical, "canonical")
    baseline = inspect(matched, "matched")
    results = {inspect(trace, "grouped") for trace in grouped}
    assert len(results) == 1
    actual = results.pop()
    assert actual[1] == control[1] and actual[0] < baseline[0] < control[0]
    print(f"10 SQLite transactions: {control[0]} stock, {baseline[0]} matched and {actual[0]} grouped user SELECTs. "
          f"{actual[1]} policy checks in stock and grouped. Commit, rollback, cancellation and tenant isolation agree.")


if __name__ == "__main__":
    verify(*sys.argv[1:])
