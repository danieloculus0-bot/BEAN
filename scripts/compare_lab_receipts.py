"""Compare two lab receipts (multi-tool workflow, state discovery), ignoring what legitimately varies:
program versions, random conflict IDs, and EZ-FAIR call counts (zero when an extraction cache was reused).

Exit 0 when every measured value and decision is identical; otherwise print each difference and exit 1.
"""
import json
import sys

IGNORED = {"toolbox", "toolbox_programs", "conflict_id", "ez_fair_extractions"}


def diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            if key not in IGNORED:
                yield from diff(a.get(key), b.get(key), f"{path}/{key}")
    elif a != b:
        yield f"{path}: {b!r} -> {a!r}"


def main(argv):
    new, committed = (json.load(open(p, encoding="utf-8")) for p in argv[1:3])
    differences = list(diff(new, committed))
    for line in differences:
        print(line)
    print("receipt reproduced exactly" if not differences else f"{len(differences)} differences")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
