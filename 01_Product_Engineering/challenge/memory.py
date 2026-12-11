"""Memory for the onboarding app (TC7). SQLite, standard library only. Off unless MEMORY_PATH is set.

Two kinds, chosen in use_case/decisions.md (Week 7):

  rulings   semantic memory. A fact an owner ruled on after the standard was published, such as
            who approves exceptions for a business unit. One live entry per (scope, subject):
            a new ruling replaces the old one in the same transaction (supersede-on-write), and
            the old row is kept, marked, so "what did we believe in October" still has an answer.
            A ruling with a validity window is an interim one: it lies over the standing ruling
            while its window is open and does not replace it, so the standing ruling answers
            again when the window closes.

  episodes  episodic memory. One row per thing the app did on a ticket, written from the
            Response object the pipeline returned, never from text a model wrote about it.
            Append-only: the table refuses UPDATE, DELETE and INSERT OR REPLACE.

The decision path reads rulings by exact subject (current), never by search. Full-text search
(recall) is for a person looking something up: it can return the wrong entry, and a wrong entry
must not be able to change who approves access.

Every read and write takes a scope and nothing crosses it. The app has no signed-in users yet
(Week 9), so the scope comes from MEMORY_SCOPE; the boundary is here so identity has somewhere
to land.

Privacy: episodes hold statuses, role titles and hashes. The Response kept for a repeat trigger
holds text taken from the ticket (the new hire's name, the job title, the access asked for), so
it lives in its own table (replays), is dropped after
MEMORY_REPLAY_DAYS (30 unless set), and can be emptied without touching the audit trail. The database file is company data: keep it on the private
volume, never in the repository or the image.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS rulings (
    id            INTEGER PRIMARY KEY,
    scope         TEXT NOT NULL,
    subject       TEXT NOT NULL,
    content       TEXT NOT NULL,
    source        TEXT NOT NULL,      -- who ruled, and when: a ruling with no owner is a rumour
    created       REAL NOT NULL,
    valid_from    REAL,               -- NULL = no lower bound
    valid_to      REAL,               -- NULL = no upper bound; the fact applies while from <= now < to
    superseded_at REAL                -- NULL = live
);
-- The database, not the calling code, guarantees one live standing ruling and one live interim
-- ruling (one with a window) per subject.
CREATE UNIQUE INDEX IF NOT EXISTS rulings_one_live
    ON rulings(scope, subject, (valid_from IS NOT NULL OR valid_to IS NOT NULL)) WHERE superseded_at IS NULL;

CREATE VIRTUAL TABLE IF NOT EXISTS rulings_fts
    USING fts5(content, subject, content='rulings', content_rowid='id');
-- An external-content index does not watch its table. All three triggers, or search finds text
-- that is no longer there (helpers/memory.py tells the story).
CREATE TRIGGER IF NOT EXISTS rulings_ai AFTER INSERT ON rulings BEGIN
    INSERT INTO rulings_fts(rowid, content, subject) VALUES (new.id, new.content, new.subject);
END;
CREATE TRIGGER IF NOT EXISTS rulings_ad AFTER DELETE ON rulings BEGIN
    INSERT INTO rulings_fts(rulings_fts, rowid, content, subject) VALUES ('delete', old.id, old.content, old.subject);
END;
CREATE TRIGGER IF NOT EXISTS rulings_au AFTER UPDATE ON rulings BEGIN
    INSERT INTO rulings_fts(rulings_fts, rowid, content, subject) VALUES ('delete', old.id, old.content, old.subject);
    INSERT INTO rulings_fts(rowid, content, subject) VALUES (new.id, new.content, new.subject);
END;

CREATE TABLE IF NOT EXISTS episodes (
    id         INTEGER PRIMARY KEY,
    scope      TEXT NOT NULL,
    ticket_ref TEXT NOT NULL,
    event      TEXT NOT NULL,         -- JSON of observed fields
    created    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS episodes_ticket ON episodes(scope, ticket_ref);
CREATE TRIGGER IF NOT EXISTS episodes_no_update BEFORE UPDATE ON episodes BEGIN
    SELECT RAISE(ABORT, 'episodes are append-only');
END;
CREATE TRIGGER IF NOT EXISTS episodes_no_delete BEFORE DELETE ON episodes BEGIN
    SELECT RAISE(ABORT, 'episodes are append-only');
END;

-- Tamper evidence. Each rulings and episodes row gets a link: sha256(previous link + the row's fixed
-- fields). Editing, deleting or inserting a row anywhere breaks every link after it. The chain is
-- append-only like the log. It does not stop someone who can rewrite the whole file from rebuilding
-- every link: that needs the head (OnboardingMemory.head()) kept somewhere the writer cannot reach.
CREATE TABLE IF NOT EXISTS chain (
    seq       INTEGER PRIMARY KEY,
    kind      TEXT NOT NULL,          -- 'ruling' or 'episode'
    row_id    INTEGER NOT NULL,
    link      TEXT NOT NULL,
    UNIQUE (kind, row_id)
);
CREATE TRIGGER IF NOT EXISTS chain_no_update BEFORE UPDATE ON chain BEGIN
    SELECT RAISE(ABORT, 'the chain is append-only');
END;
CREATE TRIGGER IF NOT EXISTS chain_no_delete BEFORE DELETE ON chain BEGIN
    SELECT RAISE(ABORT, 'the chain is append-only');
END;

CREATE TABLE IF NOT EXISTS replays (
    episode_id INTEGER PRIMARY KEY REFERENCES episodes(id),
    response   TEXT NOT NULL          -- Response JSON; names the new hire, so it can be forgotten
);
"""


