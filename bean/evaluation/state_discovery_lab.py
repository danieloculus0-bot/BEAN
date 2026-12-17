"""State discovery lab: can BEAN find, from its own receipts, the distinction a person used to add?

Lesson space ``information-sufficiency`` (proceed or ask). Base state, as in the multi-tool lab:
``[the drawing review reports missing information]``. Source family ``info-plate`` (tap notes with
or without a thread size). Target family ``info-standard-mixed``, every note "4X TAP THRU PER <std>":

- half cite an in-package standard that states the thread (proceed is right);
- a quarter cite an in-package standard that does not state it (ask);
- a quarter cite a standard that is not in the package (ask).

So "the reference is in the package" is not enough; the right feature tracks whether the value is
actually supplied. A person found that bit last pass (``delegated_support``). Here BEAN proposes its
own candidates from the drawing-review and draft-RFI receipts (``bean.learning.state_refinement``),
selects by experience and certifies only on fresh tasks.

Controls: the same search with the target outcomes replaced by coin flips (nothing should certify),
and a randomly chosen candidate feature, certified the same way.

Real EZ-FAIR extraction on synthetic drawing PDFs (cached by PDF hash). Synthetic outcomes.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from bean.evaluation.multi_tool_workflow_lab import (INFO_ACTIONS, STANDARD_TEXT, InfoTask, Workspace, build_registry,
                                                     info_tasks)
from bean.integration.engineering_rfi import delegated_support, draft_rfi
from bean.learning.state_refinement import RefinedTask, bucket, search

SILENT_STANDARD = "SYN-STD-12 Synthetic shop standard\nGeneral marking and deburr requirements only"
SPACE = "information-sufficiency"


class ReceiptInfoTask(InfoTask):
    """InfoTask that exposes every receipt BEAN produced while observing (review and draft RFI)."""

    def receipts(self):
        rfi = (draft_rfi(self.reviewed, {"po_number": "PO-SYN"}, package_texts=self.documents)
               if self.reviewed["missing_information"] else {})
        return {"review": self.reviewed, "rfi": rfi}


def mixed_tasks(seed, n, ws, prefix, *, shuffled=False):
    rng = random.Random(f"info-standard-mixed:{seed}")
    out = []
    for i in range(n):
        L, W, T = rng.choice((4.0, 5.0, 6.0)), rng.choice((2.0, 3.0)), rng.choice((0.25, 0.375))
        spec = {"kind": "plate", "part": f"SYN-MIX-{i:03d}", "L": L, "W": W, "T": T, "holes": []}
        roll = rng.random()
        if roll < 0.5:
            spec["notes"], docs, needs = ["4X TAP THRU PER SYN-STD-12"], {"SYN-STD-12": STANDARD_TEXT}, False
        elif roll < 0.75:
            spec["notes"], docs, needs = ["4X TAP THRU PER SYN-STD-12"], {"SYN-STD-12": SILENT_STANDARD}, True
        else:
            spec["notes"], docs, needs = ["4X TAP THRU PER SYN-STD-14"], {"SYN-STD-12": STANDARD_TEXT}, True
        spec["notes"].append(f"REF {rng.randint(100, 999)}")
        if shuffled:
            needs = rng.random() < 0.5
        out.append(ReceiptInfoTask(f"{prefix}{seed}-{i}", "info-standard-mixed", spec, needs, docs, ws, 1))
    return out


def source_tasks(seed, n, ws, prefix):
    out = []
    for t in info_tasks("info-plate", seed, n, ws, prefix=prefix, version=1):
        r = ReceiptInfoTask(t.task_id, t.family, t.spec, t.needs, t.documents, ws, 1)
        out.append(r)
    return out


def _agreement(feature, tasks, registry):
    """How often the chosen feature agrees with the human-designed delegated_support bit."""
    if not feature:
        return None
    rows = []
    for t in tasks:
        r = RefinedTask(t, feature)
        r.observe(registry)
        rows.append(bool(bucket(r.features(registry).get(feature, 0))) == delegated_support(t.reviewed, t.documents))
    return round(sum(rows) / len(rows), 4)


def run_experiment(workdir, *, seed=7, source_train=80, target_train=24, selection=24, probes=12, holdout=40):
    from bean.learning.experience_cycle import ExperienceCycle
    from bean.memory.store import init_store
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    init_store(str(work / "bean.sqlite"))
    registry, coverage = build_registry()
    ws = Workspace(work, registry)
    counter = {"n": 0}

    def make_cycle(tag):
        def factory(suffix):
            counter["n"] += 1
            return ExperienceCycle(space=f"{SPACE}:{tag}:{suffix}", actions=INFO_ACTIONS,
                                   policy_path=str(work / f"refine-{tag}-{counter['n']}.sqlite"),
                                   bank_path=str(work / "experience.sqlite"), registry=registry, safe_action="clarify")
        return factory

    src_train = source_tasks(seed, source_train, ws, "src-train-")
    src_sel = source_tasks(seed + 1000, selection, ws, "src-sel-")
    src_hold = source_tasks(seed + 2000, holdout, ws, "src-hold-")
    results = {}
    for name, shuffled in (("real", False), ("null_shuffled_outcomes", True)):
        tgt_train = mixed_tasks(seed, target_train, ws, f"{name}-train-", shuffled=shuffled)
        tgt_sel = mixed_tasks(seed + 1000, selection, ws, f"{name}-sel-", shuffled=shuffled)
        cert = mixed_tasks(seed + 3000, probes + holdout, ws, f"{name}-cert-", shuffled=shuffled)
        out = search(make_cycle(name), registry, family="info-standard-mixed", train=src_train + tgt_train,
                     selection=src_sel + tgt_sel, certify_probes=cert[:probes], certify_holdouts=cert[probes:],
                     source_holdout=src_hold)
        out["agreement_with_human_bit"] = _agreement(out["chosen"], cert, registry)
        if name == "real":
            # random-candidate control: a pool member picked by seed, certified exactly the same way
            pool = [r["feature"] for r in out["scores"] if r["feature"]]
            pick = random.Random(f"random-candidate:{seed}").choice(pool) if pool else None
            rnd = make_cycle("random")(pick or "base")
            rnd.snapshot("before_lesson")
            for t in src_train + tgt_train:
                rnd.run(RefinedTask(t, pick), learn=True)
            r = rnd.transfer("info-standard-mixed", probes=[RefinedTask(t, pick) for t in cert[:probes]],
                             holdouts=[RefinedTask(t, pick) for t in cert[probes:]], frozen_snapshot="before_lesson")
            rnd.close()
            out["random_candidate_control"] = {"feature": pick, "decision": r["decision"],
                                               "holdout_means": r["holdout_means"],
                                               "agreement_with_human_bit": _agreement(pick, cert, registry)}
        results[name] = out
    return {"schema": "bean.state_discovery_lab.v1", "seed": seed, "toolbox_programs":
            sorted(r["program"] for r in coverage if r.get("status") == "integrated"),
            "ez_fair_extractions": ws.calls["ez-fair.extract_candidates"], **results}


def main(argv=None):
    import argparse
    import tempfile
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--workdir")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    result = run_experiment(args.workdir or tempfile.mkdtemp(prefix="bean-sdl-"), seed=args.seed)
    text = json.dumps(result, indent=2, sort_keys=True, default=str)
    if args.out:
        Path(args.out).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
