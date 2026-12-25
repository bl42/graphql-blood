"""Validate paired loader comparisons offline."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from roadmap import native

BASE = "0005f17aec04d5189f108e895459b389496b3ed0"
FIRST = "698db07c3a696bffb17bff3c061810f8fdf1e645"
INLINE = "49f12f14bbfaba49f5cdaf5bea44b63ebf210ff0"
FINAL = "397c89a9531568213160890c108126cfb4e747a2"

if __name__ == "__main__":
    for name, rev in [("loader", FIRST), ("inline", INLINE), ("prepare", FINAL)]:
        for cpu in (28, 15):
            native(HERE / f"{name}-{cpu}.csv", rev, cpu, BASE)
    native(HERE / "loader-quiet.csv", FIRST, 28, BASE)
