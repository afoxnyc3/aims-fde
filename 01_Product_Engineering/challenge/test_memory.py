"""The memory store's own mechanics. What the memory must do for the app is tested in use_case/evals/test_memory.py."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import memory


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = memory.OnboardingMemory()
        self.addCleanup(self.store.close)

    def test_punctuation_in_a_search_is_text_not_query_syntax(self):
        self.store.rule("desk", "approver.personal-training", "Director of Personal Training", "owner")
        for query in ('who approves "personal training"?', "personal-training (PT) AND NOT", "training*", "a:b OR"):
            with self.subTest(query):
                self.store.recall("desk", query)  # must not raise
        self.assertEqual(len(self.store.recall("desk", 'who approves "personal training"?')), 1)
        self.assertEqual(self.store.recall("desk", "?? - ()"), [])

    def test_the_search_index_follows_supersede_and_stays_consistent(self):
        self.store.rule("desk", "approver.cafe", "Food Director", "owner")
        self.store.rule("desk", "approver.cafe", "Beverage Manager", "owner")
        self.assertEqual(self.store.recall("desk", "Food Director"), [])
        self.assertEqual([r.content for r in self.store.recall("desk", "Beverage")], ["Beverage Manager"])
        self.store.db.execute("INSERT INTO rulings_fts(rulings_fts) VALUES ('integrity-check')")  # raises if out of step

    def test_recall_respects_the_character_budget_and_the_limit(self):
        for number in range(6):
            self.store.rule("desk", f"note.{number}", "pool access " + "x" * 90, "owner")
        self.assertEqual(len(self.store.recall("desk", "pool access", limit=4)), 4)
        self.assertEqual(len(self.store.recall("desk", "pool access", budget_chars=250)), 2)

    def test_a_ruling_needs_a_subject_content_and_a_source(self):
        for subject, content, source in (("", "x", "owner"), ("s", " ", "owner"), ("s", "x", "")):
            with self.subTest(subject=subject, content=content, source=source), self.assertRaises(ValueError):
                self.store.rule("desk", subject, content, source)
        with self.assertRaises(ValueError):
            self.store.rule("desk", "s", "x", "owner", valid_from=10.0, valid_to=10.0)

    def test_the_digest_changes_when_a_ruling_changes_or_expires(self):
        empty = self.store.rulings_digest("desk", at=5.0)
        self.store.rule("desk", "approver.cafe", "Food Director", "owner", valid_to=100.0, at=1.0)
        live = self.store.rulings_digest("desk", at=5.0)
        self.assertNotEqual(live, empty)
        self.assertEqual(self.store.rulings_digest("desk", at=100.0), empty)
        self.assertEqual(self.store.rulings_digest("other", at=5.0), empty)

    def test_approver_subjects_are_stable_keys(self):
        self.assertEqual(memory.approver_subject("Personal Training"), "approver.personal-training")
        self.assertEqual(memory.approver_subject("  Member  Services "), "approver.member-services")


class DefaultTests(unittest.TestCase):
    def test_memory_is_off_unless_a_path_is_set(self):
        with patch.dict(os.environ, {"MEMORY_PATH": ""}):
            self.assertIsNone(memory.default())
            self.assertIsNone(memory.remembered_approver("Hospitality"))

    def test_the_file_persists_between_stores_and_the_scope_comes_from_the_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "memory.db")
            self.addCleanup(memory.reset_default)
            with patch.dict(os.environ, {"MEMORY_PATH": path, "MEMORY_SCOPE": "desk-a"}):
                memory.default().rule("desk-a", memory.approver_subject("Cafe"), "Food Director", "owner")
                self.assertEqual(memory.remembered_approver("Cafe"), "Food Director")
                second = memory.OnboardingMemory(path)
                self.assertEqual(second.current("desk-a", "approver.cafe").content, "Food Director")
                second.close()
            with patch.dict(os.environ, {"MEMORY_PATH": path, "MEMORY_SCOPE": "desk-b"}):
                self.assertIsNone(memory.remembered_approver("Cafe"))
            memory.reset_default()  # close the file before its folder goes


if __name__ == "__main__":
    unittest.main()
