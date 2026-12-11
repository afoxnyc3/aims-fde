"""TC7: how well full-text search finds a ruling as the store grows to 10, 100 and 1,000 entries.

    uv run --project 01_Product_Engineering/challenge python use_case/evals/memory_recall.py

No model calls. The 10 target rulings are modelled on rulings already recorded in
use_case/decisions.md; the other entries and all the questions are invented, from the lists below.
The same 10 target rulings and the same 20 questions are used at every size; only the number of
other rulings around them grows. Two kinds of question per target:
  same words    uses the ruling's own words
  other words   asks for the same thing as a paraphrase (it shares only "the", "for" or "name")
Reported: how often the target is the first result, and how often it is in the first five.
"""

import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "01_Product_Engineering" / "challenge"))

import memory  # noqa: E402

SCOPE = "service-desk"
SIZES = (10, 100, 1000)
RESULTS = HERE / "memory_recall_results.md"

# (subject, ruling text, question in the same words, question in other words)
TARGETS = [
    ("approver.aquatics", "Exceptions for Aquatics roles are approved by the VP of Operations.",
     "who approves exceptions for Aquatics roles", "who signs off extra access for pool staff"),
    ("approver.cafe", "Exceptions for Cafe roles are approved by the Food and Beverage Director.",
     "who approves exceptions for Cafe roles", "who signs off extra access for kitchen staff"),
    ("mailbox.hospitality-lead", "A Hospitality Lead gets a company mailbox.",
     "does a Hospitality Lead get a company mailbox", "is an email account set up for a front desk senior"),
    ("login.housekeeping", "Housekeeping staff get no system login.",
     "do Housekeeping staff get a system login", "can cleaners sign in to the club software"),
    ("level.trainer-missing", "A trainer ticket with no level is sent back to the requester, never defaulted to Level 1.",
     "what happens to a trainer ticket with no level", "which tier does a coach receive when the form leaves it blank"),
    ("promotion.trainer-window", "After a trainer promotion the old level is kept for 30 days, then removed.",
     "how long is the old level kept after a trainer promotion", "when a coach moves up, when does the earlier tier go away"),
    ("rehire.approver", "A re-hire is reviewed by the Service Desk Manager before any access is proposed.",
     "who reviews a re-hire", "who checks a returning employee first"),
    ("surname.missing", "A ticket naming the new hire without a surname is sent back for the full name.",
     "what happens when a ticket has no surname", "the form gives only a first name, what then"),
    ("mirror.requests", "A request to mirror another user's access is an exception; assign the standard tier.",
     "how is a request to mirror another user's access handled", "the manager wants the same permissions as a colleague"),
    ("pool.club-unconfirmed", "A lifeguard at a club without a pool needs the requester to confirm the club.",
     "what about a lifeguard at a club without a pool", "a swim safety hire is listed at a site with no water"),
]

# Filler rulings: plausible neighbours that share words with the targets.
GROUPS = ["Accounting", "Childcare", "Group Fitness", "Maintenance", "Marketing", "Massage", "Member Services",
          "Membership Sales", "Rockwall", "Special Events", "Technology", "Human Resources", "Retail", "Tennis",
          "Golf", "Camps", "Gymnastics", "Skating", "Bowling", "Parking"]
CLUBS = ["Club A", "Club B", "Club C", "Club D", "Club E"]
TOPICS = [
    ("approver", "Exceptions for {group} roles at {club} are approved by the {group} manager."),
    ("mailbox", "A {group} supervisor at {club} gets a company mailbox."),
    ("login", "{group} staff at {club} get a system login."),
    ("level", "A {group} ticket at {club} with no level is sent back to the requester."),
    ("promotion", "After a {group} promotion at {club} the old role is kept for 14 days, then removed."),
    ("rehire", "A {group} re-hire at {club} is reviewed before any access is proposed."),
    ("schedule", "{group} staff at {club} get schedule access from their start date."),
    ("seasonal", "A seasonal {group} hire at {club} gets the standard tier with an end date."),
    ("transfer", "A {group} transfer to {club} keeps the old club for 7 days."),
    ("reports", "{group} leads at {club} can read the daily reports."),
]


def fillers(count: int, seed: int = 7) -> list[tuple[str, str]]:
    made = [(f"{topic}.{group}.{club}".casefold().replace(" ", "-"), text.format(group=group, club=club))
            for topic, text in TOPICS for group in GROUPS for club in CLUBS]
    if not 0 <= count <= len(made):
        raise ValueError(f"{count} filler rulings asked for; {len(made)} can be made")
    random.Random(seed).shuffle(made)
    return made[:count]


def measure(size: int) -> dict:
    store = memory.OnboardingMemory()
    entries = [(subject, text) for subject, text, _, _ in TARGETS] + fillers(size - len(TARGETS))
    random.Random(size).shuffle(entries)
    for subject, text in entries:
        store.rule(SCOPE, subject, text, "synthetic", ruled_by="Head of IT")
    stored = store.db.execute("SELECT count(*) FROM rulings WHERE superseded_at IS NULL").fetchone()[0]
    if stored != size:
        raise ValueError(f"asked for {size} entries, stored {stored}")
    counts = {"same": [0, 0], "other": [0, 0]}
    for subject, _, same, other in TARGETS:
        for kind, question in (("same", same), ("other", other)):
            found = [ruling.subject for ruling in store.recall(SCOPE, question, limit=5)]
            counts[kind][0] += found[:1] == [subject]
            counts[kind][1] += subject in found
    return {"size": size, **counts}


def report(rows: list[dict]) -> str:
    n = len(TARGETS)
    lines = ["# Memory recall as the store grows", "",
             "Written by `memory_recall.py`. No model calls. The targets are modelled on rulings recorded in",
             "`decisions.md`; the other entries and the questions are invented.",
             f"The same {n} target rulings and {2 * n} questions at every size.",
             "\"Other words\" questions share only \"the\", \"for\" and, in one, \"name\" with their target.", "",
             "| Entries | Same words: first | Same words: in first 5 | Other words: first | Other words: in first 5 |",
             "| ---: | ---: | ---: | ---: | ---: |"]
    for row in rows:
        lines.append(f"| {row['size']:,} | {row['same'][0]} of {n} | {row['same'][1]} of {n} "
                     f"| {row['other'][0]} of {n} | {row['other'][1]} of {n} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    text = report([measure(size) for size in SIZES])
    RESULTS.write_text(text)
    print(text)
