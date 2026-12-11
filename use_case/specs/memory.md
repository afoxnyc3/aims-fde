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
- The database refuses a second live standing ruling, and a second live interim ruling, for one subject → `StalenessTests.test_the_database_refuses_a_second_live_entry_for_one_subject`
- The pipeline names the current approver after a change → `StalenessTests.test_the_pipeline_names_the_current_owner_after_a_change`
- A ruling outside its window does not apply → `StalenessTests.test_an_expired_ruling_stops_applying_and_the_standard_answers_again`
- Interim cover does not replace the standing ruling, which answers again when the cover ends → `StalenessTests.test_interim_cover_lies_over_the_standing_ruling_and_ends_with_its_window`
- A replaced interim ruling does not come back → `StalenessTests.test_a_replaced_interim_ruling_does_not_come_back`
- A run reads rulings as of the moment it started, even when the model call crosses the start of a window → `StalenessTests.test_a_run_that_crosses_the_start_of_a_window_uses_one_moment_throughout`
- An answer is not kept when a ruling changes during the run → `StalenessTests.test_an_answer_is_not_kept_when_a_ruling_changes_during_the_run`
- A changed ruling stops an old answer being returned for the same ticket → `StalenessTests.test_a_new_ruling_stops_an_old_answer_being_returned_for_the_same_ticket`

**Cost saving**
- A repeat trigger on an unchanged ticket makes 0 model calls, against 1 for the first → `CostSavingTests.test_a_repeat_trigger_on_an_unchanged_ticket_makes_no_model_call`
- Without memory the repeat costs 1 again → `CostSavingTests.test_without_memory_the_repeat_costs_the_same_again`
- A changed ticket, standard, model or model server is worked again → `CostSavingTests.test_a_changed_ticket_is_worked_again`, `test_a_changed_standard_is_worked_again`, `test_a_changed_model_or_model_server_is_worked_again`
- The recommendation endpoint uses the memory when it is configured → `CostSavingTests.test_the_endpoint_uses_the_memory_when_it_is_configured`
- A standard whose version no longer matches fails safely instead of replaying → `CostSavingTests.test_a_standard_version_that_no_longer_matches_fails_safely_instead_of_replaying`
- An answer made while a ruling could not be read is not kept → `CostSavingTests.test_an_answer_made_while_a_ruling_could_not_be_read_is_not_kept`
- A ticket reference is found again exactly as sent → `CostSavingTests.test_a_reference_with_spaces_is_found_again_as_sent`
- A failed run is never kept → `CostSavingTests.test_a_failed_run_is_not_kept`
- A database failure never costs the answer → `CostSavingTests.test_a_broken_database_never_costs_the_answer`
- A kept answer older than the retention period is not returned, deleted or not → `CostSavingTests.test_a_kept_answer_older_than_the_retention_is_not_returned`, `test_an_expired_answer_is_not_returned_even_when_it_could_not_be_deleted`

**Truthfulness**
- The account of a ticket's runs equals the test's own record of what happened → `TruthfulnessTests.test_the_account_matches_what_happened`
- The log records the status returned, not the wording around it → `TruthfulnessTests.test_the_log_records_the_status_returned_not_the_prose_around_it`
- Every false account in the list is caught → `TruthfulnessTests.test_a_plausible_false_account_is_caught`
- The log refuses UPDATE, DELETE and INSERT OR REPLACE → `TruthfulnessTests.test_the_log_cannot_be_edited_or_deleted`
- A caller cannot grow the log without limit, and a full log does not stop kept answers expiring → `TruthfulnessTests.test_a_caller_cannot_grow_the_log_without_limit`
- Forgetting kept answers leaves the log → `TruthfulnessTests.test_forgetting_kept_answers_leaves_the_log`

**Leakage**
- Neither of two scopes reads the other's rulings → `LeakageTests.test_neither_scope_reads_the_others_ruling`
- A ruling in one scope does not supersede the other's → `LeakageTests.test_a_ruling_in_one_scope_does_not_supersede_the_others`
- Neither scope reads the other's runs or kept answers → `LeakageTests.test_neither_scope_reads_the_others_runs_or_kept_answers`
- The pipeline reads rulings from the scope of the run, not the environment → `LeakageTests.test_the_pipeline_reads_rulings_from_the_scope_of_the_run_not_the_environment`
- The history endpoint reads only its own scope → `LeakageTests.test_the_endpoint_reads_only_its_own_scope`
- Ticket history is not served unless `MEMORY_EXPLAIN=1` → `LeakageTests.test_ticket_history_is_not_served_unless_it_is_switched_on`
- A call without a scope is refused → `LeakageTests.test_a_call_without_a_scope_is_refused`

**Before and after**
- With a deliberately wrong ruling loaded, each Response equals the run with memory off once the approver's name is put back in `approval_owner_role`, the rationale and the Jira comment → `BeforeAfterTests.test_a_wrong_ruling_changes_who_is_named_and_nothing_that_is_scored`
- An approver ruling naming a role outside the group's listed owners is ignored and never reaches the approver or the Jira comment → `BeforeAfterTests.test_a_ruling_that_is_not_a_role_the_standard_lists_never_reaches_the_approver_or_the_jira_comment`

# Constraints

- Standard library only: `sqlite3`, no vector store, no new dependency.
- Off unless `MEMORY_PATH` is set. With it unset, every endpoint behaves as before TC7.
- The decision path reads a ruling by exact subject. Search results never reach a decision.
- Episodes are written from the Response's typed fields. No model text is stored as a record of what happened.
- Memory may change who is named as approver. It may not change a status or a grant.
- No raw ticket text is stored, and none of it in the log. A kept Response holds text taken from the ticket (the new hire's name, the job title, the access asked for); it sits apart from the log and is dropped after the retention period.
- The database file is company data: never in the repository, never in the image.
- No model calls in the checker.
- Rulings and episodes are hash-chained; an edited, deleted or unchained row is reported by `verify()`; a full-file rewrite is caught only against a head kept elsewhere → `ChainTests` (test_memory.py in challenge), `BeforeAfterTests.test_the_log_and_rulings_the_pipeline_wrote_verify_and_an_edit_is_found`
- A wrong approver ruling inside the group fails the Week 4 scorer; one from another group is ignored; DEMO-004 names its approver → `ApproverScoredTests`
- Only a listed ruler (default Head of IT) may rule on an approver; anyone else is refused and nothing is written; the row records who ruled and when → `RulerTests`
