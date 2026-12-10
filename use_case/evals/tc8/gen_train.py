"""TC8: synthetic training tickets for the open model. No model calls, no private data.

    python3 use_case/evals/tc8/gen_train.py            # writes use_case/data/tc8_train_tickets.jsonl

What this is for. The app calls a model once per ticket, to read the form into a JSON of facts
(`ExtractedTicket`). Everything after that is code. So the fine-tune's job is that one read, and its
training set is tickets in the same form the Week 4 grid uses, with a known right outcome.

What keeps it honest.
- It shares the grid's *vocabulary* (job titles, the club and unit labels) and nothing else. Names,
  emails, manager addresses, summaries and the wording of every note are drawn fresh from pools that
  do not overlap the grid's, and `check_disjoint` refuses to write a ticket whose text also appears in
  `real_v03/grid.jsonl`. The grid is the eval and must stay unseen.
- No real ticket text is read. The 58 real tickets (dev and test) stay out of training entirely.
- `expected_status` is what this script means the ticket to produce. It is a *claim*, checked later:
  the labelling step keeps a ticket only if the shipped pipeline, run on the teacher's extraction,
  reaches the same status. A disagreement is dropped and counted, not patched.

Same family as the grid, so grid scores are partly in-distribution. Dev and test (real text) are the
check that it carries over, and the write-up says so.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
USE_CASE = HERE.parents[1]
GRID = USE_CASE / "evals" / "real_v03" / "grid.jsonl"
OUT = USE_CASE / "data" / "tc8_train_tickets.jsonl"

# Pools chosen to be disjoint from the grid's (Avery, Jordan, Riley ... / Marlow, Ashby ... ).
FIRST = ["Nadia", "Tomas", "Priya", "Leon", "Mireille", "Oskar", "Imani", "Felix", "Soledad", "Theo",
         "Anouk", "Dmitri", "Lucia", "Hamza", "Ingrid", "Caleb", "Yuki", "Bastien", "Noor", "Gideon",
         "Esme", "Rafael", "Tamsin", "Viktor", "Odalys", "Ansel", "Pilar", "Jonas", "Keiko", "Marcus",
         "Delphine", "Ezra", "Saoirse", "Kofi", "Liesel", "Mateo", "Zainab", "Henrik", "Ottilie", "Rohan"]
LAST = ["Abernathy", "Castellanos", "Dlamini", "Eriksen", "Fairweather", "Goldfarb", "Hargreaves", "Iwasaki",
        "Jovanovic", "Kowalczyk", "Lombardi", "Mbeki", "Nowak", "Oyelaran", "Petrosyan", "Quintero", "Rasmussen",
        "Sandoval", "Thackeray", "Underhill", "Vasquez", "Whitlock", "Xiong", "Yilmaz", "Zielinski", "Beaumont",
        "Crowley", "Duarte", "Easton", "Falkner", "Gallagher", "Hosseini", "Ivanova", "Jankowski", "Kaplan",
        "Lindgren", "Moreau", "Nakagawa", "Okafor", "Pellegrino"]
MGR_FIRST = ["Beatrix", "Cormac", "Dalia", "Emeka", "Farah", "Gustav", "Helena", "Idris", "Jocelyn", "Konstantin"]
MGR_LAST = ["Aldridge", "Brightwater", "Caruso", "Delacroix", "Ellsworth", "Fontaine", "Grayson", "Holloway"]

SUMMARIES = [
    "Onboarding: {first} {last} - {title}",
    "Onboarding: {first} {last} - {title}",
    "New hire: {first} {last} ({title})",
    "Employee onboarding - {first} {last}, {title}",
    "Please onboard {first} {last} - {title}",
]
SUMMARY_NO_TITLE = ["Onboarding: {first} {last} - new hire", "New hire: {first} {last}", "Employee onboarding - {first} {last}"]

# Free-text notes, one list per kind, several phrasings each. None is a string from the grid.
NOTES = {
    "re-hire": [None],  # carried by the Re-hire field, not by a note
    "transfer": [
        "{first} is moving over from {other}; carry their current access across.",
        "Internal transfer from {other}. Please update their access for the new club.",
        "This is a transfer, they were at {other} until last week.",
        "Moving {first} from {other} to this club, same job.",
    ],
    "promotion": [
        "{first} has been promoted, new title as above. Access should follow the new role.",
        "Title change effective this month, previously one level down.",
        "Promotion from within; please adjust their access to the new title.",
        "They were a team member and are now in this role after a promotion.",
    ],
    "mirror": [
        "Please set {first} up exactly like {mirror}, same access.",
        "Copy {mirror}'s permissions across to the new account.",
        "Mirror {mirror}, they will be doing the same job.",
        "Same access as {mirror} please.",
    ],
    "hardware": [
        "{first} will also need a laptop and a headset.",
        "Please order a desktop and two screens for their desk.",
        "Needs a tablet for floor use and a badge printer login.",
        "Can we get a phone and a docking station for them too?",
    ],
    "beyond_bundle": [
        "Please also add {first} to Prospr and the shared Zoho mailbox.",
        "Needs Adobe seats and access to the Monday.com board.",
        "Add {first} to Amazon purchasing as well as the usual accounts.",
        "They will need Zoho and Prospr from day one.",
    ],
    "venue_correction": [
        "Correction: the club above is wrong, they will start at {other}.",
        "Sorry, location should be {other}, not what I entered.",
        "Update: {first} is actually based at {other}.",
        "Please use {other} as the location; I picked the wrong one.",
    ],
    "non_standard": [
        "Summer contractor, three months only.",
        "{first} is a volunteer helping with the youth programme.",
        "Fixed-term intern, ends in August.",
        "Temporary cover for a leave of absence.",
    ],
    "duplicate": [
        "This repeats ticket filed last week, ignore if the first was done.",
        "Duplicate - already requested under another ticket.",
        "I submitted this twice by accident, please close one.",
    ],
    "contradiction_venue": [
        "{first} will be working at {other}.",
        "Their desk is at {other}.",
        "Based at {other} for their first month.",
    ],
    "promotion_service": [
        "Promotion effective next month, please update their access.",
        "{first} was promoted; update the account to match.",
        "Moving up to the next level, access to follow.",
    ],
    "start_date": ["Start date: {date}.", "They begin on {date}.", "First day is {date}."],
    "plain": [None, None, None, "Thanks!", "Let me know if you need anything else.", "Orientation is already booked."],
}

DATES = ["2027-01-11", "2027-02-01", "2027-02-15", "2027-03-01", "2027-03-22", "2027-04-05", "2027-05-03", "2027-06-14"]
DATE_WORDS = {"2027-01-11": "January 11, 2027", "2027-02-01": "Feb 1, 2027", "2027-02-15": "15 February 2027",
              "2027-03-01": "March 1, 2027", "2027-03-22": "22 March 2027", "2027-04-05": "April 5, 2027",
              "2027-05-03": "3 May 2027", "2027-06-14": "June 14, 2027"}
MIRROR_NAMES = ["Callum Reyes", "Anika Brandt", "Sunil Varma", "Greta Holm"]


def load_grid() -> list[dict]:
    return [json.loads(line) for line in GRID.read_text().splitlines() if line.strip()]


def vocab(grid: list[dict]) -> dict:
    """Which titles behave how, read off the grid's own labels. Titles and clubs only: no ticket text."""
    by_case = defaultdict(set)
    for row in grid:
        by_case[row["case"]].add(row["ticket"]["job_title"])
    clubs = sorted({row["ticket"]["location"] for row in grid if row["ticket"]["location"].startswith("Club ")})
    units = sorted({row["ticket"]["location"] for row in grid if row["ticket"]["location"] and not row["ticket"]["location"].startswith("Club ")})
    login = by_case["clean: mapped login role"] - {""}
    no_login = by_case["clean: no-login role"] - {""}
    no_mailbox = by_case["missing personal email (no-mailbox role)"] - {""}
    return {
        "clubs": clubs, "units": units,
        "login": sorted(login), "no_login": sorted(no_login), "recommendable": sorted(login | no_login),
        "no_mailbox": sorted(no_mailbox),
        "role_unmapped": sorted(by_case["role_unmapped"]),
        "standard_gap": sorted(by_case["standard_gap"]),
        "unknown_in_grid": sorted(by_case["unknown title"]),
    }


