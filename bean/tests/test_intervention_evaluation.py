"""Deterministic intervention evaluation on synthetic departments."""
import unittest

from bean.learning.intervention_evaluation import evaluate, t_critical
from bean.tests.qcdsm_synthetic import ABSENCE_BASIS, packet, windowed

CONTROLS = ("ASSY-D", "PAINT-D", "SHIP-D", "MOLD-D", "PRESS-D")


def controls(base, follow, scheduled=200):
    return {d: windowed(f"c:{d}", scheduled, base, follow) for d in CONTROLS}


class InterventionEvaluation(unittest.TestCase):
    def test_real_effect_is_supported_and_priced_from_supplied_rates(self):
        ev = evaluate(packet(trial_key="T1", department="WELD-D", label="voluntary potluck", context={"shift": "day"},
                             treated=windowed("t1", 200, 0.13, 0.06), comparisons=controls(0.12, 0.12),
                             basis=ABSENCE_BASIS))
        m = ev["metrics"][0]
        self.assertEqual(ev["verdict"], "supported")
        self.assertLess(m["interval_95"][1], 0)
        econ = ev["economics"]
        self.assertEqual(econ["state"], "computed")
        self.assertEqual(econ["cost"], 370.0)  # 250 + 4 h x 30
        line = econ["lines"][0]
        self.assertAlmostEqual(line["attributable_benefit"], line["units_avoided"] * 300.0, places=1)
        self.assertAlmostEqual(econ["roi"], round((econ["attributable_benefit"] - 370) / 370, 4), places=4)
        self.assertLessEqual(econ["roi_interval"][0], econ["roi"])
        self.assertGreater(econ["capacity_hours_recovered"], 0)

    def test_change_every_department_saw_is_not_credited(self):
        """Misleading correlation: the treated department improved, but so did everyone."""
        ev = evaluate(packet(trial_key="T2", department="PACK-D", label="attendance raffle", context={"shift": "day"},
                             treated=windowed("t2", 120, 0.12, 0.07), comparisons=controls(0.12, 0.07),
                             basis=ABSENCE_BASIS))
        m = ev["metrics"][0]
        self.assertLess(m["treated_change"], -0.03)  # a naive before/after looks like a big win
        self.assertEqual(ev["verdict"], "no_detectable_effect")
        self.assertTrue(any("moved the same way" in e["explanation"] for e in m["competing_explanations"]))
        self.assertEqual(ev["economics"]["state"], "no_attributable_benefit")
        self.assertEqual(ev["economics"]["attributable_benefit"], 0.0)

    def test_concurrent_change_makes_a_result_confounded(self):
        ev = evaluate(packet(trial_key="T3", department="FAB-D", label="flexible start", context={"shift": "day"},
                             treated=windowed("t3", 120, 0.12, 0.07), comparisons=controls(0.12, 0.12),
                             concurrent=[{"trial_key": "T9", "department": "FAB-D", "intervention_label": "overtime cap"}]))
        self.assertEqual(ev["verdict"], "confounded")
        self.assertIsNone(ev["economics"]["roi"])
        self.assertEqual(ev["economics"]["cost"], 370.0)

    def test_staffing_shift_is_a_competing_explanation(self):
        treated = windowed("t4", 120, 0.12, 0.07)
        for row in treated["followup"]:
            row["denominator"] = 160  # headcount jumped by a third in the treated department only
        ev = evaluate(packet(trial_key="T4", department="FAB-D", label="x", context={},
                             treated=treated, comparisons=controls(0.12, 0.12)))
        self.assertEqual(ev["verdict"], "confounded")

    def test_too_little_data_is_insufficient_not_negative(self):
        short = windowed("t5", 120, 0.12, 0.07, n_follow=2)
        ev = evaluate(packet(trial_key="T5", department="QA-D", label="voluntary potluck", context={"shift": "day"},
                             treated=short, comparisons=controls(0.12, 0.12)))
        self.assertEqual(ev["verdict"], "insufficient_evidence")
        self.assertIn("2 follow-up", ev["metrics"][0]["reason"])

    def test_no_effect_and_unknown_unit_value(self):
        ev = evaluate(packet(trial_key="T6", department="NIGHT-M", label="voluntary potluck", context={"shift": "night"},
                             treated=windowed("t6", 120, 0.14, 0.14), comparisons=controls(0.14, 0.14)))
        self.assertEqual(ev["verdict"], "no_detectable_effect")
        supported = evaluate(packet(trial_key="T7", department="WELD-D", label="voluntary potluck", context={},
                                    treated=windowed("t1", 200, 0.13, 0.06), comparisons=controls(0.12, 0.12)))
        self.assertEqual(supported["economics"]["state"], "unknown")  # never a default unit value
        self.assertIsNone(supported["economics"]["lines"][0]["attributable_benefit"])

    def test_reproducible_and_validated(self):
        p = packet(trial_key="T8", department="WELD-D", label="x", context={}, treated=windowed("t1", 200, 0.13, 0.06),
                   comparisons=controls(0.12, 0.12))
        self.assertEqual(evaluate(p)["evaluation_sha256"], evaluate(p)["evaluation_sha256"])
        bad = packet(trial_key="T8", department="WELD-D", label="x", context={}, treated=windowed("t1", 200, 0.13, 0.06),
                     comparisons=controls(0.12, 0.12))
        bad["metrics"][0]["treated"]["baseline"][0]["numerator"] = float("nan")
        with self.assertRaises(ValueError):
            evaluate(bad)
        self.assertEqual(t_critical(22), 2.086)


if __name__ == "__main__":
    unittest.main()
