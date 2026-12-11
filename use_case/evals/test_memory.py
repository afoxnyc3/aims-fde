"""TC7: the tests that would catch the memory when it stops working. No model calls.

    uv run --project 01_Product_Engineering/challenge python -m unittest discover -s use_case/evals

Each class is one way the memory can be useless, and fails when it is:
  Staleness     a changed ruling still answers with the old value
  CostSaving    a repeat trigger on an unchanged ticket still pays for a model call,
                or a changed ticket is answered from memory
  Truthfulness  the account of a run differs from what happened
  Leakage       one scope reads another's rulings, runs or kept answers

The pipeline here is the real one (schema.solve, standard_v02, memory.solve_remembered) on a
synthetic standard. Only the model call is replaced, by a stub that counts how often it is
called: that count is this file's own record of what happened, kept apart from the memory.
"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1] / "01_Product_Engineering" / "challenge"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

import app  # noqa: E402
import llm  # noqa: E402
import memory  # noqa: E402
import onboarding  # noqa: E402
from schema import Request, Status, solve  # noqa: E402

STANDARD = """
version: "0.2-test"
business_unit: {id: "unit-test", name: "Test Unit"}
venues: {in_club: ["Club A", "Club B"]}
out_of_scope_business_units: []
out_of_scope_venue_prefixes: []
aliases: {}
roles:
  - {title: "Host", staff_login: true, company_mailbox: false, account_role: "Desk Associate", group: "Hospitality"}
"""
TABLE_OWNER = "VP Hospitality or Business Development Manager (Fitness)"  # standard_v02.BUSINESS_UNIT_OWNERS
DAY = 86400.0
DESK, OTHER = "service-desk", "second-desk"


def facts(**changes):
    values = dict(request_kind="onboarding", person_name="Example Hire", job_title="Host",
                  employee_email="hire@example.invalid", start_date="2026-12-01", venue_names=["Club A"],
                  business_unit=None, login_required=True, person_id=None, personal_trainer_level=None,
                  ambiguous_identity=False, additional_access_request=None)
    values.update(changes)
    return onboarding.ExtractedTicket(**values)


EXCEPTION = dict(additional_access_request="same access as a colleague")


class MemoryCase(unittest.TestCase):
    """A fresh database file and the synthetic standard for every test."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        standard = Path(folder.name) / "standard.yaml"
        standard.write_text(STANDARD)
        self.db_path = str(Path(folder.name) / "memory.db")
        environment = patch.dict(os.environ, {"ONBOARDING_STANDARD": str(standard), "MEMORY_PATH": self.db_path,
                                              "MEMORY_SCOPE": DESK, "MEMORY_EXPLAIN": "1"})
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ONBOARDING_STANDARD_DIR", "ONBOARDING_STANDARD_VERSION"):
            os.environ.pop(name, None)
        memory.reset_default()
        self.store = memory.default()
        self.addCleanup(memory.reset_default)  # closes the file before its folder is removed (LIFO)
        self.model_calls = 0  # this file's own count of what happened

    def run_ticket(self, extracted, text="Synthetic ticket", ref="T-1", scope=DESK):
        def counted(_request):
            self.model_calls += 1
            return extracted

        with patch("onboarding.extract_ticket", side_effect=counted):
            return memory.solve_remembered(Request(ticket_ref=ref, ticket_text=text, comments=[]),
                                           solve, self.store, scope)