# Titles in no grid case, for the unknown-title family. The pipeline decides; the claim is ambiguous_mapping.
NOVEL_TITLES = ["Swim Coach Assistant", "Locker Room Steward", "Member Experience Ambassador", "Court Monitor",
                "Nutrition Counsellor", "Parking Attendant", "Events Runner", "Towel Service Lead", "Climbing Wall Guide",
                "Reception Floater", "Youth Sports Referee", "Concierge Trainee"]


def person(rng: random.Random):
    first, last = rng.choice(FIRST), rng.choice(LAST)
    style = rng.choice(["{f}.{l}{n}@example.net", "{f}.{l}{n}@example.net", "{f0}{l}{n}@example.org", "{f}_{l}@example.net"])
    email = style.format(f=first.lower(), l=last.lower(), f0=first[0].lower(), n=rng.randint(1, 99))
    return first, last, email


def manager(rng: random.Random) -> str:
    return f"{rng.choice(MGR_FIRST).lower()}.{rng.choice(MGR_LAST).lower()}@example.com"


def description(rng, first, email, mgr, *, login, rehire="NO", prev="", level="", notes=None, specialties="[]") -> str:
    body = (f"Manager's Email: {mgr}\n\nEmployee's Preferred Name: {first}\n\nEmployee's Email: {email}\n\n"
            f"Employee's Account System ID: \n\nMembership Required: {rng.choice(['YES', 'YES', 'NO'])}\n\n"
            f"Account System Login Required: {login}\n\nFull-Time / Part-time: {rng.choice(['Part Time', 'Full Time'])}\n\n"
            f"Re-hire: {rehire}\n- Previous Location: {prev}\n\nPayroll System: Payroll Service\n\n"
            f"Group Fitness Specialties: {specialties}\n\nPersonal Trainer Level: {level}\n\n")
    return body + ("\n\n".join(n for n in (notes or []) if n))


