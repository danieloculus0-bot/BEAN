"""Morale-first cross-domain investigation and calibration evaluation (synthetic, BEAN only)."""
import unittest

from bean.learning.cross_domain import investigate
from bean.learning.intervention_evaluation import evaluate_calibration


def series(values, start=0):
    return [{"period_end": f"2026-{1 + (i + start) // 4:02d}-{1 + 7 * ((i + start) % 4):02d}", "value": v}
            for i, v in enumerate(values)]


def packet(pairs, *, dates=None):
    return {"schema": "axiom.calibration_evidence.v1", "module": "production", "decision_type": "setup_min",
            "segment": {"work_center": "MILL"}, "segment_key": 'production:setup_min:{"work_center":"MILL"}',
            "observations": [{"prediction_key": f"P{i}", "job_number": f"J{i // 2}", "baseline_value": b, "actual_value": a,
                              "predicted_at": (dates or [f"2026-03-{10 + i:02d}" for i in range(len(pairs))])[i],
                              "adjusted_value": b, "actual_recorded_on": "2026-04-01", "adjustments": []}
                             for i, (b, a) in enumerate(pairs)]}


class CrossDomain(unittest.TestCase):
    OVERTIME = [1.0, 1.1, 1.0, 1.2, 1.5, 1.9, 2.3, 2.6, 2.9, 3.1, 3.2, 3.3]

    def test_morale_chain_found_first_and_loss_attributed_once(self):
        absence = [0.05] + [0.04 + 0.02 * x for x in self.OVERTIME[:-1]]      # follows last week's overtime
        late = [0.5 * a + 0.01 for a in absence]
        shortage = [0.02, 0.05, 0.01, 0.04, 0.03, 0.02, 0.05, 0.01, 0.03, 0.04, 0.02, 0.03]
        report = investigate("MILL", {"overtime_per_head": series(self.OVERTIME), "absence_rate": series(absence),
                                      "late_rate": series(late), "material_shortage_rate": series(shortage)},
                             deteriorated="late_rate",
                             job_variance=[{"line": "Overtime premium", "variance": 33.5},
                                           {"line": "Scrap and rework", "variance": 62.87},
                                           {"line": "OP10 face @ MILL", "variance": 17.79}])
        chain = report["chains"][0]
        self.assertTrue(chain["morale_rooted"])
        self.assertEqual(chain["path"], ["overtime_per_head", "absence_rate", "late_rate"])
        self.assertEqual(chain["links"][0]["lag_periods"], 1)
        self.assertTrue(report["conclusion"].startswith("Morale first"))
        self.assertEqual(report["loss_attribution"]["attributed_total"], 114.16)  # chains never add money
        overtime_line = report["loss_attribution"]["lines"][0]
        self.assertIn("overtime_per_head -> absence_rate -> late_rate", overtime_line["possible_upstream"])
        self.assertFalse(any(e["driver"] == "material_shortage_rate" and e["associated"] for e in report["edges_tested"]))

    def test_morale_checked_first_even_when_it_is_not_the_cause(self):
        flat = [1.0, 1.02, 0.98, 1.01, 0.99, 1.0, 1.01, 0.99, 1.0, 1.02, 0.98, 1.0]
        shortage = [0.01, 0.02, 0.01, 0.03, 0.05, 0.08, 0.1, 0.12, 0.15, 0.17, 0.2, 0.22]
        report = investigate("MILL", {"overtime_per_head": series(flat), "absence_rate": series([0.05 + 0.001 * (i % 3) for i in range(12)]),
                                      "material_shortage_rate": series(shortage), "late_rate": series([0.02 + s for s in shortage])},
                             deteriorated="late_rate")
        self.assertTrue(report["conclusion"].startswith("Morale checked first: no association"))
        self.assertIn("material_shortage_rate -> late_rate", report["conclusion"])

    def test_missing_workforce_data_is_reported_not_filled(self):
        report = investigate("MILL", {"late_rate": series([0.1] * 12)}, deteriorated="late_rate")
        self.assertTrue(report["conclusion"].startswith("Morale could not be checked"))
        self.assertEqual(report["chains"], [])


class Calibration(unittest.TestCase):
    def test_consistent_bias_is_found_as_a_ratio(self):
        ev = evaluate_calibration(packet([(20, 30), (25, 38), (30, 45), (20, 29)]))
        self.assertEqual((ev["verdict"], ev["kind"]), ("supported", "ratio"))
        self.assertAlmostEqual(ev["estimate"], 1.5, delta=0.03)

    def test_too_few_and_noisy_results_change_nothing(self):
        self.assertEqual(evaluate_calibration(packet([(20, 30), (25, 38)]))["verdict"], "insufficient_evidence")
        noisy = evaluate_calibration(packet([(20, 26), (25, 21), (30, 36), (20, 17)]))
        self.assertEqual(noisy["verdict"], "no_detectable_effect")

    def test_zero_baselines_use_differences_and_since_excludes_old_evidence(self):
        delta = evaluate_calibration(packet([(0, 1.5), (0, 2.0), (0, 1.8)]))
        self.assertEqual(delta["kind"], "delta")
        fresh = evaluate_calibration(packet([(20, 30), (25, 38), (30, 45), (20, 20), (25, 25), (30, 30)]), since="2026-03-12")
        self.assertEqual(fresh["observations"], ["P3", "P4", "P5"])


if __name__ == "__main__":
    unittest.main()