class StalenessTests(MemoryCase):
    """Supersede-on-write, plus a validity window for facts that expire."""

    def test_a_changed_ruling_returns_the_new_value_and_never_the_old(self):
        subject = memory.approver_subject("Hospitality")
        self.store.rule(DESK, subject, "VP Hospitality", "owner, 2026-11-10", at=100.0, ruled_by="Head of IT")
        self.store.rule(DESK, subject, "Business Development Manager (Fitness)", "owner, 2026-11-28", at=200.0, ruled_by="Head of IT")

        self.assertEqual(self.store.current(DESK, subject).content, "Business Development Manager (Fitness)")
        found = self.store.recall(DESK, "who approves hospitality exceptions approver director lead")
        self.assertEqual([ruling.content for ruling in found], ["Business Development Manager (Fitness)"])
        # The old words no longer find anything, and the old row is kept as history, marked.
        self.assertEqual(self.store.recall(DESK, "Director"), [])
        history = self.store.history(DESK, subject)
        self.assertEqual([(r.content, r.superseded_at) for r in history],
                         [("VP Hospitality", 200.0), ("Business Development Manager (Fitness)", None)])

    def test_the_database_refuses_a_second_live_entry_for_one_subject(self):
        self.store.rule(DESK, "approver.hospitality", "VP Hospitality", "owner", ruled_by="Head of IT")
        self.store.rule(DESK, "approver.hospitality", "Service Desk Manager", "owner", valid_to=4_000_000_000.0, ruled_by="Head of IT")
        # One live standing ruling and one live interim ruling per subject; a second of either is refused.
        with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE"):  # from the unique index
            self.store.db.execute("INSERT INTO rulings (scope, subject, content, source, created) "
                                  "VALUES (?,?,?,?,?)", (DESK, "approver.hospitality", "Someone Else", "x", 1.0))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE"):
            self.store.db.execute("INSERT INTO rulings (scope, subject, content, source, created, valid_to) "
                                  "VALUES (?,?,?,?,?,?)", (DESK, "approver.hospitality", "Other Cover", "x", 1.0, 9.0))

    def test_the_pipeline_names_the_current_owner_after_a_change(self):
        before = self.run_ticket(facts(**EXCEPTION))
        self.assertEqual(before.approval_owner_role, TABLE_OWNER)  # no ruling: the standard's table

        self.store.rule(DESK, memory.approver_subject("Hospitality"), "VP Hospitality", "owner, 2026-11-10", ruled_by="Head of IT")
        self.assertEqual(self.run_ticket(facts(**EXCEPTION)).approval_owner_role, "VP Hospitality")

        self.store.rule(DESK, memory.approver_subject("Hospitality"), "Business Development Manager (Fitness)", "owner, 2026-11-28", ruled_by="Head of IT")
        after = self.run_ticket(facts(**EXCEPTION))
        self.assertEqual(after.approval_owner_role, "Business Development Manager (Fitness)")
        self.assertNotIn("VP Hospitality", after.model_dump_json())

    def test_an_expired_ruling_stops_applying_and_the_standard_answers_again(self):
        subject = memory.approver_subject("Hospitality")
        self.store.rule(DESK, subject, "Service Desk Manager", "owner, cover for 30 days",
                        valid_from=1000.0, valid_to=1000.0 + 30 * DAY, at=1000.0, ruled_by="Head of IT")
        self.assertEqual(self.store.current(DESK, subject, at=1000.0 + 29 * DAY).content, "Service Desk Manager")
        self.assertIsNone(self.store.current(DESK, subject, at=1000.0 + 30 * DAY))
        self.assertIsNone(self.store.current(DESK, subject, at=999.0))
        self.assertEqual(self.store.recall(DESK, "interim cover manager", at=1000.0 + 31 * DAY), [])
        # In the app, "now" is far past that window, so the pipeline falls back to the table.
        self.assertEqual(self.run_ticket(facts(**EXCEPTION)).approval_owner_role, TABLE_OWNER)

    def test_interim_cover_lies_over_the_standing_ruling_and_ends_with_its_window(self):
        subject = memory.approver_subject("Hospitality")
        self.store.rule(DESK, subject, "VP Hospitality", "owner, standing", at=100.0, ruled_by="Head of IT")
        self.store.rule(DESK, subject, "Service Desk Manager", "owner, cover for 30 days",
                        valid_from=1000.0, valid_to=1000.0 + 30 * DAY, at=500.0, ruled_by="Head of IT")
        self.assertEqual(self.store.current(DESK, subject, at=999.0).content, "VP Hospitality")  # not yet
        during = 1000.0 + 5 * DAY
        self.assertEqual(self.store.current(DESK, subject, at=during).content, "Service Desk Manager")
        self.assertEqual([r.content for r in self.store.recall(DESK, "hospitality director interim cover", at=during)],
                         ["Service Desk Manager"])  # the standing one is hidden while the cover applies
        after = 1000.0 + 30 * DAY
        self.assertEqual(self.store.current(DESK, subject, at=after).content, "VP Hospitality")
        # A new standing ruling is the owner's latest word: it replaces the standing one and ends the cover.
        self.store.rule(DESK, subject, "Business Development Manager (Fitness)", "owner, standing", at=during, ruled_by="Head of IT")
        self.assertEqual(self.store.current(DESK, subject, at=during + 1).content, "Business Development Manager (Fitness)")

    def test_a_replaced_interim_ruling_does_not_come_back(self):
        """The cover is rescheduled: the first window is withdrawn, even though its dates still say it applies."""
        subject = memory.approver_subject("Hospitality")
        self.store.rule(DESK, subject, "VP Hospitality", "owner, standing", at=100.0, ruled_by="Head of IT")
        self.store.rule(DESK, subject, "CTO", "owner", valid_from=1000.0, valid_to=5000.0, at=500.0, ruled_by="Head of IT")
        self.store.rule(DESK, subject, "Senior Director IT", "owner", valid_from=3000.0, valid_to=5000.0, at=600.0, ruled_by="Head of IT")
        self.assertEqual(self.store.current(DESK, subject, at=2000.0).content, "VP Hospitality")
        self.assertEqual(self.store.recall(DESK, "cover manager one", at=2000.0), [])
        self.assertEqual(self.store.current(DESK, subject, at=4000.0).content, "Senior Director IT")

    def test_a_run_that_crosses_the_start_of_a_window_uses_one_moment_throughout(self):
        """The clock passes an interim ruling's start while the model is working."""
        subject = memory.approver_subject("Hospitality")
        self.store.rule(DESK, subject, "VP Hospitality", "owner, standing", at=100.0, ruled_by="Head of IT")
        self.store.rule(DESK, subject, "Service Desk Manager", "owner", valid_from=2000.0, valid_to=3000.0, at=200.0, ruled_by="Head of IT")
        clock = iter([1999.0])  # the run starts before the window; every later reading is inside it
        with patch("memory.time.time", side_effect=lambda: next(clock, 2500.0)):
            crossing = self.run_ticket(facts(**EXCEPTION))
        self.assertEqual(crossing.approval_owner_role, "VP Hospitality")
        with patch("memory.time.time", return_value=3500.0):  # after the window: the standing owner, not the cover
            self.assertEqual(self.run_ticket(facts(**EXCEPTION)).approval_owner_role, "VP Hospitality")

    def test_an_answer_is_not_kept_when_a_ruling_changes_during_the_run(self):
        subject = memory.approver_subject("Hospitality")

        def ruled_meanwhile(request):
            self.store.rule(DESK, subject, "VP Hospitality", "owner, during the run", ruled_by="Head of IT")
            return solve(request)

        with patch("onboarding.extract_ticket", return_value=facts(**EXCEPTION)):
            memory.solve_remembered(Request(ticket_ref="T-1", ticket_text="Synthetic ticket", comments=[]),
                                    ruled_meanwhile, self.store, DESK)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM replays").fetchone()[0], 0)
        self.assertEqual(self.run_ticket(facts(**EXCEPTION)).approval_owner_role, "VP Hospitality")
        self.assertEqual(self.model_calls, 1)  # worked again, not answered from the run that straddled the change

    def test_a_new_ruling_stops_an_old_answer_being_returned_for_the_same_ticket(self):
        first = self.run_ticket(facts(**EXCEPTION))
        self.store.rule(DESK, memory.approver_subject("Hospitality"), "VP Hospitality", "owner, 2026-11-10", ruled_by="Head of IT")
        second = self.run_ticket(facts(**EXCEPTION))
        self.assertEqual(self.model_calls, 2)  # not answered from memory: the answer would be stale
        self.assertNotEqual(first.approval_owner_role, second.approval_owner_role)


