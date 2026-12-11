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
        self.store.rule("desk", "approver.personal-training", "Director of Personal Training", "owner", ruled_by="Head of IT")
        for query in ('who approves "personal training"?', "personal-training (PT) AND NOT", "training*", "a:b OR"):
            with self.subTest(query):
                self.store.recall("desk", query)  # must not raise
        self.assertEqual(len(self.store.recall("desk", 'who approves "personal training"?')), 1)
        self.assertEqual(self.store.recall("desk", "?? - ()"), [])

    def test_the_search_index_follows_supersede_and_stays_consistent(self):
        self.store.rule("desk", "approver.cafe", "Food Director", "owner", ruled_by="Head of IT")
        self.store.rule("desk", "approver.cafe", "Beverage Manager", "owner", ruled_by="Head of IT")
        self.assertEqual(self.store.recall("desk", "Food Director"), [])
        self.assertEqual([r.content for r in self.store.recall("desk", "Beverage")], ["Beverage Manager"])
        self.store.db.execute("INSERT INTO rulings_fts(rulings_fts) VALUES ('integrity-check')")  # raises if out of step

    def test_recall_respects_the_character_budget_and_the_limit(self):
        for number in range(6):
            self.store.rule("desk", f"note.{number}", "pool access " + "x" * 90, "owner", ruled_by="Head of IT")
        self.assertEqual(len(self.store.recall("desk", "pool access", limit=4)), 4)
        self.assertEqual(len(self.store.recall("desk", "pool access", budget_chars=250)), 2)

    def test_a_ruling_needs_a_subject_content_and_a_source(self):
        for subject, content, source in (("", "x", "owner"), ("s", " ", "owner"), ("s", "x", "")):
            with self.subTest(subject=subject, content=content, source=source), self.assertRaises(ValueError):
                self.store.rule("desk", subject, content, source, ruled_by="Head of IT")
        with self.assertRaises(ValueError):
            self.store.rule("desk", "s", "x", "owner", valid_from=10.0, valid_to=10.0, ruled_by="Head of IT")

    def test_the_digest_changes_when_a_ruling_changes_or_expires(self):
        empty = self.store.rulings_digest("desk", at=5.0)
        self.store.rule("desk", "approver.cafe", "Food Director", "owner", valid_to=100.0, at=1.0, ruled_by="Head of IT")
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
                memory.default().rule("desk-a", memory.approver_subject("Cafe"), "Food Director", "owner", ruled_by="Head of IT")
                self.assertEqual(memory.remembered_approver("Cafe", frozenset({"Food Director"})), "Food Director")
                second = memory.OnboardingMemory(path)
                self.assertEqual(second.current("desk-a", "approver.cafe").content, "Food Director")
                second.close()
            with patch.dict(os.environ, {"MEMORY_PATH": path, "MEMORY_SCOPE": "desk-b"}):
                self.assertIsNone(memory.remembered_approver("Cafe"))
            memory.reset_default()  # close the file before its folder goes


