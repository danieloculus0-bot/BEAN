"""Read-only, host-configured discovery of axiom-capability/1 manifests.

Manifests are declarations, not evidence of execution. Never interpret their
transport strings as commands. Existing orchestration/effectors retain all
execution authority.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path

CONTRACT = "axiom-capability/1"
MAX_BYTES = 256 * 1024
MAX_MANIFESTS = 32
EFFECTS = {"read", "document", "artifact", "external"}
_ID = re.compile(r"[a-z][a-z0-9_-]{0,79}\Z")


def _pairs(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("duplicate JSON key: " + key)
        obj[key] = value
    return obj


def _constant(value):
    raise ValueError("nonfinite JSON value: " + value)


def _identifier(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def validate(manifest):
    if not isinstance(manifest, dict) or manifest.get("contract") != CONTRACT:
        raise ValueError("unsupported capability contract")
    program = manifest.get("program")
    if not isinstance(program, dict) or not _identifier(program.get("id")):
        raise ValueError("invalid program id")
    if not all(_nonblank(program.get(k)) for k in ("name", "version")):
        raise ValueError("program name and version required")
    transports = manifest.get("transports")
    if not isinstance(transports, list) or not transports or any(
        not isinstance(t, dict) or not _nonblank(t.get("kind")) for t in transports
    ):
        raise ValueError("transport declarations required")
    for field in ("request_envelope", "units"):
        if not isinstance(manifest.get(field), dict):
            raise ValueError(field + " must be an object")
    operations = manifest.get("operations")
    if not isinstance(operations, list) or not operations or len(operations) > 512:
        raise ValueError("invalid operation list")
    seen = set()
    for op in operations:
        if not isinstance(op, dict) or not _identifier(op.get("id")):
            raise ValueError("invalid operation id")
        if op["id"] in seen:
            raise ValueError("duplicate operation id")
        seen.add(op["id"])
        if not all(_nonblank(op.get(k)) for k in ("summary", "category")):
            raise ValueError("operation summary and category required")
        if op.get("effect") not in EFFECTS:
            raise ValueError("unknown operation effect")
        if "status" in op and op["status"] not in ("qualified", "experimental"):
            raise ValueError("unknown operation status")
        if not isinstance(op.get("inputs"), dict):
            raise ValueError("operation inputs must be an object")
        receipt = op.get("receipt")
        if not isinstance(receipt, list) or not receipt or not all(_nonblank(x) for x in receipt):
            raise ValueError("operation receipt fields required")
    return manifest


def load_manifest(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("manifest must be a regular, non-symlink file")
    with path.open("rb") as source:
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("manifest exceeds byte limit")
    try:
        data = json.loads(raw, object_pairs_hook=_pairs, parse_constant=_constant)
        # parse_constant does not catch exponent overflow (e.g. 1e999).
        json.dumps(data, allow_nan=False)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid manifest JSON") from exc
    return {"manifest": validate(data), "source_sha256": hashlib.sha256(raw).hexdigest(),
            "source_name": path.name, "runtime_execution_verified": False,
            "source_authenticated": False}


def inventory(directory):
    root = Path(directory).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("manifest directory required")
    candidates = []
    with os.scandir(root) as entries:
        for entry in entries:
            if entry.name.endswith(".json"):
                candidates.append(Path(entry.path))
                if len(candidates) > MAX_MANIFESTS:
                    raise ValueError("manifest count exceeds limit")
    programs = []
    seen = set()
    for path in sorted(candidates):
        row = load_manifest(path)
        program_id = row["manifest"]["program"]["id"]
        if program_id in seen:
            raise ValueError("duplicate program id: " + program_id)
        seen.add(program_id)
        programs.append(row)
    return {"contract": CONTRACT, "scope": "host_staged_declarations",
            "count": len(programs), "programs": programs,
            "runtime_execution_verified": False}


def register_axiom_discovery(orchestrator):
    # Host configuration only: a planner cannot choose a directory or execute a
    # command embedded in a manifest.
    directory = os.environ.get("BEAN_AXIOM_MANIFEST_DIR")
    if not directory:
        return

    def discover(args, task_ref):
        if args != {}:
            raise ValueError("axiom_capability_inventory takes no arguments")
        return inventory(directory)

    orchestrator.register(
        "axiom_capability_inventory",
        "Read host-staged Axiom capability declarations: {}; no execution or trust implied",
        discover,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", help="host-selected manifest directory")
    args = parser.parse_args()
    print(json.dumps(inventory(args.directory), sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