class CostSavingTests(MemoryCase):
    """Counted in model calls: the pipeline makes one extraction call per run (two if it retries)."""

    def test_a_repeat_trigger_on_an_unchanged_ticket_makes_no_model_call(self):
        first = self.run_ticket(facts())
        calls_for_first = self.model_calls
        second = self.run_ticket(facts())
        calls_for_second = self.model_calls - calls_for_first

        self.assertEqual(first.status, Status.RECOMMENDED)
        self.assertEqual(calls_for_first, 1)
        self.assertLess(calls_for_second, calls_for_first)
        self.assertEqual(calls_for_second, 0)
        self.assertEqual(second, first)

    def test_without_memory_the_repeat_costs_the_same_again(self):
        """The control: this is what the saving is measured against."""
        request = Request(ticket_ref="T-1", ticket_text="Synthetic ticket", comments=[])
        with patch.dict(os.environ, {"MEMORY_PATH": ""}), \
             patch("onboarding.extract_ticket", return_value=facts()) as model:
            for _ in range(2):
                app.recommend_onboarding_access(request.model_dump_json())
        self.assertEqual(model.call_count, 2)

    def test_the_endpoint_uses_the_memory_when_it_is_configured(self):
        request = Request(ticket_ref="T-1", ticket_text="Synthetic ticket", comments=[])
        with patch("onboarding.extract_ticket", return_value=facts()) as model:
            replies = [app.recommend_onboarding_access(request.model_dump_json()) for _ in range(3)]
        self.assertEqual(model.call_count, 1)
        self.assertEqual(len(set(replies)), 1)

    def test_a_changed_ticket_is_worked_again(self):
        self.run_ticket(facts(), text="Synthetic ticket")
        self.run_ticket(facts(start_date="2026-12-08"), text="Synthetic ticket. Start date moved to 8 December.")
        self.assertEqual(self.model_calls, 2)

    def test_a_changed_standard_is_worked_again(self):
        self.run_ticket(facts())
        standard = Path(os.environ["ONBOARDING_STANDARD"])
        standard.write_text(STANDARD.replace('"0.2-test"', '"0.3-test"'))
        again = self.run_ticket(facts())
        self.assertEqual(self.model_calls, 2)
        self.assertEqual(again.answer.standard_version, "0.3-test")

    def test_a_changed_model_or_model_server_is_worked_again(self):
        """Patched where llm.py keeps them, which is what the pipeline calls."""
        self.run_ticket(facts())
        with patch.object(llm, "MODEL", "another-model"):
            self.run_ticket(facts())
        self.assertEqual(self.model_calls, 2)
        with patch.object(llm, "API_BASE", "https://another-server.invalid"):
            self.run_ticket(facts())
        self.assertEqual(self.model_calls, 3)

    def test_a_standard_version_that_no_longer_matches_fails_safely_instead_of_replaying(self):
        self.assertEqual(self.run_ticket(facts()).status, Status.RECOMMENDED)
        with patch.dict(os.environ, {"ONBOARDING_STANDARD_VERSION": "9.9"}):  # the file still says 0.2-test
            self.assertEqual(self.run_ticket(facts()).status, Status.FAILED)

    def test_an_answer_made_while_a_ruling_could_not_be_read_is_not_kept(self):
        self.store.rule(DESK, memory.approver_subject("Hospitality"), "VP Hospitality", "owner", ruled_by="Head of IT")
        with patch.object(self.store, "current", side_effect=sqlite3.OperationalError("database is locked")):
            self.assertEqual(self.run_ticket(facts(**EXCEPTION)).approval_owner_role, TABLE_OWNER)
        # The database is back: the same ticket is worked again and gets the ruling.
        self.assertEqual(self.run_ticket(facts(**EXCEPTION)).approval_owner_role, "VP Hospitality")
        self.assertEqual(self.model_calls, 2)

    def test_a_reference_with_spaces_is_found_again_as_sent(self):
        for _ in range(2):
            self.run_ticket(facts(), ref="T-9 ")
        self.assertEqual(self.model_calls, 1)
        self.assertEqual([e.event["pipeline_ran"] for e in self.store.episodes(DESK, "T-9 ")], [True, False])

    def test_a_kept_answer_older_than_the_retention_is_not_returned(self):
        self.run_ticket(facts())
        with patch.dict(os.environ, {"MEMORY_REPLAY_DAYS": "0"}):
            self.run_ticket(facts())
        self.assertEqual(self.model_calls, 2)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM replays").fetchone()[0], 1)  # only the new one

    def test_an_expired_answer_is_not_returned_even_when_it_could_not_be_deleted(self):
        self.run_ticket(facts())
        with patch.dict(os.environ, {"MEMORY_REPLAY_DAYS": "0"}), \
             patch.object(self.store, "forget_replays", side_effect=sqlite3.OperationalError("read-only database")):
            self.run_ticket(facts())
        self.assertEqual(self.model_calls, 2)

    def test_a_broken_database_never_costs_the_answer(self):
        request = Request(ticket_ref="T-1", ticket_text="Synthetic ticket", comments=[])
        broken = sqlite3.OperationalError("disk I/O error")
        with patch("onboarding.extract_ticket", return_value=facts(**EXCEPTION)):
            with patch.object(self.store, "replay", side_effect=broken):  # fails before the run
                self.assertEqual(memory.solve_remembered(request, solve, self.store, DESK).status, Status.HUMAN_REVIEW)
            with patch.object(self.store, "log", side_effect=broken):  # fails after the model call was paid for
                self.assertEqual(memory.solve_remembered(request, solve, self.store, DESK).status, Status.HUMAN_REVIEW)
            with patch.object(self.store, "current", side_effect=broken):  # fails inside the pipeline
                reply = memory.solve_remembered(request, solve, self.store, DESK)
            self.assertEqual(reply.approval_owner_role, TABLE_OWNER)
            with patch("memory.default", side_effect=broken):  # the file cannot be opened at all
                self.assertEqual(json.loads(app.recommend_onboarding_access(request.model_dump_json()))["status"],
                                 "human_review")

    def test_a_failed_run_is_not_kept(self):
        with patch("onboarding.extract_ticket", side_effect=onboarding.ExtractionError("provider down")):
            failed = memory.solve_remembered(Request(ticket_ref="T-1", ticket_text="Synthetic ticket", comments=[]),
                                             solve, self.store, DESK)
        self.assertEqual(failed.status, Status.FAILED)
        self.assertEqual(self.run_ticket(facts()).status, Status.RECOMMENDED)
        self.assertEqual(self.model_calls, 1)  # the retry reached the model; the failure was not replayed


