"""Lab049: EZ-FEA through BEAN Core Interface v1 — learning and continuity. Implements PREREGISTRATION.md.

Every Core runs as a real ``python -m bean.interface serve`` process; EZ-FEA talks to it over HTTP.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EZFEA = Path(os.environ.get("EZFEA_PATH", ROOT.parent / "danieloculus0-bot" / "ez-fea"))
sys.path[:0] = [str(ROOT), str(ROOT / "integrations" / "ezfea"), str(EZFEA)]
from bean_core_adapter import run_job  # noqa: E402
from bean.interface.client import BeanClient  # noqa: E402

HERE = Path(__file__).resolve().parent
SCHEMA = "bean.lab049.ezfea_core_interface.v1"
ENV = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(EZFEA)])}
ENV.pop("BEAN_CORE_URL", None)


def jobs(seed, session, n=80):
    rng = random.Random(f"{seed}-{session}")
    out = []
    for i in range(n):
        u = rng.random()
        ratio = 1.0 if u < 0.2 else rng.uniform(1.1, 2) if u < 0.5 else rng.uniform(2, 8) if u < 0.8 else rng.uniform(8, 15)
        out.append({"job_id": f"s{seed}-{session}-{i}", "area_ratio": ratio,
                    "tolerance": "loose" if rng.random() < 0.5 else "tight",
                    "length_m": rng.uniform(0.5, 3.0), "area_root_m2": rng.uniform(1e-4, 1e-3),
                    "modulus_pa": rng.choice([70e9, 200e9, 110e9]), "force_n": rng.uniform(1e3, 5e4)})
    return out


def cli(home, *args):
    r = subprocess.run([sys.executable, "-m", "bean.interface", "--home", str(home), *args], capture_output=True,
                       text=True, env=ENV, cwd=ROOT, timeout=300, check=True)
    return json.loads(r.stdout)


class Server:
    def __init__(self, home):
        self.proc = subprocess.Popen([sys.executable, "-m", "bean.interface", "--home", str(home), "serve",
                                      "--port", "0"], stdout=subprocess.PIPE, text=True, env=ENV, cwd=ROOT)
        self.info = json.loads(self.proc.stdout.readline())

    def stop(self):
        self.proc.terminate()
        self.proc.wait(timeout=60)


def run_seed(seed, n):
    with tempfile.TemporaryDirectory() as tmp:
        home, cold_home = Path(tmp) / "core", Path(tmp) / "cold"
        tok = cli(home, "register-app", "ez-fea")["token"]
        claude_tok = cli(home, "register-app", "claude")["token"]
        cold_tok = cli(cold_home, "register-app", "ez-fea")["token"]

        s1 = Server(home)
        bean = BeanClient(s1.info["serving"], tok)
        session1 = [run_job(bean, j) for j in jobs(seed, 1, n)]
        end_digest = bean.health()["selector_digest"]
        s1_session = s1.info["session_uuid"]
        s1.stop()

        s2 = Server(home)                                        # a NEW process on the same Core
        bean = BeanClient(s2.info["serving"], tok)
        start_digest = s2.info["selector_digest"]
        traces = [bean.trace(r["decision_id"]) for r in session1]
        session2 = [run_job(bean, j) for j in jobs(seed, 2, n)]
        claude = BeanClient(s2.info["serving"], claude_tok)
        severe = [j for j in jobs(seed, 3, 200) if j["area_ratio"] >= 8 and j["tolerance"] == "tight"][:5]
        told_claude = []
        for j in severe:
            from bean_core_adapter import OPTIONS, STAKES, TASK_KIND, situation
            d = claude.ask(task_kind=TASK_KIND, situation=situation(j), options=OPTIONS, stakes=STAKES, explore=False)
            told_claude.append({"method": d["choice"]["method"], "reasons": d["reasons"][:2]})
        agenda = bean.know()
        s2_session = s2.info["session_uuid"]
        s2.stop()

        sc = Server(cold_home)
        cold = [run_job(BeanClient(sc.info["serving"], cold_tok), j) for j in jobs(seed, 2, n)]
        sc.stop()

    continuity = {
        "digest_carried_over": start_digest == end_digest,
        "session1_traceable": all(t["status"] == "outcome_recorded" and t["feedback_source"] == "closed_form_check"
                                  and t["learning"] and t["selector_journal_record"] is not None for t in traces),
        "session1_asked_in_previous_process": all(t["asked_in_session"] == s1_session for t in traces),
        "sessions_differ": s1_session != s2_session,
        "no_duplicates": len({r["decision_id"] for r in session1 + session2}) == len(session1) + len(session2),
    }
    return {"schema": SCHEMA, "seed": seed, "preregistration": "experiments/core_interface/PREREGISTRATION.md",
            "ezfea_commit": "544498b", "session1": session1, "session2": session2, "cold": cold,
            "continuity": continuity, "claude": told_claude,
            "agenda_after": {k: agenda[k] for k in ("decisions", "patterns_about_myself", "open_questions",
                                                     "relevant_description_features", "apps")}}


def mean_value(rows):
    return statistics.fmean(r["value"] for r in rows)


def evaluate(paths):
    runs = [json.load(open(p)) for p in paths]
    d = [mean_value(r["session2"]) - mean_value(r["cold"]) for r in runs]
    wrong = [(sum(not x["correct"] for x in r["session2"]), sum(not x["correct"] for x in r["cold"])) for r in runs]
    cont = [all(r["continuity"].values()) for r in runs]
    res = {"seeds": len(runs),
           "L1": {"seeds_better": sum(x > 0 for x in d), "mean_diff_per_job": round(statistics.fmean(d), 3),
                  "pass": sum(x > 0 for x in d) >= 8},
           "L2": {"seeds_continuous": sum(cont), "pass": sum(cont) == len(runs)},
           "L3": {"seeds_no_more_wrong": sum(a <= b for a, b in wrong),
                  "wrong_session2_vs_cold": [list(w) for w in wrong], "pass": sum(a <= b for a, b in wrong) >= 8},
           "reported": {
               "session1_first20_vs_last20": [round(statistics.fmean(statistics.fmean(x["value"] for x in r["session1"][:20])
                                                                    for r in runs), 3),
                                              round(statistics.fmean(statistics.fmean(x["value"] for x in r["session1"][-20:])
                                                                    for r in runs), 3)],
               "session2_value": round(statistics.fmean(mean_value(r["session2"]) for r in runs), 3),
               "cold_value": round(statistics.fmean(mean_value(r["cold"]) for r in runs), 3),
               "escalation_rate": {k: round(statistics.fmean(sum(x["method"] == "ask" for x in r[k]) / len(r[k])
                                                             for r in runs), 3) for k in ("session1", "session2", "cold")},
               "requests": {k: sum(len(x["needs"]) for r in runs for x in r[k]) for k in ("session1", "session2", "cold")},
               "claude_choices": [c["method"] for r in runs for c in r["claude"]]}}
    res["all_pass"] = all(res[k]["pass"] for k in ("L1", "L2", "L3"))
    return res


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", default="1,2,3,4,5,6,7,8,9,10")
    p.add_argument("--jobs", type=int, default=80)
    p.add_argument("--output", default=str(HERE / "evidence"))
    p.add_argument("--evaluate", action="store_true")
    a = p.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    if a.evaluate:
        res = evaluate(sorted(out.glob("seed*.json")))
        (out / "result.json").write_text(json.dumps(res, indent=2, sort_keys=True))
        print(json.dumps(res, indent=2, sort_keys=True))
        return
    for s in [int(x) for x in a.seeds.split(",")]:
        r = run_seed(s, a.jobs)
        (out / f"seed{s}.json").write_text(json.dumps(r, sort_keys=True, default=str))
        print(s, r["continuity"], round(mean_value(r["session2"]) - mean_value(r["cold"]), 3), flush=True)


if __name__ == "__main__":
    main()
