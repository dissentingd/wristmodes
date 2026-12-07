"""Compare two FIT files (e.g. Settings.fit) by decoded message fields, not bytes.

    .venv\\Scripts\\python scripts\\fitdiff.py <A.fit> <B.fit>

Prints each message type / instance / field whose value changed, with list fields
shown element by element, so an unknown field like device_settings[104] can be
matched to a change made on the watch.
"""
import sys

from garmin_fit_sdk import Decoder, Stream


def load(path: str) -> dict:
    msgs, errors = Decoder(Stream.from_file(path)).read()
    if errors:
        print(f"{path}: decode errors {errors}")
    return msgs


def main(a: str, b: str) -> None:
    ma, mb = load(a), load(b)
    changed = 0
    for mtype in sorted(set(ma) | set(mb), key=str):
        la, lb = ma.get(mtype, []), mb.get(mtype, [])
        if len(la) != len(lb):
            print(f"{mtype}: {len(la)} -> {len(lb)} messages")
            changed += 1
        for i, (x, y) in enumerate(zip(la, lb)):
            for k in sorted(set(x) | set(y), key=str):
                if x.get(k) == y.get(k) or k in ("timestamp",):
                    continue
                changed += 1
                vx, vy = x.get(k), y.get(k)
                if isinstance(vx, list) and isinstance(vy, list) and len(vx) == len(vy):
                    diffs = [f"[{j}] {p}->{q}" for j, (p, q) in enumerate(zip(vx, vy)) if p != q]
                    print(f"{mtype}[{i}].{k}: {', '.join(diffs)}")
                    print(f"    before: {vx}\n    after:  {vy}")
                else:
                    print(f"{mtype}[{i}].{k}: {vx} -> {vy}")
    print(f"\n{changed} field change(s)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