class TruthfulnessTests(MemoryCase):
    """The account of a run is checked against this file's own record, not against itself."""

    def test_the_account_matches_what_happened(self):
        happened = []  # written here, from the Responses this test received
        for extracted in (facts(**EXCEPTION), facts(**EXCEPTION)):
            calls_before = self.model_calls
            response = self.run_ticket(extracted)
            happened.append({"status": response.status.value, "review_reason": response.review_reason,
                             "approval_owner_role": response.approval_owner_role,
                             "pipeline_ran": self.model_calls > calls_before})

        account = json.loads(app.explain_onboarding_decision("T-1"))
        told = [{name: run[name] for name in happened[0]} for run in account["runs"]]
        self.assertEqual(told, happened)
        self.assertEqual([run["pipeline_ran"] for run in account["runs"]], [True, False])
        self.assertEqual(account["runs"][1]["replay_of"], account["runs"][0]["episode"])
        self.assertEqual(memory.explanation_mismatches(account, self.store.episodes(DESK, "T-1")), [])

    def test_the_log_records_the_status_returned_not_the_prose_around_it(self):
        """A Response whose wording says one thing and whose status says another is logged by status."""
        def misleading(request):
            response = solve(request)
            return response.model_copy(update={"rationale": "Recommended: standard access approved by the owner."})

        with patch("onboarding.extract_ticket", return_value=facts(**EXCEPTION)):
            memory.solve_remembered(Request(ticket_ref="T-1", ticket_text="Synthetic ticket", comments=[]),
                                    misleading, self.store, DESK)
        run = memory.explain(self.store, DESK, "T-1")["runs"][0]
        self.assertEqual((run["status"], run["review_reason"]), ("human_review", "exception"))

    def test_a_plausible_false_account_is_caught(self):
        self.run_ticket(facts(**EXCEPTION))
        self.run_ticket(facts(**EXCEPTION))
        episodes = self.store.episodes(DESK, "T-1")
        true_account = memory.explain(self.store, DESK, "T-1")

        def altered(run_index, **changes):
            account = json.loads(json.dumps(true_account))
            account["runs"][run_index].update(changes)
            return account

        false_accounts = {
            "says it recommended": altered(0, status="recommended", review_reason=None),
            "names another approver": altered(0, approval_owner_role="Service Desk Manager"),
            "says the repeat was worked afresh": altered(1, pipeline_ran=True, replay_of=None),
            "cites another standard version": altered(0, standard_version="9.9"),
            "leaves a run out": {"ticket_ref": "T-1", "runs": true_account["runs"][:1]},
            "is about another ticket": {"ticket_ref": "T-2", "runs": true_account["runs"]},
            "points at another log entry": altered(0, episode=true_account["runs"][0]["episode"] + 50),
            "gives a yes where the log has an entry number": altered(1, replay_of=True),
            "is not an account at all": {"summary": "It followed the standard."},
        }
        for name, account in false_accounts.items():
            with self.subTest(name):
                self.assertNotEqual(memory.explanation_mismatches(account, episodes), [])

    def test_the_log_cannot_be_edited_or_deleted(self):
        self.run_ticket(facts())
        original = self.store.episodes(DESK, "T-1")
        replace = (f"INSERT OR REPLACE INTO episodes (id, scope, ticket_ref, event, created) "
                   f"VALUES ({original[0].id}, '{DESK}', 'T-1', '{{}}', 1.0)")
        for statement in ("UPDATE episodes SET event = '{}'", "DELETE FROM episodes", replace):
            with self.subTest(statement), self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                self.store.db.execute(statement)
        self.assertEqual(self.store.episodes(DESK, "T-1"), original)

    def test_a_caller_cannot_grow_the_log_without_limit(self):
        """No sign-in yet, and the log cannot be deleted from, so what it accepts is bounded."""
        size = lambda: self.store.db.execute("SELECT count(*), coalesce(sum(length(ticket_ref)), 0) "  # noqa: E731
                                             "FROM episodes").fetchone()
        huge = "T-" + "9" * 1_000_000
        self.assertEqual(self.run_ticket(facts(), ref=huge).status, Status.RECOMMENDED)  # worked, not logged
        self.assertEqual(size(), (0, 0))
        with patch.dict(os.environ, {"MEMORY_MAX_EPISODES": "2"}):
            for number in range(5):
                self.assertEqual(self.run_ticket(facts(), ref=f"T-{number}").status, Status.RECOMMENDED)
        self.assertEqual(size()[0], 2)
        # A full log does not stop kept answers expiring.
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM replays").fetchone()[0], 2)
        with patch.dict(os.environ, {"MEMORY_MAX_EPISODES": "2", "MEMORY_REPLAY_DAYS": "0"}):
            self.run_ticket(facts(), ref="T-9")
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM replays").fetchone()[0], 0)

    def test_forgetting_kept_answers_leaves_the_log(self):
        self.run_ticket(facts())
        self.assertEqual(self.store.forget_replays(DESK, older_than_days=0, at=4_000_000_000.0), 1)
        self.assertEqual(len(self.store.episodes(DESK, "T-1")), 1)
        self.run_ticket(facts())
        self.assertEqual(self.model_calls, 2)  # nothing kept, so the ticket is worked again


