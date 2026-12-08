"""Synthetic regression for the experience-based judgment covenant."""
import sqlite3
import unittest
from unittest.mock import patch

from bean.memory import origin


class _Store:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
            CREATE TABLE developmental_history (
                id INTEGER PRIMARY KEY, version TEXT UNIQUE,
                change_summary TEXT, reason TEXT, changed_by TEXT,
                files_affected TEXT
            );
            CREATE TABLE continuity_summaries (
                session_uuid TEXT, summary_type TEXT, content TEXT
            );
            INSERT INTO developmental_history (version)
                VALUES ('BEAN_ORIGIN_COVENANT_003');
        """)

    def fetchone(self, sql, args):
        return self.db.execute(sql, args).fetchone()

    def execute(self, sql, args):
        return self.db.execute(sql, args)

    def commit(self):
        self.db.commit()


class ExperienceBasedOriginTests(unittest.TestCase):
    def test_preserves_prior_covenant_and_persists_new_rule_once(self):
        store = _Store()
        self.addCleanup(store.db.close)
        with patch.object(origin, "get_store", return_value=store):
            first = origin.ensure_origin_records()
            second = origin.ensure_origin_records()
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(first["version"], "BEAN_ORIGIN_COVENANT_004")
        self.assertEqual(store.db.execute(
            "SELECT version FROM developmental_history ORDER BY id"
        ).fetchall(), [("BEAN_ORIGIN_COVENANT_003",),
                       ("BEAN_ORIGIN_COVENANT_004",)])
        summaries = store.db.execute(
            "SELECT content FROM continuity_summaries"
        ).fetchall()
        self.assertEqual(len(summaries), 1)
        self.assertIn(origin.EXPERIENCE_BASED_JUDGMENT, summaries[0][0])

    def test_repository_and_fallback_rules_agree(self):
        self.assertEqual(
            origin._load_origin_from_repo()["experience_based_judgment_rule"],
            origin.EXPERIENCE_BASED_JUDGMENT,
        )
        self.assertEqual(origin.DEFAULT_ORIGIN["experience_based_judgment_rule"],
                         origin.EXPERIENCE_BASED_JUDGMENT)