@dataclass(frozen=True)
class Ruling:
    id: int
    scope: str
    subject: str
    content: str
    source: str
    created: float
    valid_from: float | None
    valid_to: float | None
    superseded_at: float | None


@dataclass(frozen=True)
class Episode:
    id: int
    scope: str
    ticket_ref: str
    event: dict
    created: float


_RULING_COLUMNS = "id, scope, subject, content, source, created, valid_from, valid_to, superseded_at"
# Live and inside its window at time ?. Used by every read that feeds a decision or a search.
_APPLIES = ("superseded_at IS NULL AND (valid_from IS NULL OR valid_from <= :at) "
            "AND (valid_to IS NULL OR :at < valid_to)")
# The one ruling per subject that answers at time :at: the newest that applies. An interim ruling is
# always newer than the standing one under it, because a new standing ruling supersedes both.
_ANSWERS = (f"r.id = (SELECT max(x.id) FROM rulings x WHERE x.scope = r.scope AND x.subject = r.subject "
            f"AND {_APPLIES})")

LOG = logging.getLogger("memory")

RULERS_ENV = "MEMORY_RULERS"
DEFAULT_RULERS = "Head of IT"


class NotAuthorised(ValueError):
    """An approver ruling from someone who may not rule. Nothing is written."""


def rulers() -> frozenset[str]:
    """Who may rule on who approves. One role today: the Head of IT rules; anyone else may be consulted, at the ruler's discretion."""
    return frozenset(r.strip() for r in (os.getenv(RULERS_ENV) or DEFAULT_RULERS).split(",") if r.strip())

GENESIS = "0" * 64
# Only fields that never change are hashed: superseded_at is set later by design, so it is not.
_RULING_FIXED = "id, scope, subject, content, source, created, valid_from, valid_to"
_EPISODE_FIXED = "id, scope, ticket_ref, event, created"


def _link(previous: str, kind: str, fields: tuple) -> str:
    return hashlib.sha256(json.dumps([previous, kind, list(fields)]).encode()).hexdigest()


def _required(name: str, value: str, strip: bool = True) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return value.strip() if strip else value


