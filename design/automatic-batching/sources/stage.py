"""Apply the installed-reader variation to a disposable copy of sources/."""
from pathlib import Path
from shutil import copyfile


def install(source, target):
    source, target = Path(source), Path(target)
    assert source.resolve() != target.resolve()
    variant = source / "variants/installed"
    copyfile(variant / "repository.blood", target / "people/repository.blood")
    # The layer containing load is now Balances.Read. Reinstall it when the
    # scenario asks for a second independent installation. Keep all assertions.
    for name in ("main.blood", "sources_tests.blood"):
        path = target / "people" / name
        body = (source / "people" / name).read_text()
        assert path.read_text() == body
        assert body.count("provide { Directory.Live }") == 1
        body = body.replace("Directory.Live, Saved.First", "Balances.Read, Directory.Live, Saved.First")
        body = body.replace("provide { Directory.Live }", "provide { Balances.Read, Directory.Live }")
        if name == "main.blood":
            # A wrapper by itself leaves the installed reader in place.
            before = "            provide { Balances.Read, Directory.Live }"
            assert body.count(before) == 1
            body = body.replace(before, """            provide { Directory.Live } {
                if show("rewrapped", false, first) != 0 { return 7 }
            }
""" + before)
        path.write_text(body)
    copyfile(variant / "wrapper_tests.blood", target / "people/wrapper_tests.blood")
