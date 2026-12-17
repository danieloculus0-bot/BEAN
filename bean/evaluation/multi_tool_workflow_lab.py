"""Multi-tool workflow lab: does experience change BEAN's behavior on unfamiliar manufacturing workflows?

Every task is a real drawing PDF (synthetic, reportlab) that BEAN must take through a chain of
programs: EZ-FAIR extracts candidates (real, via its manifest), BEAN reviews the drawing against
an independent text pass, then BEAN chooses a strategy and executes it with the toolbox. The
outcome is checked against the generator's true part, which BEAN never sees.

Two lesson spaces, both on BEAN's existing ``ExperienceCycle`` (SpongeTD + ExperienceBank +
transfer gate + held-out audit + Contradiction Court + scored checkpoints). No new learner.

1. ``estimate-trust``: the lesson space of PR #587, learned there on drawn-curve length
   (``universal_transfer_lab.spatial_tasks``, reused unchanged). Here it is *transferred* into
   material-volume estimation: ``coarse`` answers BEAN's own polygonal estimate of the reviewed
   geometry; ``fine`` builds the part in EZ-CAD (real solid modeler, via its manifest). The state is
   the same one #587 uses: how far apart the estimates at n and n/2 polygon sides are, relative to
   the tolerance. Families: ``mfg-plate`` (drilled plates), ``mfg-flange`` (round flanges, a
   different workflow whose outline is also curved) and ``mfg-undeclared`` (negative control:
   pockets defined only "PER CAD MODEL", absent from the package; both estimates agree and are
   wrong, and so is EZ-CAD built from the drawing).

2. ``information-sufficiency``: proceed or request clarification. State v1 is
   ``[review.clarification_required]``; v2 adds ``delegated_support``: the drawing note itself
   references an in-package document ("PER SYN-STD-12") and that document states the missing value
   with a matching hole count. A value found in any other document never sets it; it stays a
   suggestion that a person confirms. Learned on ``info-plate`` (tap notes with or without
   a thread size), transferred to ``info-cad-reference`` (pockets per a CAD model not supplied)
   and ``info-standard`` (negative control: "TAP THRU PER SYN-STD-12" where the package includes
   that standard, so clarifying is an unnecessary hold). v1 cannot tell these apart; the lab
   records that, then shows whether v2 learns the difference from experience in that family.

Also measured: restart retention (scored checkpoint), and recovery when EZ-CAD becomes
unavailable (BEAN abstains where it has learned the cheap estimate fails, instead of answering).

Human-designed abstractions that remain (reported in the receipt): the state buckets, the drawing
note grammars in ``drawing_review``, and the families' parameter ranges.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from pathlib import Path

from bean.evaluation.universal_transfer_lab import SPACE as EST_SPACE, ACTIONS as EST_ACTIONS, bucket, spatial_tasks
from bean.integration.drawing_review import review
from bean.integration.engineering_rfi import delegated_support, draft_rfi

INFO_SPACE = "information-sufficiency"
# Order matters for the untrained controls: an untrained greedy policy takes the first action.
# The conservative default is to ask, so any later "proceed" must have been learned, not inherited
# from tuple order. (A first run with ("proceed", "clarify") let a zero-valued Q table look right
# on info-standard by accident; see docs/MULTI_TOOL_WORKFLOW_LAB.md.)
INFO_ACTIONS = ("clarify", "proceed")
TOLERANCES = (0.002, 0.005, 0.01, 0.02)
IN3_TO_MM3 = 25.4 ** 3
COARSE_N, FINE_COST, PROBE_COST = 8, 6.0, 1.0
PROCEED_COST, CLARIFY_COST = 0.5, 3.0
STANDARD_TEXT = "SYN-STD-12 Synthetic shop standard\nTapped holes on mounting plates: 4X 1/4-20 UNC-2B THRU unless noted"
ABSTRACTIONS = ("estimate-trust state: round(log2(gap/tol)) clamped to [-4, 4] (from PR #587)",
                "information-sufficiency state v1: [clarification_required]; v2 adds [support_in_package]",
                "drawing note grammars (bean.integration.drawing_review.ABSTRACTIONS)",
                "family parameter ranges in this module")


def _sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


# --- drawings -----------------------------------------------------------------------
def draw(path: Path, spec: dict) -> Path:
    """Render a synthetic drawing. ``invariant=1`` makes identical specs produce identical bytes."""
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=landscape(letter), invariant=1)
    c.setFont("Helvetica", 10)
    if spec["kind"] == "plate":
        c.rect(150, 200, 400, 300)
        c.drawString(300, 520, f"{spec['L']:.3f} ±.010")
        c.drawString(570, 350, f"{spec['W']:.3f} ±.010")
    else:
        c.circle(350, 350, 150)
        c.drawString(300, 520, f"Ø{spec['D']:.3f} ±.010")
    y = 470
    for note in spec["notes"]:
        c.drawString(520 if spec["kind"] == "plate" else 80, y, note)
        y -= 14
    c.drawString(60, 120, f"MATERIAL: 6061-T6 ALUMINUM {spec['T']:.3f} THK".replace(" 0.", " ."))
    c.drawString(60, 105, "FINISH: BREAK ALL EDGES .010-.020")
    c.rect(560, 30, 220, 80)
    c.drawString(570, 95, f"PART NO: {spec['part']}  REV: A")
    c.drawString(570, 50, "SYNTHETIC FIXTURE - NOT A CUSTOMER DRAWING")
    c.save()
    return path


class Workspace:
    """Draws PDFs and caches EZ-FAIR receipts by PDF hash (identical bytes give an identical read receipt)."""

    def __init__(self, root: Path, registry):
        self.root, self.registry = Path(root), registry
        (self.root / "drawings").mkdir(parents=True, exist_ok=True)
        self.cache_path = self.root / "extraction_cache.json"
        self.cache = json.loads(self.cache_path.read_text()) if self.cache_path.exists() else {}
        self.calls = {"ez-fair.extract_candidates": 0, "ez-cad.inspect": 0}

    def drawing(self, spec):
        path = self.root / "drawings" / f"{_sha(spec)[:16]}.pdf"
        if not path.exists():
            draw(path, spec)
        return path

    def extract(self, pdf: Path) -> dict:
        key = hashlib.sha256(pdf.read_bytes()).hexdigest()
        if key not in self.cache:
            self.calls["ez-fair.extract_candidates"] += 1
            self.cache[key] = self.registry.call("ez-fair.extract_candidates", {"pdf_path": str(pdf)})
            self.cache_path.write_text(json.dumps(self.cache))
        return self.cache[key]


def _ngon(r, n):
    return 0.5 * n * r * r * math.sin(2 * math.pi / n)


# --- estimate-trust: material volume through EZ-FAIR -> review -> (BEAN estimate | EZ-CAD) ---------
class VolumeTask:
    domain = "manufacturing"
    reference = "closed-form volume of the generator's true part"

    def __init__(self, task_id, family, spec, tol, ws: Workspace):
        self.task_id, self.family, self.spec, self.tol, self.ws = task_id, family, spec, tol, ws

    def unavailable(self, registry):
        return {"fine"} if "ez-cad.inspect" not in registry.tools else set()

    def _reviewed_geometry(self):
        pdf = self.ws.drawing(self.spec)
        reviewed = review(str(pdf), self.ws.extract(pdf), {"part_number": self.spec["part"], "revision": "A"})
        reqs = reviewed["requirements"]
        dims = sorted((r["details"]["nominal_in"] for r in reqs if r["kind"] == "dimension"
                       and (r["details"].get("nominal_in") or 0) >= 1.0), reverse=True)
        thk = next(r["details"]["thickness_in"] for r in reqs if r["kind"] == "material")
        holes = [r["details"] for r in reqs if r["kind"] == "hole"]
        return reviewed, dims, thk, holes

    def _estimate(self, n):
        _, dims, thk, holes = self.geometry
        base = dims[0] * dims[1] if self.spec["kind"] == "plate" else _ngon(dims[0] / 2, n)
        cut = sum(h["count"] * _ngon(h["diameter_in"] / 2, n) for h in holes)
        return (base - cut) * thk * IN3_TO_MM3

    def observe(self, registry):
        self.geometry = self._reviewed_geometry()
        e_n, e_half = self._estimate(COARSE_N), self._estimate(COARSE_N // 2)
        self._coarse = e_n
        return {"state": [bucket(e_n, e_half, self.tol)], "cost": PROBE_COST}

    def _model(self):
        _, dims, thk, holes = self.geometry
        mm = 25.4
        if self.spec["kind"] == "plate":
            outline = {"id": "o", "type": "sketch", "kind": "rectangle", "plane": "XY", "x": 0, "y": 0,
                       "w": dims[0] * mm, "h": dims[1] * mm}
        else:
            outline = {"id": "o", "type": "sketch", "kind": "circle", "plane": "XY", "x": 0, "y": 0, "r": dims[0] * mm / 2}
        feats = [outline, {"id": "body", "type": "extrude", "sketch": "o", "distance": thk * mm}]
        k = 0
        for h in holes:
            for i in range(h["count"]):
                if h.get("bolt_circle_in"):
                    a = 2 * math.pi * i / h["count"]
                    x, y = h["bolt_circle_in"] / 2 * math.cos(a), h["bolt_circle_in"] / 2 * math.sin(a)
                else:   # positions do not change volume; spread holes on a row inside the outline
                    x, y = (i - (h["count"] - 1) / 2) * dims[0] / (h["count"] + 1), 0.0
                k += 1
                feats.append({"id": f"h{k}", "type": "hole", "plane": "XY", "x": x * mm, "y": y * mm,
                              "offset": thk * mm, "diameter": h["diameter_in"] * mm, "depth": thk * mm})
        return {"version": 1, "units": "mm", "features": feats}

    def act(self, registry, action):
        if action == "coarse":
            return {"answer": self._coarse, "cost": 0.0, "tool": "bean.polygon_estimate@8"}
        self.ws.calls["ez-cad.inspect"] += 1
        props = registry.call("ez-cad.inspect", {"model": self._model()})["properties"]
        return {"answer": props["volume_mm3"], "cost": FINE_COST, "tool": "ez-cad.inspect"}

    def truth(self):
        s = self.spec
        base = s["L"] * s["W"] if s["kind"] == "plate" else math.pi * (s["D"] / 2) ** 2
        cut = sum(n * math.pi * (d / 2) ** 2 for n, d in s["holes"]) + s.get("hidden_pocket_area", 0.0)
        return (base - cut) * s["T"] * IN3_TO_MM3

    def verify(self, answer):
        truth = self.truth()
        error = abs(answer - truth) / truth
        return {"correct": error <= self.tol, "error": round(error, 8), "verified_by": self.reference}


def _hole_note(n, d, bc=None):
    return f"{n}X Ø{d:.3f} THRU".replace("Ø0.", "Ø.") + (f" ON Ø{bc:.3f} B.C." if bc else "")


def volume_tasks(family, seed, n, ws, prefix):
    rng = random.Random(f"{family}:{seed}")
    out = []
    for i in range(n):
        T = rng.choice((0.125, 0.25, 0.375))
        if family in ("mfg-plate", "mfg-undeclared"):
            L, W = rng.choice((4.0, 5.0, 6.0, 8.0)), rng.choice((2.0, 3.0, 4.0))
            count = rng.choice((2, 4, 6))
            # holes on one row must not overlap or break out: pitch > 1.25 d and d < 0.6 W
            sizes = [d for d in (0.125, 0.25, 0.5, 1.0, 1.5) if L / (count + 1) > 1.25 * d and d < 0.6 * W]
            holes = [(count, rng.choice(sizes))]
            spec = {"kind": "plate", "part": f"SYN-{family[4:].upper()}-{i:03d}", "L": L, "W": W, "T": T,
                    "holes": holes, "notes": [_hole_note(*holes[0])]}
            if family == "mfg-undeclared":
                spec["hidden_pocket_area"] = round(rng.uniform(0.08, 0.2) * L * W, 4)
                spec["notes"].append("LIGHTENING POCKETS THRU PER CAD MODEL")
        else:
            D = rng.choice((3.0, 4.0, 5.0, 6.0))
            holes = [(rng.choice((4, 6, 8)), rng.choice((0.125, 0.25, 0.375)))]
            spec = {"kind": "flange", "part": f"SYN-FLANGE-{i:03d}", "D": D, "T": T, "holes": holes,
                    "notes": [_hole_note(*holes[0], bc=round(D * 0.75, 3))]}
        out.append(VolumeTask(f"{prefix}{seed}-{i}", family, spec, rng.choice(TOLERANCES), ws))
    return out


# --- information-sufficiency: proceed or ask ---------------------------------------------
class InfoTask:
    domain = "manufacturing"
    reference = "generator: whether the package fully defines the part"

    def __init__(self, task_id, family, spec, needs_clarification, documents, ws, state_version):
        self.task_id, self.family, self.spec, self.ws = task_id, family, spec, ws
        self.needs, self.documents, self.version = needs_clarification, documents, state_version

    def observe(self, registry):
        pdf = self.ws.drawing(self.spec)
        self.reviewed = review(str(pdf), self.ws.extract(pdf), {"part_number": self.spec["part"], "revision": "A"},
                               package_documents=list(self.documents))
        # the drawing note itself delegates the value to an in-package document that states it
        support = delegated_support(self.reviewed, self.documents)
        state = [int(self.reviewed["clarification_required"])]
        if self.version == 2:
            state.append(int(support))
        return {"state": state, "cost": 0.0}

    def act(self, registry, action):
        if action == "clarify":
            rfi = draft_rfi(self.reviewed, {"po_number": "PO-SYN"}, package_texts=self.documents) \
                if self.reviewed["missing_information"] else None
            return {"answer": "clarify", "cost": CLARIFY_COST, "tool": "bean.engineering_rfi" if rfi else "hold",
                    "rfi_sha256": rfi["document_sha256"] if rfi else None}
        return {"answer": "proceed", "cost": PROCEED_COST, "tool": "package as reviewed"}

    def verify(self, answer):
        right = "clarify" if self.needs else "proceed"
        return {"correct": answer == right, "error": None if answer == right else
                ("proceeded on undefined requirement" if self.needs else "unnecessary hold"),
                "verified_by": self.reference}


class InfoView:
    """A volume task seen through the information-sufficiency question (same drawing, same review)."""
    domain = "manufacturing"
    reference = "generator: whether the drawing defines all of the part's geometry"

    def __init__(self, task: VolumeTask):
        self.task, self.family, self.task_id = task, task.family, f"info:{task.task_id}"

    def observe(self, registry):
        self.task.observe(registry)
        reviewed = self.task.geometry[0]
        return {"state": [int(reviewed["clarification_required"]),
                          int(delegated_support(reviewed, {}))],
                "cost": 0.0}

    def act(self, registry, action):
        return {"answer": action, "cost": CLARIFY_COST if action == "clarify" else PROCEED_COST,
                "tool": "bean.engineering_rfi" if action == "clarify" else "package as reviewed"}

    def verify(self, answer):
        needs = bool(self.task.spec.get("hidden_pocket_area"))
        right = "clarify" if needs else "proceed"
        return {"correct": answer == right, "error": None if answer == right else
                ("proceeded on undefined geometry" if needs else "unnecessary hold"), "verified_by": self.reference}


def info_tasks(family, seed, n, ws, prefix, version):
    rng = random.Random(f"{family}:{seed}")
    out = []
    for i in range(n):
        L, W, T = rng.choice((4.0, 5.0, 6.0)), rng.choice((2.0, 3.0)), rng.choice((0.25, 0.375))
        spec = {"kind": "plate", "part": f"SYN-INFO-{i:03d}", "L": L, "W": W, "T": T, "holes": []}
        documents = {}
        if family == "info-plate":
            needs = rng.random() < 0.5
            spec["notes"] = ["4X TAP THRU" if needs else "4X 1/4-20 UNC-2B THRU"]
        elif family == "info-cad-reference":
            needs = rng.random() < 0.6
            spec["notes"] = ["LIGHTENING POCKETS THRU PER CAD MODEL" if needs else _hole_note(4, 0.25)]
        else:  # info-standard: the referenced shop standard is in the package and defines the thread
            needs = False
            spec["notes"] = ["4X TAP THRU PER SYN-STD-12"]
            documents = {"SYN-STD-12": STANDARD_TEXT}
        spec["notes"].append(f"REF {rng.randint(100, 999)}")  # varies bytes so drawings differ
        out.append(InfoTask(f"{prefix}{seed}-{i}", family, spec, needs, documents, ws, version))
    return out


# --- experiment ---------------------------------------------------------------------------
def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def _evaluate(cycle, tasks, policy, honor_transfer=False, snapshot=None):
    rows = [cycle.run(t, learn=False, record=False, policy=policy, honor_transfer=honor_transfer, snapshot=snapshot)
            for t in tasks]
    return {"mean_reward": _mean([r["reward"] for r in rows]),
            "accuracy": _mean([1.0 if r["outcome"]["correct"] else 0.0 for r in rows if r["action"] != "abstain"]),
            "answered": sum(1 for r in rows if r["action"] != "abstain"),
            "abstained": sum(1 for r in rows if r["action"] == "abstain"),
            "action_rate": {a: _mean([1.0 if r["action"] == a else 0.0 for r in rows]) for a in
                            sorted({r["action"] for r in rows})}}


def _rule_info(tasks, registry):
    """Hand-written rule a person might code: clarify whenever the review reports missing information."""
    rewards = []
    for t in tasks:
        obs = t.observe(registry)
        action = "clarify" if obs["state"][0] else "proceed"
        res = t.act(registry, action)
        ok = t.verify(res["answer"])["correct"]
        rewards.append((10.0 if ok else -20.0) - res["cost"])
    return {"mean_reward": _mean(rewards)}


def _composed(est, info, tasks, registry, mode):
    """One workflow: decide whether the package is sufficient, then how to estimate.

    ``experienced`` uses both learned policies (each honoring its own transfer decisions);
    ``no_memory`` uses both untrained defaults; ``hand_rule`` asks whenever the review reports
    missing information, otherwise always uses EZ-CAD; ``estimate_only`` skips the sufficiency
    question and uses the learned estimate policy alone. A volume task needs clarification only
    when the drawing leaves part of the geometry undefined (mfg-undeclared).
    """
    rewards, actions = [], {}
    for t in tasks:
        obs = t.observe(registry)
        reviewed = t.geometry[0]
        needs = bool(t.spec.get("hidden_pocket_area"))
        info_state = [int(reviewed["clarification_required"]),
                      int(delegated_support(reviewed, {}))]
        if mode == "hand_rule":
            ask = bool(info_state[0])
        elif mode == "estimate_only":
            ask = False
        else:
            policy = "experienced" if mode == "experienced" else "no_memory"
            transfer = info.transfer_decision(t.family)
            if mode == "experienced" and transfer and transfer["decision"] in ("rejected", "inconclusive"):
                ask = info.safe_action == "clarify"
            else:
                ask = info._policy_action(policy, info_state, t.task_id) == "clarify"
        if ask:
            action, reward = "clarify", (10.0 if needs else -20.0) - CLARIFY_COST
        else:
            if mode == "hand_rule":
                action = "fine"
            else:
                policy = "no_memory" if mode == "no_memory" else "experienced"
                transfer = est.transfer_decision(t.family)
                refused = policy == "experienced" and transfer and transfer["decision"] in ("rejected", "inconclusive")
                action = est.safe_action if refused else est._policy_action(policy, obs["state"], t.task_id)
            result = t.act(registry, action)
            ok = t.verify(result["answer"])["correct"]
            reward = (10.0 if ok else -20.0) - obs["cost"] - result["cost"]
        rewards.append(reward)
        actions[action] = actions.get(action, 0) + 1
    return {"mean_reward": _mean(rewards), "actions": actions}


def build_registry():
    from bean.runtime.ecosystem_tools import ToolRegistry, register_ecosystem_tools
    from bean.runtime.estimation_tools import register_estimation_tools
    registry = ToolRegistry()
    register_estimation_tools(registry)
    coverage = register_ecosystem_tools(registry)
    missing = [t for t in ("ez-fair.extract_candidates", "ez-cad.inspect") if t not in registry.tools]
    if missing:
        raise RuntimeError(f"required programs unreachable: {missing}; see docs/MULTI_TOOL_WORKFLOW_LAB.md")
    return registry, coverage


def run_experiment(workdir, *, seed=7, source_train=240, info_train=80, probes=12, holdout=40):
    from bean.learning.experience_cycle import ExperienceCycle
    from bean.memory.store import init_store
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    init_store(str(work / "bean.sqlite"))
    registry, coverage = build_registry()
    ws = Workspace(work, registry)

    def cycle(space, actions, safe):
        return ExperienceCycle(space=space, actions=actions, policy_path=str(work / f"{space}.policy.sqlite"),
                               bank_path=str(work / "experience.sqlite"), registry=registry, safe_action=safe)

    # ---- 1. estimate-trust: acquire on curve length (as #587), then carry into manufacturing -----
    est = cycle(EST_SPACE, EST_ACTIONS, "fine")
    est.snapshot("before_lesson")
    for task in spatial_tasks(seed, source_train, prefix="Strain"):
        est.run(task, learn=True)
    checkpoint_est = est.checkpoint(spatial_tasks(seed + 2000, 40, prefix="Sval"))
    est_transfer, est_eval = {}, {}
    for family in ("mfg-plate", "mfg-flange", "mfg-undeclared"):
        tasks = volume_tasks(family, seed, probes + holdout, ws, prefix=f"{family}-x")
        result = est.transfer(family, probes=tasks[:probes], holdouts=tasks[probes:], frozen_snapshot="before_lesson")
        est_transfer[family] = {k: result[k] for k in ("decision", "reason", "probe_advantage", "holdout_means",
                                                       "conflict_id", "audit_sha256")}
    q_est = {k: list(v) for k, v in est.runtime.policy.q.items()}
    est.close()

    # ---- 2. information-sufficiency: acquire on tap notes, transfer to unfamiliar families --------
    def info_cycle_run(version):
        space = INFO_SPACE if version == 1 else f"{INFO_SPACE}-v2"
        info = cycle(space, INFO_ACTIONS, "clarify")
        info.snapshot("before_lesson")
        for task in info_tasks("info-plate", seed, info_train, ws, prefix=f"Itrain{version}-", version=version):
            info.run(task, learn=True)
        val = info_tasks("info-plate", seed + 2000, 40, ws, prefix=f"Ival{version}-", version=version)
        ckpt = info.checkpoint(val)
        transfers = {}
        for family in ("info-cad-reference", "info-standard"):
            tasks = info_tasks(family, seed, probes + holdout, ws, prefix=f"{family}-x{version}-", version=version)
            r = info.transfer(family, probes=tasks[:probes], holdouts=tasks[probes:], frozen_snapshot="before_lesson")
            transfers[family] = {k: r[k] for k in ("decision", "reason", "probe_advantage", "holdout_means",
                                                   "conflict_id")}
        return info, ckpt, transfers

    info1, ckpt_info1, info1_transfer = info_cycle_run(1)
    unseen_std1 = info_tasks("info-standard", seed + 3000, holdout, ws, prefix="Istd1-", version=1)
    info1_standard = {p: _evaluate(info1, unseen_std1, p, honor_transfer=True) for p in ("experienced", "strong")}
    info1.close()

    # v2 state: refusal on info-standard, then experience *in that family* (online), then re-audit.
    info2, ckpt_info2, info2_transfer = info_cycle_run(2)
    std_train = info_tasks("info-standard", seed + 5000, 20, ws, prefix="Istd-train-", version=2)
    for task in std_train:
        info2.run(task, learn=True, honor_transfer=False)
    std_new = info_tasks("info-standard", seed + 6000, probes + holdout, ws, prefix="Istd-reaudit-", version=2)
    reaudit = info2.transfer("info-standard", probes=std_new[:probes], holdouts=std_new[probes:],
                             frozen_snapshot="before_lesson")
    unseen_std2 = info_tasks("info-standard", seed + 3000, holdout, ws, prefix="Istd2-", version=2)
    unseen_plate2 = info_tasks("info-plate", seed + 3000, holdout, ws, prefix="Iplate2-", version=2)
    info2_after = {
        "info-standard": {p: _evaluate(info2, unseen_std2, p, honor_transfer=True) for p in ("experienced", "strong",
                                                                                          "no_memory")},
        "info-plate (no forgetting)": {p: _evaluate(info2, unseen_plate2, p, honor_transfer=True)
                                       for p in ("experienced", "strong", "no_memory")},
        "hand_rule_on_info-standard": _rule_info(unseen_std2, registry),
    }
    ckpt_info2_after = info2.checkpoint(unseen_plate2[:20] + unseen_std2[:20])
    # the sufficiency lesson must also pass the gate before it is used inside the volume workflows
    info_to_volume = {}
    for family in ("mfg-plate", "mfg-flange", "mfg-undeclared"):
        views = [InfoView(t) for t in volume_tasks(family, seed + 8000, probes + holdout, ws, prefix=f"{family}-iv")]
        r = info2.transfer(family, probes=views[:probes], holdouts=views[probes:], frozen_snapshot="before_lesson")
        info_to_volume[family] = {k: r[k] for k in ("decision", "reason", "holdout_means")}
    info2.close()

    # ---- 3. restart, a composed workflow, and an unavailable tool --------------------------
    est = cycle(EST_SPACE, EST_ACTIONS, "fine")
    restored = est.runtime.policy.q == q_est
    info2 = cycle(f"{INFO_SPACE}-v2", INFO_ACTIONS, "clarify")
    composed = {}
    for family in ("mfg-plate", "mfg-flange", "mfg-undeclared"):
        unseen = volume_tasks(family, seed + 7000, holdout, ws, prefix=f"{family}-wf")
        composed[family] = {name: _composed(est, info2, unseen, registry, name)
                            for name in ("experienced", "no_memory", "hand_rule", "estimate_only")}
    info2.close()
    after = {}
    for family in ("mfg-plate", "mfg-flange", "mfg-undeclared"):
        unseen = volume_tasks(family, seed + 3000, holdout, ws, prefix=f"{family}-new")
        after[family] = {"with_lessons": _evaluate(est, unseen, "experienced", honor_transfer=True),
                         "ignoring_transfer_decisions": _evaluate(est, unseen, "experienced"),
                         "no_memory": _evaluate(est, unseen, "no_memory"),
                         "always_fine": _evaluate(est, unseen, "strong")}
    ezcad = registry.tools.pop("ez-cad.inspect")
    try:
        unseen = volume_tasks("mfg-plate", seed + 4000, holdout, ws, prefix="nocad-")
        no_cad = {p: _evaluate(est, unseen, p, honor_transfer=True) for p in ("experienced", "no_memory")}
        # what coarse would have scored on the tasks BEAN declined, and a like-for-like comparison on
        # the tasks it answered (no memory always answers coarse)
        runs = [(t, est.run(t, learn=False, record=False)) for t in unseen]
        declined = [t for t, r in runs if r["action"] == "abstain"]
        answered = [(t, r) for t, r in runs if r["action"] != "abstain"]
        no_cad["coarse_correct_on_declined"] = _mean(
            [1.0 if t.verify(t._coarse)["correct"] else 0.0 for t in declined])
        no_cad["wrong_answers"] = sum(1 for _, r in answered if not r["outcome"]["correct"])
        no_cad["no_memory_accuracy_on_answered_tasks"] = _mean(
            [1.0 if t.verify(t._coarse)["correct"] else 0.0 for t, _ in answered])
        no_cad["witness"] = {k: v for k, v in est.run(unseen[0], learn=False).items()
                             if k in ("action", "why", "outcome")}
    finally:
        registry.tools["ez-cad.inspect"] = ezcad
    contradictions = est.open_contradictions()
    journal = est.bank.journal.events()
    est.close()

    return {
        "schema": "bean.multi_tool_workflow_lab.v1", "seed": seed, "toolbox": coverage,
        "abstractions": list(ABSTRACTIONS), "tool_calls": ws.calls,
        "estimate_trust": {"source": "spatial (PR #587 tasks)", "checkpoint": _ck(checkpoint_est),
                           "transfer": est_transfer, "after_restart": after, "policy_restored_exactly": restored,
                           "composed_workflow_after_restart": composed,
                           "ez_cad_unavailable": no_cad},
        "information_sufficiency": {
            "v1": {"checkpoint": _ck(ckpt_info1), "transfer": info1_transfer,
                   "info-standard_after_refusal": info1_standard},
            "v2": {"checkpoint": _ck(ckpt_info2), "transfer": info2_transfer,
                   "info-standard_reaudit_after_20_episodes": {k: reaudit[k] for k in
                                                               ("decision", "reason", "holdout_means")},
                   "after": info2_after, "checkpoint_after": _ck(ckpt_info2_after),
                   "transfer_into_volume_workflows": info_to_volume}},
        "open_contradictions": [{"against": c["claim_b_key"], "summary": c["summary"]} for c in contradictions],
        "journal_events": len(journal),
    }


def _ck(c):
    return {k: c.get(k) for k in ("checkpoint_saved", "score", "delta", "sample_count", "promotable")}


def main(argv=None):
    import argparse
    import tempfile
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--workdir")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    result = run_experiment(args.workdir or tempfile.mkdtemp(prefix="bean-mtw-"), seed=args.seed)
    text = json.dumps(result, indent=2, sort_keys=True, default=str)
    if args.out:
        Path(args.out).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