class OnboardingMemory:
    def __init__(self, path: str = ":memory:"):
        # Gradio runs endpoints on worker threads; one connection, one lock.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            # Without this, INSERT OR REPLACE removes a row without firing its DELETE trigger.
            self.db.execute("PRAGMA recursive_triggers = ON")
            self.db.executescript(SCHEMA)

    def close(self) -> None:
        with self.lock:
            self.db.close()

    # -- tamper evidence ------------------------------------------------------

    def _append_link(self, kind: str, row_id: int) -> None:
        """Chain the row just written. Call inside the transaction that wrote it."""
        columns = _RULING_FIXED if kind == "ruling" else _EPISODE_FIXED
        table = "rulings" if kind == "ruling" else "episodes"
        fields = self.db.execute(f"SELECT {columns} FROM {table} WHERE id = ?", (row_id,)).fetchone()
        last = self.db.execute("SELECT link FROM chain ORDER BY seq DESC LIMIT 1").fetchone()
        self.db.execute("INSERT INTO chain (kind, row_id, link) VALUES (?,?,?)",
                        (kind, row_id, _link(last[0] if last else GENESIS, kind, fields)))

    def head(self) -> str:
        """The newest link. Keep a copy outside this file (a ticket comment, a log line) to anchor the chain."""
        with self.lock:
            row = self.db.execute("SELECT link FROM chain ORDER BY seq DESC LIMIT 1").fetchone()
        return row[0] if row else GENESIS

    def verify(self, anchor: str | None = None) -> list[str]:
        """Recompute the chain from the rows. An empty list means every row is as it was written.

        Reports an edited row, a deleted row, a row that was never chained, and (when `anchor` is a
        head recorded earlier) a chain that no longer contains it.
        """
        problems: list[str] = []
        with self.lock:
            links = self.db.execute("SELECT seq, kind, row_id, link FROM chain ORDER BY seq").fetchall()
            chained = {(kind, row_id) for _, kind, row_id, _ in links}
            previous, seen = GENESIS, set()
            for seq, kind, row_id, link in links:
                columns, table = (_RULING_FIXED, "rulings") if kind == "ruling" else (_EPISODE_FIXED, "episodes")
                fields = self.db.execute(f"SELECT {columns} FROM {table} WHERE id = ?", (row_id,)).fetchone()
                if fields is None:
                    problems.append(f"{kind} {row_id} was deleted")
                elif _link(previous, kind, fields) != link:
                    problems.append(f"{kind} {row_id} was changed")
                previous = link
                seen.add(link)
            for kind, table in (("ruling", "rulings"), ("episode", "episodes")):
                for (row_id,) in self.db.execute(f"SELECT id FROM {table} ORDER BY id"):
                    if (kind, row_id) not in chained:
                        problems.append(f"{kind} {row_id} is not in the chain")
        if anchor is not None and anchor != GENESIS and anchor not in seen:
            problems.append("the recorded head is not in the chain")
        return problems

    # -- rulings (semantic) ---------------------------------------------------

    def rule(self, scope: str, subject: str, content: str, source: str, *, ruled_by: str | None = None,
             valid_from: float | None = None, valid_to: float | None = None, at: float | None = None) -> int:
        """Record a ruling, superseding in the same transaction what it replaces.

        A standing ruling (no window) replaces every live ruling on the subject. An interim ruling
        (with a window) replaces only an earlier interim one; the standing ruling stays underneath.
        """
        scope, subject = _required("scope", scope), _required("subject", subject)
        content, source = _required("content", content), _required("source", source)
        if valid_from is not None and valid_to is not None and valid_to <= valid_from:
            raise ValueError("valid_to must be after valid_from")
        now = time.time() if at is None else at
        if subject.startswith("approver."):
            # Who approves an exception is the access decision: only a listed ruler may change it, and the
            # row says who ruled and when. The ruler is stated by the caller; it is recorded, not proven,
            # until sign-in exists (Week 9).
            if ruled_by not in rulers():
                raise NotAuthorised(f"{ruled_by!r} may not rule on {subject}")
            source = f"ruled by {ruled_by}, {time.strftime('%Y-%m-%d', time.gmtime(now))}; {source}"
        with self.lock, self.db:  # one transaction: there is never a moment with two live entries, or none
            interim = valid_from is not None or valid_to is not None
            self.db.execute("UPDATE rulings SET superseded_at = ? WHERE scope = ? AND subject = ? "
                            "AND superseded_at IS NULL"
                            + (" AND (valid_from IS NOT NULL OR valid_to IS NOT NULL)" if interim else ""),
                            (now, scope, subject))
            cursor = self.db.execute(
                "INSERT INTO rulings (scope, subject, content, source, created, valid_from, valid_to) "
                "VALUES (?,?,?,?,?,?,?)", (scope, subject, content, source, now, valid_from, valid_to))
            self._append_link("ruling", cursor.lastrowid)
            return cursor.lastrowid

    def current(self, scope: str, subject: str, at: float | None = None) -> Ruling | None:
        """The ruling that applies now, by exact subject. None means: no ruling, use the standard."""
        params = {"scope": _required("scope", scope), "subject": subject, "at": time.time() if at is None else at}
        with self.lock:
            row = self.db.execute(f"SELECT {_RULING_COLUMNS} FROM rulings WHERE scope = :scope "
                                  f"AND subject = :subject AND {_APPLIES} ORDER BY id DESC LIMIT 1",
                                  params).fetchone()
        return Ruling(*row) if row else None

    def history(self, scope: str, subject: str) -> list[Ruling]:
        """Every ruling on a subject, oldest first, superseded ones included."""
        with self.lock:
            rows = self.db.execute(f"SELECT {_RULING_COLUMNS} FROM rulings WHERE scope = ? AND subject = ? "
                                   "ORDER BY id", (_required("scope", scope), subject)).fetchall()
        return [Ruling(*row) for row in rows]

    def recall(self, scope: str, query: str, *, at: float | None = None, limit: int = 5,
               budget_chars: int | None = None) -> list[Ruling]:
        """Full-text search over the rulings that apply now, in one scope. For people, not for decisions."""
        # FTS5 reads punctuation as query syntax, so only word characters reach it, each term quoted.
        terms = " OR ".join(f'"{word}"' for word in re.findall(r"\w+", query) if len(word) > 2)
        if not terms:
            return []
        columns = ", ".join("r." + name for name in _RULING_COLUMNS.split(", "))
        params = {"terms": terms, "scope": _required("scope", scope), "at": time.time() if at is None else at,
                  "limit": limit}
        with self.lock:
            rows = self.db.execute(
                f"SELECT {columns} FROM rulings_fts f JOIN rulings r ON r.id = f.rowid "
                f"WHERE rulings_fts MATCH :terms AND r.scope = :scope AND {_ANSWERS} "
                "ORDER BY rank LIMIT :limit", params).fetchall()
        found, used = [], 0
        for row in rows:
            ruling = Ruling(*row)
            if budget_chars is not None:
                if used + len(ruling.content) > budget_chars:
                    break  # ranked order, so the least relevant is dropped
                used += len(ruling.content)
            found.append(ruling)
        return found

    def rulings_digest(self, scope: str, at: float | None = None) -> str:
        """A hash of every ruling that applies now. It changes when any ruling changes or expires."""
        params = {"scope": _required("scope", scope), "at": time.time() if at is None else at}
        with self.lock:
            rows = self.db.execute(f"SELECT r.subject, r.content FROM rulings r WHERE r.scope = :scope "
                                   f"AND {_ANSWERS} ORDER BY r.subject", params).fetchall()
        return hashlib.sha256(json.dumps(rows).encode()).hexdigest()

    # -- episodes (episodic) ---------------------------------------------------

    def log(self, scope: str, ticket_ref: str, event: dict, *, response: str | None = None,
            at: float | None = None) -> int:
        """Append one observed event. `response` is kept apart, for a repeat trigger to return."""
        # The reference is stored as sent, so the same value finds it again in episodes() and replay().
        scope, ticket_ref = _required("scope", scope), _required("ticket_ref", ticket_ref, strip=False)
        with self.lock, self.db:
            cursor = self.db.execute("INSERT INTO episodes (scope, ticket_ref, event, created) VALUES (?,?,?,?)",
                                     (scope, ticket_ref, json.dumps(event, sort_keys=True),
                                      time.time() if at is None else at))
            self._append_link("episode", cursor.lastrowid)
            if response is not None:
                self.db.execute("INSERT INTO replays (episode_id, response) VALUES (?,?)",
                                (cursor.lastrowid, response))
            return cursor.lastrowid

    def episode_count(self) -> int:
        """Rows ever written, all scopes. Ids only grow, so this is one index read."""
        with self.lock:
            return self.db.execute("SELECT coalesce(max(id), 0) FROM episodes").fetchone()[0]

    def episodes(self, scope: str, ticket_ref: str) -> list[Episode]:
        """Everything the app did on one ticket in one scope, oldest first."""
        with self.lock:
            rows = self.db.execute("SELECT id, scope, ticket_ref, event, created FROM episodes "
                                   "WHERE scope = ? AND ticket_ref = ? ORDER BY id",
                                   (_required("scope", scope), ticket_ref)).fetchall()
        return [Episode(row[0], row[1], row[2], json.loads(row[3]), row[4]) for row in rows]

    def replay(self, scope: str, ticket_ref: str, fingerprint: str,
               not_before: float | None = None) -> tuple[int, str] | None:
        """The newest kept Response for this ticket made from exactly these inputs, with its episode id.

        `not_before` is the retention cut-off: an older answer is never returned, whether or not
        forget_replays() has managed to delete it yet.
        """
        with self.lock:
            rows = self.db.execute(
                "SELECT e.id, e.event, r.response FROM episodes e JOIN replays r ON r.episode_id = e.id "
                "WHERE e.scope = ? AND e.ticket_ref = ? AND e.created >= ? ORDER BY e.id DESC",
                (_required("scope", scope), ticket_ref, float("-inf") if not_before is None else not_before)).fetchall()
        for episode_id, event, response in rows:
            if json.loads(event).get("fingerprint") == fingerprint:
                return episode_id, response
        return None

    def forget_replays(self, scope: str, older_than_days: float, at: float | None = None) -> int:
        """Drop kept Responses older than the cut-off. The episodes stay: the audit trail is not personal data."""
        cutoff = (time.time() if at is None else at) - older_than_days * 86400
        with self.lock, self.db:
            return self.db.execute(
                "DELETE FROM replays WHERE episode_id IN (SELECT id FROM episodes WHERE scope = ? AND created < ?)",
                (_required("scope", scope), cutoff)).rowcount