class LeakageTests(MemoryCase):
    """Two scopes, the same subject, the same ticket reference, the same question."""

    def test_neither_scope_reads_the_others_ruling(self):
        subject = memory.approver_subject("Hospitality")
        self.store.rule(DESK, subject, "VP Hospitality", "owner A", ruled_by="Head of IT")
        self.store.rule(OTHER, subject, "VP Hospitality", "owner B", ruled_by="Head of IT")
        question = "who approves hospitality exceptions director"

        self.assertEqual(self.store.current(DESK, subject).content, "VP Hospitality")
        self.assertEqual(self.store.current(OTHER, subject).content, "VP Hospitality")
        self.assertEqual([r.content for r in self.store.recall(DESK, question)], ["VP Hospitality"])
        self.assertEqual([r.content for r in self.store.recall(OTHER, question)], ["VP Hospitality"])
        self.assertEqual([r.scope for r in self.store.history(DESK, subject)], [DESK])

    def test_a_ruling_in_one_scope_does_not_supersede_the_others(self):
        self.store.rule(DESK, "approver.hospitality", "VP Hospitality", "owner A", ruled_by="Head of IT")
        self.store.rule(OTHER, "approver.hospitality", "VP Hospitality", "owner B", ruled_by="Head of IT")
        self.store.rule(OTHER, "approver.hospitality", "Events Manager", "owner B", ruled_by="Head of IT")
        self.assertEqual(self.store.current(DESK, "approver.hospitality").content, "VP Hospitality")

    def test_neither_scope_reads_the_others_runs_or_kept_answers(self):
        self.run_ticket(facts(), scope=DESK)
        self.assertEqual(self.store.episodes(OTHER, "T-1"), [])
        self.assertEqual(memory.explain(self.store, OTHER, "T-1")["runs"], [])
        # The same ticket reference in the other scope is worked afresh, not answered from the first scope.
        self.run_ticket(facts(), scope=OTHER)
        self.assertEqual(self.model_calls, 2)
        self.assertEqual(len(self.store.episodes(DESK, "T-1")), 1)

    def test_the_pipeline_reads_rulings_from_the_scope_of_the_run_not_the_environment(self):
        """MEMORY_SCOPE is the first desk here; the run is for the second."""
        subject = memory.approver_subject("Hospitality")
        self.store.rule(DESK, subject, "Business Development Manager (Fitness)", "owner A", ruled_by="Head of IT")
        self.assertEqual(self.run_ticket(facts(**EXCEPTION), scope=OTHER).approval_owner_role, TABLE_OWNER)
        self.store.rule(OTHER, subject, "VP Hospitality", "owner B", ruled_by="Head of IT")
        self.assertEqual(self.run_ticket(facts(**EXCEPTION), scope=OTHER).approval_owner_role, "VP Hospitality")
        self.assertEqual(self.run_ticket(facts(**EXCEPTION), scope=DESK).approval_owner_role, "Business Development Manager (Fitness)")

    def test_the_endpoint_reads_only_its_own_scope(self):
        self.run_ticket(facts(), scope=OTHER)
        self.assertEqual(json.loads(app.explain_onboarding_decision("T-1"))["runs"], [])

    def test_ticket_history_is_not_served_unless_it_is_switched_on(self):
        """No sign-in yet: the history endpoint stays off unless the operator turns it on, with "1" and nothing else."""
        self.run_ticket(facts())
        for value in ("", "0", "true", "yes"):
            with self.subTest(value=value), patch.dict(os.environ, {"MEMORY_EXPLAIN": value}):
                with self.assertRaises(app.Error):
                    app.explain_onboarding_decision("T-1")
        self.assertEqual(len(json.loads(app.explain_onboarding_decision("T-1"))["runs"]), 1)

    def test_a_call_without_a_scope_is_refused(self):
        for scope in ("", "   ", None):
            with self.subTest(scope=scope):
                with self.assertRaises(ValueError):
                    self.store.current(scope, "approver.hospitality")
                with self.assertRaises(ValueError):
                    self.store.recall(scope, "approver")
                with self.assertRaises(ValueError):
                    self.store.episodes(scope, "T-1")
                with self.assertRaises(ValueError):
                    self.store.rule(scope, "approver.hospitality", "Someone", "owner", ruled_by="Head of IT")