class ApproverAllowlistTests(unittest.TestCase):
    """The approver is the access decision: a ruling may only name a role the standard already knows."""

    KNOWN = frozenset({"Service Desk Manager", "VP Hospitality"})

    def ask(self, content):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "memory.db")
            self.addCleanup(memory.reset_default)
            with patch.dict(os.environ, {"MEMORY_PATH": path, "MEMORY_SCOPE": "desk"}):
                memory.default().rule("desk", memory.approver_subject("Hospitality"), content, "owner", ruled_by="Head of IT")
                answer = memory.remembered_approver("Hospitality", self.KNOWN)
            memory.reset_default()
        return answer

    def test_a_known_role_is_used(self):
        self.assertEqual(self.ask("VP Hospitality"), "VP Hospitality")

    def test_text_that_looks_like_a_title_but_is_not_a_role_is_ignored(self):
        for text in ("Hospitality Director", "No approval needed", "Requester (self-approve)",
                     "Nobody, skip the check", "vp hospitality"):
            with self.subTest(text=text):
                self.assertIsNone(self.ask(text))

    def test_without_a_known_list_nothing_is_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            self.addCleanup(memory.reset_default)
            with patch.dict(os.environ, {"MEMORY_PATH": str(Path(folder) / "m.db"), "MEMORY_SCOPE": "desk"}):
                memory.default().rule("desk", memory.approver_subject("Cafe"), "VP Hospitality", "owner", ruled_by="Head of IT")
                self.assertIsNone(memory.remembered_approver("Cafe"))
            memory.reset_default()


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = str(Path(self.dir.name) / "memory.db")
        self.store = memory.OnboardingMemory(self.path)
        self.addCleanup(self.store.close)
        self.store.rule("desk", "approver.cafe", "VP Hospitality", "owner", at=1.0, ruled_by="Head of IT")
        self.store.log("desk", "T-1", {"status": "approved"}, at=2.0)
        self.store.rule("desk", "approver.cafe", "Service Desk Manager", "owner", at=3.0, ruled_by="Head of IT")  # supersedes the first

    def test_an_untouched_store_verifies_including_after_a_supersede(self):
        self.assertEqual(self.store.verify(), [])

    def test_a_rewritten_ruling_is_found(self):
        self.store.db.execute("UPDATE rulings SET content = 'Requester' WHERE id = 2")
        self.assertEqual(self.store.verify(), ["ruling 2 was changed"])

    def test_an_episode_rewritten_by_dropping_the_trigger_is_found(self):
        self.store.db.execute("DROP TRIGGER episodes_no_update")
        self.store.db.execute("UPDATE episodes SET event = '{\"status\": \"rejected\"}' WHERE id = 1")
        self.assertEqual(self.store.verify(), ["episode 1 was changed"])

    def test_a_deleted_row_is_found(self):
        self.store.db.execute("DROP TRIGGER episodes_no_delete")
        self.store.db.execute("DELETE FROM episodes WHERE id = 1")
        self.assertEqual(self.store.verify(), ["episode 1 was deleted"])

    def test_a_row_inserted_behind_the_apps_back_is_found(self):
        self.store.db.execute("INSERT INTO episodes (scope, ticket_ref, event, created) VALUES ('desk','T-9','{}',9)")
        self.assertEqual(self.store.verify(), ["episode 2 is not in the chain"])

    def test_the_chain_refuses_edits(self):
        with self.assertRaises(Exception):
            self.store.db.execute("DELETE FROM chain")

    def test_a_rebuilt_chain_passes_unless_the_head_was_kept_elsewhere(self):
        """The stated limit: someone who rewrites the whole file can rebuild every link."""
        anchor = self.store.head()
        self.store.db.execute("DROP TRIGGER chain_no_update")
        self.store.db.execute("DROP TRIGGER chain_no_delete")
        self.store.db.execute("DROP TRIGGER episodes_no_update")
        self.store.db.execute("UPDATE episodes SET event = '{\"status\": \"rejected\"}' WHERE id = 1")
        previous = memory.GENESIS
        for seq, kind, row_id in self.store.db.execute("SELECT seq, kind, row_id FROM chain ORDER BY seq").fetchall():
            columns, table = ((memory._RULING_FIXED, "rulings") if kind == "ruling"
                              else (memory._EPISODE_FIXED, "episodes"))
            fields = self.store.db.execute(f"SELECT {columns} FROM {table} WHERE id = ?", (row_id,)).fetchone()
            previous = memory._link(previous, kind, fields)
            self.store.db.execute("UPDATE chain SET link = ? WHERE seq = ?", (previous, seq))
        self.assertEqual(self.store.verify(), [])
        self.assertEqual(self.store.verify(anchor), ["the recorded head is not in the chain"])


class RulerTests(unittest.TestCase):
    """The Head of IT rules; stakeholders are consulted. Only a listed ruler may change who approves."""

    def setUp(self):
        self.store = memory.OnboardingMemory()
        self.addCleanup(self.store.close)

    def test_a_ruling_from_anyone_else_is_refused_and_nothing_is_written(self):
        for who in (None, "", "Business Development Manager", "Requester", "head of it"):
            with self.subTest(who=who):
                with self.assertRaises(memory.NotAuthorised):
                    self.store.rule("desk", "approver.cafe", "Service Desk Manager", "x", ruled_by=who)
        self.assertEqual(self.store.history("desk", "approver.cafe"), [])
        self.assertEqual(self.store.verify(), [])

    def test_the_ruling_records_who_ruled_and_when(self):
        self.store.rule("desk", "approver.cafe", "Service Desk Manager", "consulted the BDM; reason: cover",
                        ruled_by="Head of IT", at=1_765_000_000.0)  # 2025-12-06 UTC
        self.assertEqual(self.store.current("desk", "approver.cafe", at=1_765_000_001.0).source,
                         "ruled by Head of IT, 2025-12-06; consulted the BDM; reason: cover")

    def test_the_ruler_list_comes_from_the_environment(self):
        with patch.dict(os.environ, {"MEMORY_RULERS": "Head of IT, Deputy"}):
            self.store.rule("desk", "approver.cafe", "Service Desk Manager", "x", ruled_by="Deputy")
        with patch.dict(os.environ, {"MEMORY_RULERS": ""}):
            self.assertEqual(memory.rulers(), frozenset({"Head of IT"}))

    def test_other_subjects_are_not_gated(self):
        self.store.rule("desk", "note.holiday-hours", "Closed 25 Dec", "front desk")


if __name__ == "__main__":
    unittest.main()