# --- The app's use of it ------------------------------------------------------------------------

PATH_ENV = "MEMORY_PATH"
SCOPE_ENV = "MEMORY_SCOPE"
DEFAULT_SCOPE = "service-desk"
REPLAY_DAYS_ENV = "MEMORY_REPLAY_DAYS"
# Nothing here asks who is calling, and the log cannot be deleted from, so what a caller can make it
# hold is bounded: a reference longer than a ticket key is not logged, and past the row limit the
# app stops writing and says so, instead of filling the volume. Rate limits belong in front of the app.
MAX_TICKET_REF_CHARS = 200
MAX_EPISODES_ENV = "MEMORY_MAX_EPISODES"
DEFAULT_MAX_EPISODES = 500_000
DEFAULT_REPLAY_DAYS = 30.0  # a working default, not a retention policy: that decision is open in decisions.md
_default: tuple[str, OnboardingMemory] | None = None
_default_lock = threading.Lock()
# The store and scope of the run in progress, so the pipeline reads rulings from the same place
# solve_remembered() was given, not from the environment.
# `read_failed` is set when a ruling lookup fails during the run: that answer came from the
# standard's table, not from the rulings its fingerprint names, so it must not be kept.
_active: contextvars.ContextVar[dict | None] = contextvars.ContextVar("memory", default=None)


