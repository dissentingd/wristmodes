"""Compare two watch snapshots: which files changed, and where inside them.

Also opens Backup/Backups/settings_backup.bak (a ZIP) in each snapshot and
compares its entries the same way.

    python scripts/snapdiff.py snapshots/A snapshots/B
"""
import hashlib
import sys
import zipfile
from pathlib import Path


def files(root: Path) -> dict[str, bytes]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def zip_entries(data: bytes) -> dict[str, bytes]:
    import io
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist() if not n.endswith("/")}


def byte_ranges(a: bytes, b: bytes, limit: int = 12) -> list[str]:
    """Contiguous ranges of differing bytes (only meaningful when sizes match)."""
    ranges, start = [], None
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            start = i if start is None else start
        elif start is not None:
            ranges.append((start, i)); start = None
    if start is not None:
        ranges.append((start, min(len(a), len(b))))
    out = []
    for s, e in ranges[:limit]:
        out.append(f"    @{s:#07x}+{e - s}: {a[s:e][:24].hex(' ')}  ->  {b[s:e][:24].hex(' ')}")
    if len(ranges) > limit:
        out.append(f"    ... {len(ranges) - limit} more ranges")
    return out


def compare(a: dict[str, bytes], b: dict[str, bytes], label: str = "") -> int:
    changed = 0
    for name in sorted(set(a) | set(b)):
        x, y = a.get(name), b.get(name)
        if x == y:
            continue
        changed += 1
        if x is None:
            print(f"+ {label}{name} ({len(y)} B) added"); continue
        if y is None:
            print(f"- {label}{name} ({len(x)} B) removed"); continue
        print(f"~ {label}{name}: {len(x)} B -> {len(y)} B")
        if name.endswith(".bak"):
            try:
                compare(zip_entries(x), zip_entries(y), label=f"{name}!")
            except zipfile.BadZipFile:
                pass
        elif len(x) == len(y):
            print("\n".join(byte_ranges(x, y)))
    return changed


if __name__ == "__main__":
    a, b = Path(sys.argv[1]), Path(sys.argv[2])
    n = compare(files(a), files(b))
    print(f"\n{n} file(s) differ between {a.name} and {b.name}")