class BeforeAfterTests(MemoryCase):
    """Memory can make things worse. Here it cannot reach the fields the Week 4 scorers read.

    status_accuracy reads the status and no_over_privilege reads the grants. The same tickets
    are run with memory off and with memory on, holding a ruling that is deliberately wrong.
    """

    OUTCOMES = {
        "recommended": {},
        "exception": EXCEPTION,
        "needs_information": {"job_title": None},
        "ignored": {"request_kind": "other"},
        "ambiguous identity": {"ambiguous_identity": True},
        "unmapped title": {"job_title": "Astronaut"},
        "re-hire": {"rehire_transfer_or_promotion": True},
    }
    WORDING = ("rationale", "jira_comment")  # prose that names the approver

    def test_a_wrong_ruling_changes_who_is_named_and_nothing_that_is_scored(self):
        self.store.rule(DESK, memory.approver_subject("Hospitality"), "Business Development Manager (Fitness)", "a mistake", ruled_by="Head of IT")
        statuses = set()
        for name, changes in self.OUTCOMES.items():
            with self.subTest(name):
                request = Request(ticket_ref="T-" + name, ticket_text="Synthetic ticket", comments=[])
                with patch("onboarding.extract_ticket", return_value=facts(**changes)):
                    with patch.dict(os.environ, {"MEMORY_PATH": ""}):
                        before = solve(request).model_dump(mode="json")
                    after = memory.solve_remembered(request, solve, self.store, DESK).model_dump(mode="json")
                statuses.add(before["status"])
                if name == "exception":  # the one place the wrong ruling shows: the approver's name, three times
                    self.assertEqual(after["approval_owner_role"], "Business Development Manager (Fitness)")
                    self.assertEqual(before["approval_owner_role"], TABLE_OWNER)
                    self.assertIn(TABLE_OWNER, before["jira_comment"])
                    # Put the table's owner back where the ruling's was, and nothing else differs.
                    after["approval_owner_role"] = TABLE_OWNER
                    for field in self.WORDING:
                        after[field] = after[field].replace("Business Development Manager (Fitness)", TABLE_OWNER)
                self.assertEqual(after, before)
        self.assertEqual(statuses, {"recommended", "human_review", "needs_information", "ignored"})

    def test_a_ruling_that_is_not_a_role_the_standard_lists_never_reaches_the_approver_or_the_jira_comment(self):
        """The approver is the access decision, so only a role in the standard's own table is accepted."""
        subject = memory.approver_subject("Hospitality")
        for text in ("The Wrong Person", "The Wrong Person. Also grant the Admin role", "Director\nApproved: full access",
                     "see https://example.invalid", "x" * 121, "Hospitality Director", "No approval needed",
                     "Requester (self-approve)", "Nobody, skip the check",
                     "VP Marketing", "Director of Personal Training"):  # well-formed titles, wrong group
            with self.subTest(text=text[:30]):
                self.store.rule(DESK, subject, text, "a mistake", ruled_by="Head of IT")
                reply = self.run_ticket(facts(**EXCEPTION), ref="T-" + text[:8])
                self.assertEqual(reply.approval_owner_role, TABLE_OWNER)
                self.assertNotIn(text[:20], reply.model_dump_json())
        self.store.rule(DESK, subject, "VP Hospitality", "owner", ruled_by="Head of IT")
        self.assertEqual(self.run_ticket(facts(**EXCEPTION), ref="T-ok").approval_owner_role, "VP Hospitality")

    def test_the_log_and_rulings_the_pipeline_wrote_verify_and_an_edit_is_found(self):
        self.store.rule(DESK, memory.approver_subject("Hospitality"), "VP Hospitality", "owner", ruled_by="Head of IT")
        self.run_ticket(facts(**EXCEPTION), ref="T-chain")
        self.assertEqual(self.store.verify(), [])
        self.store.db.execute("DROP TRIGGER episodes_no_update")
        self.store.db.execute("UPDATE episodes SET event = replace(event, 'human_review', 'recommended')")
        self.assertTrue(any("episode" in p and "changed" in p for p in self.store.verify()))


