# Spec: memory for the onboarding app

A spec in the Session 14 sense: a goal, acceptance criteria a machine can check, and
constraints. It describes [`memory.py`](../../01_Product_Engineering/challenge/memory.py) as built
for TC7. Every criterion names the test that checks it, so the checker is one command:

    uv run --project 01_Product_Engineering/challenge python -m unittest use_case/evals/test_memory.py

A change to the memory that breaks a criterion fails that command. A change to a criterion is a
change to this file first, reviewed like code.

# Goal

The onboarding app remembers owner rulings made since the standard was published, and what it did
on each ticket, so that a changed ruling takes effect without a code change, a repeat trigger on
an unchanged ticket costs no model call, and "why did it do that?" is answered from a record.

# Acceptance criteria

Each line is `criterion` → `test class . test name` in `use_case/evals/test_memory.py`.

**Staleness**
- After a ruling changes, lookup and search return the new value and never the old → `StalenessTests.test_a_changed_ruling_returns_the_new_value_and_never_the_old`
- The database refuses a second live ruling for one subject → `StalenessTests.test_the_database_refuses_a_second_live_entry_for_one_subject`
- The pipeline names the current approver after a change → `StalenessTests.test_the_pipeline_names_the_current_owner_after_a_change`
- A ruling outside its window does not apply → `StalenessTests.test_an_expired_ruling_stops_applying_and_the_standard_answers_again`
- Interim cover does not replace the standing ruling, which answers again when the cover ends → `StalenessTests.test_interim_cover_lies_over_the_standing_ruling_and_ends_with_its_window`
- A replaced interim ruling does not come back → `StalenessTests.test_a_replaced_interim_ruling_does_not_come_back`
- A changed ruling stops an old answer being returned for the same ticket → `StalenessTests.test_a_new_ruling_stops_an_old_answer_being_returned_for_the_same_ticket`

**Cost saving**
- A repeat trigger on an unchanged ticket makes 0 model calls, against 1 for the first → `CostSavingTests.test_a_repeat_trigger_on_an_unchanged_ticket_makes_no_model_call`
- Without memory the repeat costs 1 again → `CostSavingTests.test_without_memory_the_repeat_costs_the_same_again`
- A changed ticket, standard, model or model server is worked again → `CostSavingTests.test_a_changed_ticket_is_worked_again`, `test_a_changed_standard_is_worked_again`, `test_a_changed_model_or_model_server_is_worked_again`
- A failed run is never kept → `CostSavingTests.test_a_failed_run_is_not_kept`
- A database failure never costs the answer → `CostSavingTests.test_a_broken_database_never_costs_the_answer`
- A kept answer older than the retention period is not returned → `CostSavingTests.test_a_kept_answer_older_than_the_retention_is_not_returned`

**Truthfulness**
- The account of a ticket's runs equals the test's own record of what happened → `TruthfulnessTests.test_the_account_matches_what_happened`
- The log records the status returned, not the wording around it → `TruthfulnessTests.test_the_log_records_the_status_returned_not_the_prose_around_it`
- Every false account in the list is caught → `TruthfulnessTests.test_a_plausible_false_account_is_caught`
- The log refuses UPDATE, DELETE and INSERT OR REPLACE → `TruthfulnessTests.test_the_log_cannot_be_edited_or_deleted`

**Leakage**
- Neither of two scopes reads the other's rulings, runs or kept answers → `LeakageTests` (all six tests)
- A call without a scope is refused → `LeakageTests.test_a_call_without_a_scope_is_refused`

**Before and after**
- With a deliberately wrong ruling loaded, every Response field except the approver named on an exception equals the run with memory off → `BeforeAfterTests.test_a_wrong_ruling_changes_who_is_named_and_nothing_that_is_scored`

# Constraints

- Standard library only: `sqlite3`, no vector store, no new dependency.
- Off unless `MEMORY_PATH` is set. With it unset, every endpoint behaves as before TC7.
- The decision path reads a ruling by exact subject. Search results never reach a decision.
- Episodes are written from the Response's typed fields. No model text is stored as a record of what happened.
- Memory may change who is named as approver. It may not change a status or a grant.
- No ticket text is stored. A kept Response sits apart from the log and is dropped after the retention period.
- The database file is company data: never in the repository, never in the image.
- No model calls in the checker.