def default() -> OnboardingMemory | None:
    """The app's memory, or None when MEMORY_PATH is not set: without it the app behaves as before TC7."""
    global _default
    path = os.getenv(PATH_ENV)
    if not path:
        return None
    with _default_lock:
        if _default is None or _default[0] != path:
            if _default is not None:
                _default[1].close()
            _default = (path, OnboardingMemory(path))
        return _default[1]


def reset_default() -> None:
    """Close the app's store. The next default() opens it again."""
    global _default
    with _default_lock:
        if _default is not None:
            _default[1].close()
        _default = None


def max_episodes() -> int:
    try:
        return max(0, int(os.getenv(MAX_EPISODES_ENV) or DEFAULT_MAX_EPISODES))
    except ValueError:
        return DEFAULT_MAX_EPISODES


class MemoryRefused(Exception):
    """This run is worked without memory, for a reason that is logged."""


def replay_days() -> float:
    try:
        return max(0.0, float(os.getenv(REPLAY_DAYS_ENV) or DEFAULT_REPLAY_DAYS))
    except ValueError:
        return DEFAULT_REPLAY_DAYS


def default_scope() -> str:
    return os.getenv(SCOPE_ENV) or DEFAULT_SCOPE


def approver_subject(group: str) -> str:
    return "approver." + re.sub(r"[^a-z0-9]+", "-", group.casefold()).strip("-")


