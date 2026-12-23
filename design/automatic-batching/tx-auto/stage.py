"""Adapt this one group containing a single map to the earlier laboratory ABI.

The handwritten change is restricted to the group boundary and its error
translation. The compiler must still follow the installed policy, repository
and SQL provider and suspend each lookup. This is not a general transformation.
"""
from pathlib import Path
from shutil import copyfile


def specialize(source, target):
    source, target = Path(source), Path(target)
    assert source.resolve() != target.resolve()
    for name in ("directory/assign.blood", "directory/reviewers.blood", "demo/store.blood",
                 "demo/transaction_tests.blood", "domain/users.blood", "data/users.blood"):
        assert (source / "transaction" / name).read_bytes() == (target / name).read_bytes(), name
    (target / "dataloader/compat.blood").unlink()
    for file in sorted((source / "dispatch-owner/dataloader").glob("*.blood")):
        copyfile(file, target / "dataloader" / file.name)

    def change(file, old, new):
        path = target / file
        text = path.read_text()
        assert text.count(old) == 1
        path.write_text(text.replace(old, new))

    change("directory/assign.blood",
           "let checked=dataloader.group() {try reviewers(ids)} ?? fail .Unavailable\n    let visible=checked?",
           "let visible=reviewers(ids)?")
    change("directory/reviewers.blood",
           "let replies=dataloader.map(ids) {id=>try domain.Users.by_id(id)}",
           "let replies=dataloader.map(ids) {id=>try domain.Users.by_id(id)} ?? fail .Unavailable")