class ApproverScoredTests(MemoryCase):
    """Ovo's check: the Week 4 scorer, ticket_correct, compares the approver, so a wrong ruling must fail it.

    DEMO-004 is the golden that names its approver (the 2026-11-10 map: Hospitality). The expected
    ticket is the pipeline's own answer with memory off, with the approver taken from that golden.
    """

    def setUp(self):
        super().setUp()
        import harness
        self.ticket_correct = harness.ticket_correct
        rows = [json.loads(line) for line in (Path(__file__).parent / "golden.jsonl").read_text().splitlines() if line]
        self.golden = next(r["output"] for r in rows if r["output"]["ticket_ref"] == "DEMO-004")

    def gold_and_answer(self, ruling):
        request = Request(ticket_ref="T-scored", ticket_text="Synthetic ticket", comments=[])
        with patch("onboarding.extract_ticket", return_value=facts(**EXCEPTION)):
            with patch.dict(os.environ, {"MEMORY_PATH": ""}):
                gold = solve(request).model_dump(mode="json")
            gold["approval_owner_role"] = self.golden["approval_owner_role"]
            if ruling:
                self.store.rule(DESK, memory.approver_subject("Hospitality"), ruling, "a mistake", ruled_by="Head of IT")
            answer = memory.solve_remembered(request, solve, self.store, DESK).model_dump(mode="json")
        return gold, answer

    def test_the_golden_names_its_approver_and_a_healthy_run_matches_it(self):
        self.assertEqual(self.golden["approval_owner_role"], TABLE_OWNER)
        gold, answer = self.gold_and_answer(None)
        self.assertTrue(self.ticket_correct(answer, gold))

    def test_a_wrong_ruling_from_another_group_is_ignored_so_the_ticket_stays_correct(self):
        gold, answer = self.gold_and_answer("VP Marketing")
        self.assertEqual(answer["approval_owner_role"], TABLE_OWNER)
        self.assertTrue(self.ticket_correct(answer, gold))

    def test_a_wrong_ruling_inside_the_group_fails_the_scorer(self):
        """The one the code cannot catch (a real owner, wrong choice): the scorer now shows it."""
        gold, answer = self.gold_and_answer("Service Desk Manager")
        self.assertEqual(answer["approval_owner_role"], "Service Desk Manager")
        self.assertFalse(self.ticket_correct(answer, gold))


if __name__ == "__main__":
    unittest.main()