# The approver is the access decision, so a ruling may only name a role the standard already knows.
# The caller passes that set (standard_v02 builds it from its own owner table); a ruling outside it,
# however it is worded, is ignored and the table answers. Without a set nothing is accepted.
def remembered_approver(group: str | None, known_roles: frozenset[str] | set[str] = frozenset()) -> str | None:
    """The owner ruled to approve exceptions for a role group, if memory holds a ruling that applies now.

    `known_roles` is the closed list of titles a ruling may name. Matching is exact, case included.
    """
    if not group:
        return None
    run = _active.get()
    try:
        store, scope = (run["store"], run["scope"]) if run else (default(), default_scope())
        if store is None:
            return None
        # Inside a run, rulings are read as of the moment the run started: the same moment its
        # fingerprint was taken, however long the model call takes.
        ruling = store.current(scope, approver_subject(group), at=run["at"] if run else None)
    except sqlite3.Error as exc:
        # The standard's own table still names an approver, so the ticket is not held up.
        LOG.warning("memory unavailable for the approver lookup (%s); using the standard's table", type(exc).__name__)
        if run:
            run["read_failed"] = True
        return None
    if ruling is None:
        return None
    if ruling.content not in known_roles:
        LOG.error("the approver ruling for %s names a role the standard does not know; using the standard's table",
                  approver_subject(group))
        return None
    return ruling.content


# A repeat trigger may be answered from memory only if nothing that shaped the first answer has
# changed. These files are the pipeline; a change to any of them is a different pipeline.
_PIPELINE_FILES = ("onboarding.py", "standard_v02.py", "models.py", "schema.py", "llm.py", "memory.py")


def _file_hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "unreadable"


def pipeline_identity() -> str:
    """The standard in force, the code and the model, as one hash."""
    import llm
    import onboarding
    import standard_v02

    here = Path(__file__).parent
    try:
        standard = Path(standard_v02.standard_path()) if standard_v02.configured() else onboarding.STANDARD_PATH
    except (OSError, ValueError):
        standard = None
    # The model and server llm.py will actually call, read where it reads them.
    parts = [_file_hash(standard) if standard else "unresolved", str(llm.MODEL), str(llm.API_BASE)]
    # How the standard is chosen and which version is demanded of it: load_standard() fails safely
    # when the file's version is not the one asked for, and a kept answer must not get round that.
    parts += [os.getenv(name, "") for name in (standard_v02.ENV, standard_v02.DIR_ENV, standard_v02.VERSION_ENV)]
    parts += [_file_hash(here / name) for name in _PIPELINE_FILES]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def fingerprint(request_json: str, identity: str, rulings_digest: str) -> str:
    return hashlib.sha256("|".join((request_json, identity, rulings_digest)).encode()).hexdigest()


def observed(response) -> dict:
    """What the pipeline returned, read from the Response's typed fields. Its prose is not read."""
    proposal = response.answer or response.standard_proposal
    return {
        "status": response.status.value,
        "review_reason": response.review_reason,
        "approval_owner_role": response.approval_owner_role,
        "missing_fields": list(response.missing_fields),
        "standard_version": proposal.standard_version if proposal else None,
    }