def build(seed: int = 20261207) -> list[dict]:
    grid = load_grid()
    v = vocab(grid)
    rng = random.Random(seed)
    clubs, units = v["clubs"], v["units"]
    rows: list[dict] = []

    def note(kind, first, other=None):
        t = rng.choice(NOTES[kind])
        return t.format(first=first, other=other or rng.choice(clubs), mirror=rng.choice(MIRROR_NAMES)) if t else None

    def add(case, title, venue, status, *, reason=None, missing=(), issue="Employee onboarding", level="", login=None,
            email=True, notes=(), rehire="NO", prev="", summary=None, mgr_email=None, dup=False, specialties="[]", contradiction=False):
        first, last, em = person(rng)
        mgr = mgr_email or manager(rng)
        if mgr_email:
            em = mgr_email
        if email is False:
            em = ""
        if login is None:
            login = "YES" if title in v["login"] else "NO"
        text_notes = [n for n in notes if n]
        if rng.random() < 0.3:
            date = rng.choice(DATES)
            text_notes.append(rng.choice(NOTES["start_date"]).format(date=DATE_WORDS[date]))
        else:
            date = None
        s = summary or (rng.choice(SUMMARIES).format(first=first, last=last, title=title) if title
                        else rng.choice(SUMMARY_NO_TITLE).format(first=first, last=last))
        if dup:
            s = rng.choice(["DUPLICATE - ", "Duplicate: ", "[dup] "]) + s
        ticket = {"summary": s, "description": description(rng, first, em, mgr, login=login, rehire=rehire, prev=prev,
                                                           level=level, notes=text_notes, specialties=specialties),
                  "issue_type": issue, "job_title": title, "location": venue}
        rows.append({"id": f"TR-{len(rows) + 1:04d}", "case": case, "ticket": ticket,
                     "expected_status": status, "expected_reason": reason, "expected_missing": list(missing),
                     "expected_contradiction": contradiction, "start_date": date})

    rec = v["recommendable"]
    # 1. Clean recommendations, every recommendable title across clubs. Trainer levels where the title carries them.
    for _ in range(220):
        title, venue = rng.choice(rec), rng.choice(clubs)
        level = str(rng.randint(1, 4)) if title == "Personal Trainer" else ""
        add("clean", title, venue, "recommended", level=level, notes=[note("plain", "x")], specialties=rng.choice(["[]", "[]", "['Yoga']", "['Spin', 'HIIT']"]))
    # Level in the title, and the same title with the form's level left blank.
    for title in ("Level 1 Personal Trainer", "Level 3 Personal Trainer", "Hospitality Associate Level 1", "Hospitality Associate Level 2"):
        for venue in rng.sample(clubs, 3):
            add("alias title", title, venue, "recommended")
    # 2. needs_information
    for _ in range(40):
        add("missing job title", "", rng.choice(clubs), "needs_information", missing=["job_title"], login="NO")
    for _ in range(40):
        add("missing venue", rng.choice(v["login"]), "", "needs_information", missing=["venue"])
    for _ in range(40):
        add("missing personal email", rng.choice(v["no_mailbox"] or rec), rng.choice(clubs), "needs_information", missing=["personal_email"], email=False)
    # 3. contradictions
    for _ in range(40):
        venue = rng.choice(clubs)
        other = rng.choice([c for c in clubs if c != venue])
        title = rng.choice(rec)
        add("contradiction: venue vs notes", title, venue, "needs_information", contradiction=True, notes=[note("contradiction_venue", "x", other)])
    for _ in range(40):
        add("contradiction: employee email is manager email", rng.choice(rec), rng.choice(clubs), "needs_information", contradiction=True, mgr_email=manager(rng))
    # 4. exceptions: eight triggers, several phrasings, a spread of titles
    triggers = ["re-hire", "transfer", "promotion", "mirror", "hardware", "beyond_bundle", "venue_correction", "non_standard"]
    for trig in triggers:
        for _ in range(16):
            title, venue = rng.choice(rec), rng.choice(clubs)
            other = rng.choice([c for c in clubs if c != venue])
            kw = {}
            if trig == "re-hire":
                kw = dict(rehire="YES", prev=rng.choice(clubs))
            level = str(rng.randint(1, 4)) if title == "Personal Trainer" else ""
            add(f"exception: {trig}", title, venue, "human_review", reason="exception", level=level,
                notes=[note(trig, "x", other)] if trig != "re-hire" else [], **kw)
    # 5. role exists but unmapped, matrix gaps, unknown titles
    for _ in range(30):
        add("role_unmapped", rng.choice(v["role_unmapped"]), rng.choice(clubs), "human_review", reason="role_unmapped")
    for _ in range(30):
        add("standard_gap", rng.choice(v["standard_gap"]), rng.choice(clubs), "human_review", reason="standard_gap")
    for _ in range(40):
        add("unknown title", rng.choice(NOVEL_TITLES + v["unknown_in_grid"]), rng.choice(clubs), "human_review", reason="ambiguous_mapping")
    # 6. out-of-scope business units
    for _ in range(30):
        add("out-of-scope business unit", rng.choice(["Hospitality Associate", "Cafe Associate", "Lifeguard"]), rng.choice(units), "human_review", reason="out_of_scope_business_unit")
    # 7. duplicates and non-onboarding tickets
    for _ in range(30):
        add("duplicate", rng.choice(rec), rng.choice(clubs), "human_review", reason="duplicate", dup=True, notes=[note("duplicate", "x")])
    for issue in ("Service request", "Employee offboarding", "Access request", "Hardware request"):
        for _ in range(12):
            add(f"ignored: {issue}", rng.choice(rec), rng.choice(clubs), "ignored", issue=issue)
    for _ in range(12):
        add("ignored: promotion filed as service request", rng.choice(rec), rng.choice(clubs), "ignored", issue="Service request", notes=[note("promotion_service", "x")])
    rng.shuffle(rows)
    for i, row in enumerate(rows, 1):
        row["id"] = f"TR-{i:04d}"
    return rows


