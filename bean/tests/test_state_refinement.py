"""BEAN-only tests for experience-driven state refinement (toy synthetic domain, no ecosystem)."""
import random
import tempfile
import unittest
from pathlib import Path

from bean.learning.state_refinement import candidate_pool, receipt_features, search


class Features(unittest.TestCase):
    def test_flattens_categoricals_and_ignores_numbers_hashes_and_text(self):
        f = receipt_features({"ok": True, "n": 4, "sha": "ab" * 32, "kind": "thread",
                              "note": "a long free text sentence that is not categorical evidence",
                              "items": [{"basis": None}, {"basis": "package document"}, {"basis": None}]})
        self.assertEqual(f["ok=True"], 1)
        self.assertEqual(f["kind=thread"], 1)
        self.assertEqual(f["items[].basis=None"], 2)
        self.assertEqual(f["items[].basis=package document"], 1)
        self.assertEqual(f["items[]#nonempty"], 1)
        self.assertFalse(any(k.startswith(("n=", "sha=", "note=")) for k in f))

    def test_pool_drops_constant_and_rare_features(self):
        sets = [{"always=1": 1, "half=1": i % 2, "other_half=1": 1 - i % 2, "rare=1": 1 if i == 0 else 0}
                for i in range(40)]
        self.assertEqual(candidate_pool(sets, min_support=0.1), ["half=1"])   # complement deduplicated


class Toy:
    """Ask or proceed. Base state can't tell; the receipt's 'supplied' flag (among distractors) can."""
    domain = "toy"

    def __init__(self, tid, family, supplied, needs, rng):
        self.task_id, self.family, self.needs = tid, family, needs
        self.receipt = {"review": {"missing": True, "supplied": supplied,
                                   "color": rng.choice(["red", "blue"]), "shape": rng.choice(["a", "b", "c"])}}

    def observe(self, registry):
        return {"state": [1], "cost": 0.0}

    def receipts(self):
        return self.receipt

    def act(self, registry, action):
        return {"answer": action, "cost": 3.0 if action == "clarify" else 0.5, "tool": action}

    def verify(self, answer):
        return {"correct": answer == ("clarify" if self.needs else "proceed"), "error": None, "verified_by": "toy"}


def toy_tasks(seed, n, prefix, shuffled=False):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        supplied = rng.random() < 0.5
        needs = (rng.random() < 0.5) if shuffled else not supplied
        out.append(Toy(f"{prefix}{seed}-{i}", "toy-target", supplied, needs, rng))
    return out


class Search(unittest.TestCase):
    def run_search(self, shuffled):
        from bean.learning.experience_cycle import ExperienceCycle
        from bean.memory.store import get_store, init_store
        from bean.runtime.ecosystem_tools import ToolRegistry
        with tempfile.TemporaryDirectory() as d:
            init_store(str(Path(d) / "s.sqlite"))
            n = {"i": 0}

            def make(suffix):
                n["i"] += 1
                return ExperienceCycle(space=f"toy:{suffix}", actions=("clarify", "proceed"),
                                       policy_path=str(Path(d) / f"p{n['i']}"), bank_path=str(Path(d) / "b"),
                                       registry=ToolRegistry(), safe_action="clarify")
            try:
                return search(make, ToolRegistry(), family="toy-target", train=toy_tasks(1, 60, "tr", shuffled),
                              selection=toy_tasks(2, 30, "se", shuffled), certify_probes=toy_tasks(3, 12, "pr", shuffled),
                              certify_holdouts=toy_tasks(4, 40, "ho", shuffled),
                              source_holdout=toy_tasks(5, 20, "sh", shuffled))
            finally:
                get_store().close()

    def test_finds_the_informative_receipt_feature_and_certifies_it(self):
        out = self.run_search(shuffled=False)
        self.assertTrue(out["chosen"].startswith("review.supplied="), out["chosen"])   # either side of the split
        self.assertTrue(out["certified"], out["certification"])

    def test_nothing_certifies_when_outcomes_are_random(self):
        out = self.run_search(shuffled=True)
        self.assertFalse(out["certified"], out)


if __name__ == "__main__":
    unittest.main()