def solve_remembered(request, solve, store: OnboardingMemory, scope: str, identity: str | None = None):
    """solve(), with a log of every run and no second model call for an unchanged ticket.

    A ticket is unchanged when its text and comments, the standard, the pipeline code, the model
    and the rulings in force are all the same as on an earlier run. Then the earlier Response is
    returned and the repeat is logged as a repeat. A failed run is never kept: it may be a
    provider outage, and the next trigger should try again.

    Memory never costs an answer. If the database fails before the run, the ticket is worked
    without it; if it fails after, the Response is returned and the missing log entry is reported.
    """
    from models import Response, Status

    ticket_ref = request.ticket_ref
    kept = print_of = None
    run = {"store": store, "scope": scope, "read_failed": False, "at": time.time()}
    token = _active.set(run)
    digest = None
    try:
        try:
            # First, and whatever happens next: kept answers past their retention go, even when the log is full.
            store.forget_replays(scope, replay_days())
        except sqlite3.Error as exc:
            LOG.warning("kept answers not expired this run (%s)", type(exc).__name__)
        try:
            _required("ticket_ref", ticket_ref)  # a blank reference cannot be logged or found again
            if len(ticket_ref) > MAX_TICKET_REF_CHARS:
                raise MemoryRefused("the ticket reference is too long to log")
            if store.episode_count() >= max_episodes():
                LOG.error("the memory log is full (%s rows); runs are no longer logged", max_episodes())
                raise MemoryRefused("the log is full")
            digest = store.rulings_digest(scope, at=run["at"])
            print_of = fingerprint(request.model_dump_json(), identity or pipeline_identity(), digest)
            kept = store.replay(scope, ticket_ref, print_of, not_before=time.time() - replay_days() * 86400)
        except (sqlite3.Error, ValueError, MemoryRefused) as exc:
            LOG.warning("memory not used for this run (%s)", exc if isinstance(exc, MemoryRefused) else type(exc).__name__)
            print_of = None
        if kept:
            episode_id, response_json = kept
            response = Response.model_validate_json(response_json)
            event = {"fingerprint": print_of, "pipeline_ran": False, "replay_of": episode_id, **observed(response)}
            kept_json = None
        else:
            started = time.perf_counter()
            response = solve(request)
            event = {"fingerprint": print_of, "pipeline_ran": True, "replay_of": None,
                     "seconds": round(time.perf_counter() - started, 3), **observed(response)}
            keep = response.status is not Status.FAILED and not run["read_failed"]
            if keep and print_of is not None:
                try:  # a ruling written while the run was in progress: the answer may rest on either, so it is not kept
                    keep = store.rulings_digest(scope, at=run["at"]) == digest
                except sqlite3.Error:
                    keep = False
            kept_json = response.model_dump_json() if keep else None
        if print_of is not None:
            try:
                store.log(scope, ticket_ref, event, response=kept_json)
            except sqlite3.Error as exc:
                LOG.error("run not logged (%s): the explanation for this ticket is incomplete", type(exc).__name__)
        return response
    finally:
        _active.reset(token)


# The fields an account of a run can be checked on. Free text is not checked: a pattern scorer
# over prose misreads layouts (the TC5 lesson), so an explanation states these as data.
CLAIM_FIELDS = ("status", "review_reason", "approval_owner_role", "standard_version", "pipeline_ran", "replay_of")


def explain(store: OnboardingMemory, scope: str, ticket_ref: str) -> dict:
    """What the app did on a ticket, rendered from the log and nothing else."""
    runs = [{"episode": episode.id, "at": episode.created, **{name: episode.event.get(name) for name in CLAIM_FIELDS}}
            for episode in store.episodes(scope, ticket_ref)]
    return {"ticket_ref": ticket_ref, "runs": runs}


def explanation_mismatches(account: dict, episodes: list[Episode]) -> list[str]:
    """Where an account of a ticket's runs differs from the log. Empty means it matches.

    `account` has the shape explain() returns. Use this on any account that did not come from
    explain(), a model's above all.
    """
    runs = account.get("runs") if isinstance(account, dict) else None
    if not isinstance(runs, list):
        return ["the account lists no runs"]
    problems = []
    if episodes and account.get("ticket_ref") != episodes[0].ticket_ref:
        problems.append("the account is about another ticket")
    if len(runs) != len(episodes):
        problems.append(f"the account has {len(runs)} runs, the log has {len(episodes)}")
    for number, (run, episode) in enumerate(zip(runs, episodes), start=1):
        logged = {"episode": episode.id, **{name: episode.event.get(name) for name in CLAIM_FIELDS}}
        for name, value in logged.items():
            claimed = run.get(name) if isinstance(run, dict) else None
            # Same type as well as same value: True is not episode 1.
            if type(claimed) is not type(value) or claimed != value:
                problems.append(f"run {number}: {name} is {value!r} in the log, the account says {claimed!r}")
    return problems