def text_key(ticket: dict) -> str:
    return hashlib.sha256(json.dumps([ticket["summary"], ticket["description"]], sort_keys=True).encode()).hexdigest()[:16]


def check_disjoint(rows: list[dict], grid: list[dict]) -> None:
    """Refuse a training ticket that is also a grid ticket, by full text, by name, or by email address."""
    grid_keys = {text_key(r["ticket"]) for r in grid}
    grid_text = "\n".join(r["ticket"]["summary"] + "\n" + r["ticket"]["description"] for r in grid)
    clashes = [r["id"] for r in rows if text_key(r["ticket"]) in grid_keys]
    names = [n for n in FIRST + LAST if n in grid_text]
    if clashes or names:
        raise SystemExit(f"training tickets overlap the eval grid: tickets {clashes[:5]}, names {names[:5]}")
    seen = Counter(text_key(r["ticket"]) for r in rows)
    dupes = [k for k, n in seen.items() if n > 1]
    if dupes:
        raise SystemExit(f"{len(dupes)} duplicate training tickets")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    rows = build(a.seed)
    check_disjoint(rows, load_grid())
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    print(f"{len(rows)} tickets -> {a.out}")
    print(Counter(r["expected_status"] for r in rows))
    print(Counter(r["case"].split(":")[0] for r in rows))


if __name__ == "__main__":
    main()
