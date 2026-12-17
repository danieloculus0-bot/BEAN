"""Measured method selection: BEAN predicts which of its methods will work, acts, and learns.

Neural networks are not automatically better than tabular learning, a
deterministic algorithm, a direct tool call or asking for more information.
``MethodSelector`` keeps an experience record per (method, context) and,
before every action, predicts each method's probability of success, its
uncertainty and its expected utility (the same correct/wrong reward scale as
``ExperienceCycle``), including the option of not answering ("ask"). After
the independently verified outcome it updates that record.

* Prediction: Beta posterior per (method, context), with an empirical-Bayes
  prior from the method's overall record, so an unseen context falls back to
  what the method does in general (this is how selection transfers to a new
  task family that produces familiar contexts).
* Choice: Thompson sampling while learning; greedy expected utility when
  frozen; "ask" when no method's expected utility beats not answering.
* Memory: every trial is appended to the existing SHA-chained ``Journal``
  (``bean.optimization.autodev``); a trial id can be credited only once, and
  the whole record is rebuilt from the chain on restart (``digest`` proves it).
* Revision: when a method keeps failing in a family where it was predicted to
  succeed, a conflict is filed in the existing Contradiction Court.
* Report: accuracy, reliability across families, cost, uncertainty, Brier
  calibration, failure conditions and historical reward per method.

Context features and outcomes are supplied by the host; BEAN does not verify
that outcomes are true.
"""
from __future__ import annotations

import hashlib
import json
import math
import random

from bean.optimization.autodev import Journal

OBJECTIVE = "bean.method_selection.trial.v1"
REVISION = "bean.method_selection.revision.v1"
DESCRIPTION = "bean.method_selection.description.v1"
SCHEMA = "bean.method_selection.v1"
ASK = "ask"


def _key(context):
    return json.dumps(context, sort_keys=True, separators=(",", ":"))


