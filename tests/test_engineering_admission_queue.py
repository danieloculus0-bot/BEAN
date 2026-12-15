import json
import sqlite3
import unittest
from unittest.mock import Mock
from bean.runtime.goal_cycle import GoalCycle, SCHEMA


class QueueAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE cognition_goal_proposals (
          id INTEGER PRIMARY KEY, proposal_id TEXT UNIQUE, status TEXT,
          approval_required TEXT, action_type TEXT, priority INTEGER,
          action_detail TEXT, motivation TEXT, goal_state TEXT);
        """ + SCHEMA)
        for pid, tool, priority in [('cad', 'cad_reason', 1), ('ordinary', 'last_sign', 2)]:
            self.db.execute("INSERT INTO cognition_goal_proposals VALUES (NULL,?,'pending','none','run_experiment',?,?,?,?)",
                            (pid, priority, json.dumps({'tool':tool}), 'test', 'test'))
        self.db.commit()
        self.cycle = GoalCycle.__new__(GoalCycle)
        self.cycle.actions = {'run_experiment': lambda goal: None}
        self.cycle.store = Mock()
        self.cycle.store._conn.return_value = self.db
        self.cycle.admission_filters = {}
        self.cycle.admission_observations = {}

    def test_defer_without_claim_or_failed_receipt(self):
        gate = Mock(return_value={'allowed':False,'reason':'cpu_busy'})
        self.cycle.register_admission('cad_reason', gate)
        self.assertEqual(self.cycle._claim()['proposal_id'],'ordinary')
        self.assertIsNone(self.cycle._claim())
        row = self.db.execute("SELECT status FROM cognition_goal_proposals WHERE proposal_id='cad'").fetchone()
        self.assertEqual(row['status'],'pending')
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM bean_goal_runs WHERE proposal_id='cad'").fetchone()[0],0)
        gate.return_value = {'allowed':True,'reason':'headroom_available'}
        self.assertEqual(self.cycle._claim()['proposal_id'],'cad')
        self.assertIsNone(self.cycle._claim())

    def test_filter_failure_defers_only_gated_tool(self):
        self.cycle.register_admission('cad_reason',Mock(side_effect=OSError('telemetry unavailable')))
        self.assertEqual(self.cycle._claim()['proposal_id'],'ordinary')
        self.assertEqual(self.cycle.admission_observations['cad_reason']['reason'],'admission_error')
        self.assertIsNone(self.cycle._claim())