class MethodSelector:
    def __init__(self, path, *, correct=10.0, wrong=-20.0, prior_strength=2.0, seed=0,
                 court=True, family_strength=6.0, analogy=False, analogy_factor=3.0, analogy_relevance=False):
        self.analogy, self.analogy_factor = bool(analogy), float(analogy_factor)
        self.analogy_relevance = bool(analogy_relevance)
        self.family_strength = float(family_strength)
        self.journal = Journal(path)
        self.correct, self.wrong = float(correct), float(wrong)
        self.prior_strength = float(prior_strength)
        self.rng = random.Random(f"method-selection:{seed}")
        self.court = court
        self.revisions = []
        self.descriptions = {}
        self._desc_cache = None
        self._history = []
        self._reset()
        for event in self.journal.events():
            if event.get("objective") == OBJECTIVE:
                self._history.append(event)
                self._apply(event)
            elif event.get("objective") == REVISION:
                self.revisions.append(event)
                self._rebuild()
            elif event.get("objective") == DESCRIPTION:
                self.descriptions[event["family"]] = event["features"]

    def _reset(self):
        self.ctx = {}        # (method, context_key) -> [successes, failures]
        self.ctxfam = {}     # (method, context_key, family) -> [successes, failures]
        self.glob = {}       # method -> [successes, failures]
        self.fam = {}        # (method, family) -> [successes, failures, sum predicted p]
        self.cost = {}       # method -> [total cost, n]
        self.reward = {}     # method -> [total reward, n]
        self.brier = {}      # method -> [sum squared error, n]
        self.trials = set()
        self.conflicts = set()
        self._seen_index = {}

    # ------------------------------------------------------------- record
    def _excluded(self, e, index):
        """Is this trial's outcome set aside by a recorded revision? (``index``: its position in method+family)"""
        src = e.get("feedback_source", "host")
        trusted_here = any(r["kind"] == "trust_source" and r["family"] == e["family"] and r["source"] == src
                           for r in self.revisions)
        for r in self.revisions:
            if r["family"] not in (e["family"], "*"):
                continue
            if r["kind"] == "forget_before" and r["family"] == e["family"] and r["method"] == e["method"] \
                    and index < r["before_index"]:
                return True
            if r["kind"] == "distrust_source" and src == r["source"] and not (r["family"] == "*" and trusted_here):
                return True
        return False

    def _rebuild(self):
        self._reset()
        for e in self._history:
            self._apply(e)

    def _apply(self, e):
        m, k, ok = e["method"], _key(e["context"]), e["correct"]
        self.trials.add(e["trial_id"])
        self.cost.setdefault(m, [0.0, 0])
        self.cost[m][0] += e["cost"]
        self.cost[m][1] += 1
        self.reward.setdefault(m, [0.0, 0])
        self.reward[m][0] += e["reward"]
        self.reward[m][1] += 1
        if m == ASK:
            for sm, sok in (e.get("shadow") or {}).items():
                self._outcome({**e, "method": sm, "correct": sok, "predicted_p": None, "conflicts_filed": []})
            return
        if ok is None:
            return
        self._outcome(e)

    def _outcome(self, e):
        m, k, ok = e["method"], _key(e["context"]), e["correct"]
        # Costs were tallied by the caller; a revision only sets aside what an outcome says about success.
        index = self._seen_index.get((m, e["family"]), 0)
        self._seen_index[(m, e["family"])] = index + 1
        if self.revisions and self._excluded(e, index):
            return
        self.ctx.setdefault((m, k), [0, 0])[0 if ok else 1] += 1
        self.ctxfam.setdefault((m, k, e["family"]), [0, 0])[0 if ok else 1] += 1
        self.glob.setdefault(m, [0, 0])[0 if ok else 1] += 1
        f = self.fam.setdefault((m, e["family"]), [0, 0, 0.0])
        f[0 if ok else 1] += 1
        if e.get("predicted_p") is not None:
            f[2] += e["predicted_p"]
            b = self.brier.setdefault(m, [0.0, 0])
            b[0] += (e["predicted_p"] - (1.0 if ok else 0.0)) ** 2
            b[1] += 1
        for c in e.get("conflicts_filed", []):
            self.conflicts.add(tuple(c))

    def digest(self):
        body = {"ctx": sorted([list(k), v] for k, v in self.ctx.items()),
                "ctxfam": sorted([list(k), v] for k, v in self.ctxfam.items()),
                "glob": sorted(self.glob.items()), "trials": len(self.trials),
                **({"revisions": [[r["kind"], r["family"], r["method"], r["before_index"], r["source"]]
                                  for r in self.revisions]} if self.revisions else {})}
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()

    # ------------------------------------------------------------ predict
    def posterior(self, method, context, family=None):
        """Hierarchical Beta: method overall -> this context -> this context in this family.

        A new family borrows what the method does in familiar contexts; its own
        evidence then overrides that (``family_strength`` pseudo-trials).
        """
        k = _key(context)
        s, f = self.ctx.get((method, k), (0, 0))
        S, F = self.glob.get(method, (0, 0))
        g = (S + 1.0) / (S + F + 2.0)
        a, b = 1.0 + self.prior_strength * g, 1.0 + self.prior_strength * (1.0 - g)
        A, B = s + a, f + b
        fam_trials = 0
        source = None
        if family is not None:
            sf, ff = self.ctxfam.get((method, k, family), (0, 0))
            fam_trials = sf + ff
            m1 = A / (A + B)
            strength = min(A + B, self.family_strength)
            source = self.analog(family) if self.analogy else None
            if source:
                ss, fs = self.ctxfam.get((method, k, source["family"]), (0, 0))
                if ss + fs:
                    m1 = (ss + a) / (ss + fs + a + b)
                    strength = min(ss + fs + a + b, self.family_strength)
            elif self.analogy:
                source = self.structural_analog(family)
                if source:
                    ss = sum(self.ctxfam.get((method, k, f), (0, 0))[0] for f in source["families"])
                    fs = sum(self.ctxfam.get((method, k, f), (0, 0))[1] for f in source["families"])
                    if ss + fs:
                        m1 = (ss + a) / (ss + fs + a + b)
                        strength = min(ss + fs + a + b, self.family_strength)
            A, B = sf + strength * m1, ff + strength * (1 - m1)
        mean = A / (A + B)
        sd = math.sqrt(A * B / ((A + B) ** 2 * (A + B + 1.0)))
        return {"p_success": mean, "sd": sd, "context_trials": s + f, "family_context_trials": fam_trials,
                "method_trials": S + F, "alpha": A, "beta": B, "analogy": source}

    def analog(self, family):
        """Which known family do this family's outcomes so far resemble? (Bayes factor vs pooled experience)

        Returns {"family", "bayes_factor", "outcomes"} or None. Uses only recorded outcomes; the family's own
        outcomes are left out of the pooled rates it is compared against.
        """
        own = {(m, k): v for (m, k, f), v in self.ctxfam.items() if f == family}
        n = sum(s + f for s, f in own.values())
        if n < 2:
            return None

        def rate(s, f):
            return (s + 1.0) / (s + f + 2.0)

        def loglik(rates):
            return sum(s * math.log(rates[c]) + f * math.log(1 - rates[c]) for c, (s, f) in own.items())

        pooled = {}
        for (m, k), (s, f) in own.items():
            cs, cf = self.ctx.get((m, k), (0, 0))
            pooled[(m, k)] = rate(cs - s, cf - f)
        base = loglik(pooled)
        best = None
        for other in {f for (_, _, f) in self.ctxfam if f != family}:
            rates = {}
            for (m, k) in own:
                os_, of = self.ctxfam.get((m, k, other), (0, 0))
                rates[(m, k)] = rate(os_, of) if os_ + of else pooled[(m, k)]
            ll = loglik(rates)
            if best is None or ll > best[0] or (ll == best[0] and other < best[1]):
                best = (ll, other)
        if best is None:
            return None
        bf = math.exp(min(best[0] - base, 700.0))
        if bf < self.analogy_factor:
            return None
        return {"kind": "outcome", "family": best[1], "bayes_factor": round(bf, 3), "outcomes": n}

    # ------------------------------------------------------ descriptions
    def describe(self, family, features):
        """Record what a task family looks like before any outcome (a journal entry; re-describing is a no-op)."""
        if not isinstance(features, dict) or not features:
            raise ValueError("features must be a nonempty dict")
        features = {str(k): v for k, v in sorted(features.items())}
        if self.descriptions.get(family) == features:
            return {"recorded": False, "duplicate": True}
        event = {"objective": DESCRIPTION, "iteration": len(self.descriptions), "family": family,
                 "features": features}
        tip = self.journal.append(event)
        self.descriptions[family] = features
        return {"recorded": True, "journal_tip": tip}

    def _known(self):
        return sorted({f for (_, _, f) in self.ctxfam} & set(self.descriptions))

    def _neighbours(self, family, among):
        mine = self.descriptions[family]
        scored = [(sum(self.descriptions[o].get(k) == v for k, v in mine.items()), o) for o in among if o != family]
        if not scored:
            return [], 0
        top = max(sc for sc, _ in scored)
        return [o for sc, o in scored if sc == top], top

    def descriptions_predictive(self):
        """Leave-one-out: do description neighbours predict each known family better than pooled experience?"""
        key = (len(self._history), len(self.descriptions), len(self.revisions))
        if self._desc_cache and self._desc_cache[0] == key:
            return self._desc_cache[1]
        known = self._known()
        gain = 0.0
        for f in known:
            nbrs, _ = self._neighbours(f, known)
            if not nbrs:
                continue
            for (m, k, fam), (s, fl) in self.ctxfam.items():
                if fam != f:
                    continue
                cs, cf = self.ctx.get((m, k), (0, 0))
                pooled = (cs - s + 1.0) / (cs - s + cf - fl + 2.0)
                ns = sum(self.ctxfam.get((m, k, o), (0, 0))[0] for o in nbrs)
                nf = sum(self.ctxfam.get((m, k, o), (0, 0))[1] for o in nbrs)
                near = (ns + 1.0) / (ns + nf + 2.0)
                gain += s * (math.log(near) - math.log(pooled)) + fl * (math.log(1 - near) - math.log(1 - pooled))
        bf = math.exp(max(min(gain, 700.0), -700.0))
        result = {"predictive": len(known) >= 3 and bf >= self.analogy_factor, "bayes_factor": bf,
                  "families": len(known)}
        self._desc_cache = (key, result)
        return result

    def _loo_gain(self, groups):
        """Leave-one-out log-likelihood gain of 'families in my group' over pooled rates, summed over known families."""
        gain = 0.0
        for f, peers in groups.items():
            if not peers:
                continue
            for (m, k, fam), (s, fl) in self.ctxfam.items():
                if fam != f:
                    continue
                cs, cf = self.ctx.get((m, k), (0, 0))
                pooled = (cs - s + 1.0) / (cs - s + cf - fl + 2.0)
                ns = sum(self.ctxfam.get((m, k, o), (0, 0))[0] for o in peers)
                nf = sum(self.ctxfam.get((m, k, o), (0, 0))[1] for o in peers)
                near = (ns + 1.0) / (ns + nf + 2.0)
                gain += s * (math.log(near) - math.log(pooled)) + fl * (math.log(1 - near) - math.log(1 - pooled))
        return gain

    def relevant_features(self):
        """Description features whose shared value predicts known families' outcomes (leave-one-out BF >= factor)."""
        key = ("rel", len(self._history), len(self.descriptions), len(self.revisions))
        if getattr(self, "_rel_cache", None) and self._rel_cache[0] == key:
            return self._rel_cache[1]
        known = self._known()
        features = sorted({k for f in known for k in self.descriptions[f]})
        out = {}
        for feat in features:
            groups = {f: [o for o in known if o != f and feat in self.descriptions[o]
                          and self.descriptions[o][feat] == self.descriptions[f].get(feat)] for f in known}
            bf = math.exp(max(min(self._loo_gain(groups), 700.0), -700.0))
            out[feat] = {"bayes_factor": bf, "relevant": len(known) >= 3 and bf >= self.analogy_factor}
        self._rel_cache = (key, out)
        return out

    def structural_analog(self, family):
        """Known families whose descriptions match this one best, if descriptions have proven predictive."""
        if family not in self.descriptions:
            return None
        if self.analogy_relevance:
            rel = [f for f, v in self.relevant_features().items() if v["relevant"]]
            if not rel:
                return None
            mine = self.descriptions[family]
            nbrs = [o for o in self._known() if o != family
                    and all(self.descriptions[o].get(f) == mine.get(f) for f in rel)]
            if not nbrs:
                return None
            return {"kind": "structural", "families": nbrs, "relevant_features": rel}
        check = self.descriptions_predictive()
        if not check["predictive"]:
            return None
        nbrs, overlap = self._neighbours(family, self._known())
        if not nbrs:
            return None
        return {"kind": "structural", "families": nbrs, "matching_features": overlap,
                "description_bayes_factor": round(min(check["bayes_factor"], 1e12), 3)}

    def expected_cost(self, method, declared):
        return declared if declared is not None else (
            self.cost[method][0] / self.cost[method][1] if self.cost.get(method, [0, 0])[1] else 0.0)

    def predict(self, context, methods, family=None):
        """methods: {name: declared_cost or None}. Returns per-method predictions and the plan."""
        out = {}
        for m, c in methods.items():
            if m == ASK:
                out[m] = {"p_success": None, "expected_utility": 0.0, "cost": 0.0}
                continue
            post = self.posterior(m, context, family)
            cost = self.expected_cost(m, c)
            eu = post["p_success"] * self.correct + (1 - post["p_success"]) * self.wrong - cost
            out[m] = {**post, "cost": cost, "expected_utility": eu}
        best = max(out, key=lambda m: (out[m]["expected_utility"], -list(methods).index(m)))
        return {"schema": SCHEMA, "context": context, "family": family, "methods": out, "best": best}

    def choose(self, context, methods, *, family=None, explore=True):
        plan = self.predict(context, methods, family)
        if not explore:
            return plan["best"], plan
        sampled = {}
        for m, info in plan["methods"].items():
            if m == ASK:
                sampled[m] = 0.0
            else:
                p = self.rng.betavariate(info["alpha"], info["beta"])
                sampled[m] = p * self.correct + (1 - p) * self.wrong - info["cost"]
        choice = max(sampled, key=lambda m: (sampled[m], -list(methods).index(m)))
        plan["thompson"] = sampled
        return choice, plan

    def record(self, *, trial_id, context, method, family, correct, cost, reward, predicted=None,
               feedback_source=None, shadow=None):
        if not isinstance(trial_id, str) or not trial_id:
            raise ValueError("trial_id required")
        if trial_id in self.trials:
            return {"recorded": False, "duplicate": True}
        if method != ASK and type(correct) is not bool:
            raise ValueError("correct must be boolean for an answering method")
        p = predicted["methods"][method]["p_success"] if predicted else None
        event = {"objective": OBJECTIVE, "iteration": len(self.trials), "trial_id": trial_id,
                 "context": context, "method": method, "family": family,
                 "correct": None if method == ASK else correct, "cost": float(cost),
                 "reward": float(reward), "predicted_p": p,
                 "predicted_utility": predicted["methods"][method]["expected_utility"] if predicted else None,
                 "conflicts_filed": []}
        if feedback_source is not None:
            event["feedback_source"] = str(feedback_source)
        if shadow:
            # Asking reveals the answer, which grades methods run in shadow (not chosen, not acted on).
            if method != ASK or any(m == ASK or type(v) is not bool for m, v in shadow.items()):
                raise ValueError("shadow outcomes are boolean grades of non-ask methods, recorded when asking")
            event["shadow"] = {m: bool(v) for m, v in sorted(shadow.items())}
        conflict = self._check_contradiction(method, family, correct, p)
        if conflict:
            event["conflicts_filed"].append(conflict)
        tip = self.journal.append(event)
        self._history.append(event)
        self._apply(event)
        return {"recorded": True, "duplicate": False, "journal_tip": tip, "conflict": conflict}

    def revise(self, *, kind, family, reason, evidence_ref, method=None, before_index=None, source=None):
        """Record a reviewed revision of what counts as evidence, then rebuild from the full history.

        ``forget_before``: outcomes of ``method`` in ``family`` before position ``before_index`` no longer
        describe the situation (it changed). ``distrust_source``: outcomes reported by feedback ``source``
        in ``family`` are set aside. Nothing is deleted: the trials stay in the journal and the revision is
        itself a journal entry, so restart reproduces the same state.
        """
        if kind == "forget_before":
            if not method or type(before_index) is not int or before_index < 1:
                raise ValueError("forget_before needs method and a positive before_index")
        elif kind in ("distrust_source", "trust_source"):
            if not source:
                raise ValueError("distrust_source needs a source")
        else:
            raise ValueError("unknown revision kind")
        event = {"objective": REVISION, "iteration": len(self.revisions), "kind": kind, "family": family,
                 "method": method, "before_index": before_index, "source": source, "reason": str(reason),
                 "evidence_ref": str(evidence_ref)}
        same = [r for r in self.revisions if all(r.get(f) == event[f] for f in
                                                ("kind", "family", "method", "before_index", "source"))]
        if same:
            return {"recorded": False, "duplicate": True}
        tip = self.journal.append(event)
        self.revisions.append(event)
        self._rebuild()
        return {"recorded": True, "journal_tip": tip, "digest": self.digest()}

    def _check_contradiction(self, method, family, correct, p):
        """A method predicted to succeed keeps failing in a family: file it once."""
        if method == ASK or p is None:
            return None
        s, f, sp = self.fam.get((method, family), (0, 0, 0.0))
        s, f, sp = s + (1 if correct else 0), f + (0 if correct else 1), sp + p
        n = s + f
        # A selector that learns stops using a failing method quickly, so trust is
        # judged on few trials, with a wide required gap (prediction - observed >= 0.4).
        if n < 4 or (method, family) in self.conflicts:
            return None
        if sp / n - s / n < 0.4:
            return None
        if self.court:
            from bean.cognition.contradiction_court import ClaimConflict, ConflictType, ContradictionCourt
            court = ContradictionCourt()
            conflict = ClaimConflict(claim_a_key=f"method:{method}", claim_b_key=f"family:{family}",
                                     conflict_type=ConflictType.OUTCOME_CONFLICT, severity=0.5,
                                     summary=f"{method} predicted {sp / n:.2f} success in {family}, observed {s / n:.2f}")
            court.persist_conflict(conflict)
            court.persist_verdict(court.judge(conflict))
        return (method, family)

    # ------------------------------------------------------------- report
    def report(self):
        rows = {}
        methods = set(self.cost)
        for m in sorted(methods):
            S, F = self.glob.get(m, (0, 0))
            fams = {fam: v[0] / (v[0] + v[1]) for (mm, fam), v in self.fam.items() if mm == m and v[0] + v[1]}
            # Failure conditions: contexts with >= 2 trials whose posterior success < 0.5
            # (a learner stops using a failing method fast, so raw counts stay small).
            failing = [json.loads(k) for (mm, k), (s, f) in self.ctx.items()
                       if mm == m and s + f >= 2 and self.posterior(m, json.loads(k))["p_success"] < 0.5]
            sds = [self.posterior(m, json.loads(k))["sd"] for (mm, k) in self.ctx if mm == m]
            rows[m] = {
                "trials": self.cost[m][1],
                "accuracy": S / (S + F) if S + F else None,
                "reliability_sd_across_families": (
                    math.sqrt(sum((v - sum(fams.values()) / len(fams)) ** 2 for v in fams.values()) / len(fams))
                    if len(fams) > 1 else None),
                "accuracy_by_family": fams,
                "mean_cost": self.cost[m][0] / self.cost[m][1],
                "mean_reward": self.reward[m][0] / self.reward[m][1],
                "brier": self.brier[m][0] / self.brier[m][1] if self.brier.get(m, [0, 0])[1] else None,
                "mean_posterior_sd": sum(sds) / len(sds) if sds else None,
                "failure_contexts": failing,
            }
        return {"schema": SCHEMA, "methods": rows, "conflicts": sorted(map(list, self.conflicts)),
                "digest": self.digest()}

    def close(self):
        self.journal.close()
