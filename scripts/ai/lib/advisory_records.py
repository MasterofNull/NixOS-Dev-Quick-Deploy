"""Transactional security advisory catalog backed by the existing AIDB Postgres.

Trust-model invariants (every authorization or trust decision below implements exactly these):

I1. An alias assertion's identity is (root aq_id, alias, publisher identity, event). An identical repeat
    is a no-op: no new row and no audit change. A different publisher asserting an existing link
    records one 'confirmed' evidence row, once per publisher.
I2. A merge of A and B is authorized iff an alias was asserted with event 'alias' and an allowlisted
    outcome (linked, confirmed, quarantined) on BOTH roots by the SAME publisher identity, AND no
    agent-hypothesis was asserted on ANY alias present on both sides, unless a reviewer is given.
I3. Merge is idempotent: if A and B already resolve to the same root, return 'merged' and write nothing.
I4. Audit rows (event 'merge') are never evidence and never count as a hypothesis.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from psycopg import connect as pg_connect
from psycopg.types.json import Jsonb

from advisory_origins import load_origins

if TYPE_CHECKING:
    from psycopg import Connection
    from psycopg.rows import TupleRow

JsonObject = dict[str, object]
KINDS = frozenset({"upstream-fact", "local-observation", "agent-hypothesis"})
STATES = frozenset({"reported", "unresolved", "disputed", "mitigated", "false-positive", "fixed"})
CLOSED = frozenset({"mitigated", "false-positive", "fixed"})
PROMOTION_STATES = frozenset({"draft", "promoted", "revoked"})
ALLOWED_RECEIPT_VERDICTS = frozenset({"APPROVED", "PASS", "PASS_WITH_FOLLOWUPS"})
RAG_LESSON_NAMESPACE = uuid.UUID("6f18d328-71a5-4d8e-99b8-8a77f2449cd2")


def connect() -> Connection[TupleRow]:
    dsn = os.environ.get("POSTGRES_URL")
    if not dsn:
        raise ValueError("Set POSTGRES_URL to the AIDB Postgres connection URL")
    return pg_connect(dsn)


def _mapping(value: object, label: str) -> JsonObject:
    if not isinstance(value, dict) or not value:
        raise ValueError(f"{label} must be a nonempty object")
    return cast("JsonObject", value)


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _timestamp(value: object, label: str) -> datetime:
    stamp = datetime.fromisoformat(_text(value, label))
    if stamp.tzinfo is None:
        raise ValueError(f"{label} requires a UTC offset")
    return stamp.astimezone(UTC)


def _objects(value: object, label: str) -> list[JsonObject]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    return [_mapping(item, label) for item in cast("list[object]", value)]


def _fingerprint(origin: JsonObject, statement: JsonObject) -> str:
    content = json.dumps([origin, statement], sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(content.encode()).hexdigest()


def _subject_key(subject: JsonObject) -> JsonObject:
    # Evidence about a range or patch changes over time within the same assessed scope.
    return {key: subject[key] for key in ("ecosystem", "package", "scope", "closure", "repository") if key in subject}


class AdvisoryStore:
    def __init__(self, connection: Connection[TupleRow], origins: dict[str, bool] | None = None) -> None:
        self._db = connection
        self._origins = load_origins() if origins is None else origins.copy()

    def _lock(self) -> None:
        # Serialize writers across identity, alias and redirect decisions.
        self._db.execute("LOCK TABLE advisory_records IN SHARE ROW EXCLUSIVE MODE")

    def _origin(self, value: object) -> JsonObject:
        origin = _mapping(value, "origin")
        source = _text(origin.get("source"), "origin.source")
        if source not in self._origins:
            raise ValueError(f"Unknown advisory origin {source}")
        kind = _text(origin.get("kind"), "origin.kind")
        if kind not in KINDS:
            raise ValueError(f"Unknown advisory origin kind {kind}")
        digest = _text(origin.get("digest"), "origin.digest").removeprefix("sha256:")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("origin.digest must be a lowercase SHA-256 digest")
        return {
            "source": source,
            "native_id": _text(origin.get("native_id"), "origin.native_id"),
            "locator": _text(origin.get("locator"), "origin.locator"),
            "retrieved_at": _timestamp(origin.get("retrieved_at"), "origin.retrieved_at").isoformat(),
            "kind": kind,
            "digest": digest,
        }

    def _assertion(self, assertion: JsonObject) -> tuple[JsonObject, JsonObject]:
        return self._origin(assertion.get("origin")), _mapping(assertion.get("statement"), "statement")

    def _append(self, aq_id: str, origin: JsonObject, statement: JsonObject) -> int:
        fingerprint = _fingerprint(origin, statement)
        existing = self._db.execute(
            "SELECT ordinal FROM advisory_assertions WHERE aq_id = %s AND fingerprint = %s",
            (aq_id, fingerprint),
        ).fetchone()
        if existing is not None:
            return cast("int", existing[0])
        row = self._db.execute(
            """
            INSERT INTO advisory_assertions (aq_id, fingerprint, origin, statement)
            VALUES (%s, %s, %s, %s)
            RETURNING ordinal
            """,
            (aq_id, fingerprint, Jsonb(origin), Jsonb(statement)),
        ).fetchone()
        assert row is not None
        return cast("int", row[0])

    def _accept(self, origin: JsonObject, statement: JsonObject) -> str:
        key = (origin["source"], origin["native_id"])
        row = self._db.execute(
            "SELECT aq_id FROM advisory_acceptance_keys WHERE source = %s AND native_id = %s", key
        ).fetchone()
        if row is None:
            year = datetime.now(UTC).year
            counter = self._db.execute(
                """
                INSERT INTO advisory_year_counters (year, last_number) VALUES (%s, 1)
                ON CONFLICT (year) DO UPDATE SET last_number = advisory_year_counters.last_number + 1
                RETURNING last_number
                """,
                (year,),
            ).fetchone()
            assert counter is not None
            aq_id = f"AQ-{year:04d}-{cast('int', counter[0]):04d}"
            self._db.execute("INSERT INTO advisory_records (aq_id) VALUES (%s)", (aq_id,))
            self._db.execute(
                "INSERT INTO advisory_acceptance_keys (source, native_id, aq_id) VALUES (%s, %s, %s)",
                (*key, aq_id),
            )
        else:
            aq_id = cast("str", row[0])
        self._append(aq_id, origin, statement)
        return aq_id

    def accept(self, assertion: JsonObject) -> str:
        origin, statement = self._assertion(assertion)
        with self._db.transaction():
            self._lock()
            return self._accept(origin, statement)

    def add_assertion(self, aq_id: str, assertion: JsonObject) -> None:
        origin, statement = self._assertion(assertion)
        with self._db.transaction():
            self._lock()
            self._resolve(aq_id)
            self._append(aq_id, origin, statement)

    def _resolve(self, aq_id: str) -> str:
        while True:
            row = self._db.execute(
                "SELECT redirect_to FROM advisory_records WHERE aq_id = %s", (aq_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown advisory record {aq_id}")
            redirect = cast("str | None", row[0])
            if redirect is None:
                return aq_id
            aq_id = redirect

    def _is_publisher_fact(self, origin: JsonObject) -> bool:
        source = _text(origin["source"], "origin.source")
        return origin["kind"] == "upstream-fact" and not self._origins[source] and not source.startswith("internal-")

    def _alias_event(
        self, aq_id: str, alias: str, origin: JsonObject, outcome: str, reviewer: str | None = None,
        event: str = "alias",
    ) -> str:
        statement: JsonObject = {"alias": alias, "outcome": outcome}
        if reviewer is not None:
            statement["reviewer"] = reviewer
        if event != "alias":
            # Part of the fingerprint so an audit row never collides with an alias claim.
            statement["event"] = event
        assertion = self._append(aq_id, origin, statement)
        self._db.execute(
            """
            INSERT INTO advisory_aliases (aq_id, assertion, alias, outcome, event)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT (aq_id, assertion) DO NOTHING
            """,
            (aq_id, assertion, alias, outcome, event),
        )
        return outcome

    @staticmethod
    def _identity(provenance: JsonObject) -> Jsonb:
        # retrieved_at is excluded: re-fetching the same publisher record is the same assertion.
        return Jsonb({key: provenance[key] for key in ("source", "native_id", "locator", "kind", "digest")})

    def link_alias(self, aq_id: str, alias: str, origin: JsonObject) -> str:
        """Record a publisher alias assertion (invariant I1)."""
        provenance = self._origin(origin)
        alias = _text(alias, "alias").strip()
        if alias.upper().startswith(("CVE-", "GHSA-")):
            alias = alias.upper()
        with self._db.transaction():
            root = self._resolve_locked(aq_id)
            prior = self._db.execute(
                """
                SELECT a.outcome FROM advisory_aliases a JOIN advisory_assertions s
                    ON (a.aq_id, a.assertion) = (s.aq_id, s.ordinal)
                WHERE a.event = 'alias' AND a.alias = %s AND a.aq_id = ANY(%s) AND s.origin @> %s
                ORDER BY a.assertion LIMIT 1
                """,
                (alias, self._members(root), self._identity(provenance)),
            ).fetchone()
            if prior is not None:
                return "quarantined" if prior[0] == "quarantined" else "linked"
            row = self._db.execute(
                "SELECT aq_id FROM advisory_aliases WHERE alias = %s AND outcome = 'linked'", (alias,)
            ).fetchone()
            if not self._is_publisher_fact(provenance) or (row and self._resolve(cast("str", row[0])) != root):
                return self._alias_event(root, alias, provenance, "quarantined")
            if row:
                self._alias_event(root, alias, provenance, "confirmed")
                return "linked"
            return self._alias_event(root, alias, provenance, "linked")

    def _resolve_locked(self, aq_id: str) -> str:
        self._lock()
        return self._resolve(aq_id)

    def merge(self, aq_id: str, into_id: str, origin: JsonObject, *, reviewer: str | None = None) -> str:
        """Record an identity decision based on a pinned publisher assertion (invariants I2-I4)."""
        provenance = self._origin(origin)
        if reviewer is not None:
            _text(reviewer, "reviewer")
        with self._db.transaction():
            source = self._resolve_locked(aq_id)
            target = self._resolve(into_id)
            if source == target:
                return "merged"
            if not self._is_publisher_fact(provenance):
                return self._alias_event(source, into_id, provenance, "quarantined", event="merge")
            members = self._members(source)
            target_members = self._members(target)
            identity = self._identity(provenance)
            # I2: the same publisher identity asserted an alias, as an alias event with an
            # allowlisted outcome, on both roots. Merge audit rows (event 'merge') never match.
            shared_alias = self._db.execute(
                """
                SELECT 1
                FROM advisory_aliases left_alias
                JOIN advisory_aliases right_alias ON right_alias.alias = left_alias.alias
                    AND right_alias.aq_id <> left_alias.aq_id
                JOIN advisory_assertions left_evidence
                    ON (left_alias.aq_id, left_alias.assertion) = (left_evidence.aq_id, left_evidence.ordinal)
                JOIN advisory_assertions right_evidence
                    ON (right_alias.aq_id, right_alias.assertion) = (right_evidence.aq_id, right_evidence.ordinal)
                WHERE left_alias.aq_id = ANY(%s) AND right_alias.aq_id = ANY(%s)
                    AND left_alias.event = 'alias' AND right_alias.event = 'alias'
                    AND left_alias.outcome IN ('linked', 'confirmed', 'quarantined')
                    AND right_alias.outcome IN ('linked', 'confirmed', 'quarantined')
                    AND left_evidence.origin @> %s AND right_evidence.origin @> %s
                LIMIT 1
                """,
                (members, target_members, identity, identity),
            ).fetchone()
            if shared_alias is None:
                return self._alias_event(source, into_id, provenance, "quarantined", event="merge")
            # I2: an agent hypothesis on ANY alias present on both sides requires a reviewer.
            hypothesis = self._db.execute(
                """
                SELECT 1 FROM advisory_aliases a JOIN advisory_assertions s
                    ON (a.aq_id, a.assertion) = (s.aq_id, s.ordinal)
                WHERE a.event = 'alias' AND s.origin->>'kind' = 'agent-hypothesis'
                    AND a.aq_id = ANY(%s)
                    AND a.alias IN (
                        SELECT alias FROM advisory_aliases WHERE event = 'alias' AND aq_id = ANY(%s)
                        INTERSECT
                        SELECT alias FROM advisory_aliases WHERE event = 'alias' AND aq_id = ANY(%s)
                    )
                LIMIT 1
                """,
                (members + target_members, members, target_members),
            ).fetchone()
            if hypothesis is not None and reviewer is None:
                return self._alias_event(source, into_id, provenance, "quarantined", event="merge")
            self._db.execute("UPDATE advisory_records SET redirect_to = %s WHERE aq_id = %s", (target, source))
            return self._alias_event(source, into_id, provenance, "merged", reviewer, event="merge")

    def _members(self, root: str) -> list[str]:
        rows = self._db.execute(
            """
            WITH RECURSIVE members(aq_id) AS (
                SELECT aq_id FROM advisory_records WHERE aq_id = %s
                UNION ALL
                SELECT r.aq_id FROM advisory_records r JOIN members m ON r.redirect_to = m.aq_id
            )
            SELECT aq_id FROM members
            """,
            (root,),
        ).fetchall()
        return [cast("str", row[0]) for row in rows]

    def _exposures(self, root: str) -> list[JsonObject]:
        rows = self._db.execute(
            """
            SELECT to_jsonb(e) || jsonb_build_object('origin', a.origin)
            FROM advisory_exposures e JOIN advisory_assertions a
                ON (e.aq_id, e.assertion) = (a.aq_id, a.ordinal)
            WHERE e.aq_id = ANY(%s)
            ORDER BY e.assertion
            """,
            (self._members(root),),
        ).fetchall()
        return [cast("JsonObject", row[0]) for row in rows]

    def _set_exposure(self, aq_id: str, exposure: JsonObject) -> None:
        origin = self._origin(exposure.get("origin"))
        subject = _mapping(exposure.get("subject"), "subject")
        _text(subject.get("ecosystem"), "subject.ecosystem")
        _text(subject.get("package"), "subject.package")
        affected = _text(exposure.get("affected"), "affected")
        state = _text(exposure.get("state"), "state")
        if state not in STATES or affected not in {"affected", "unaffected", "unknown"}:
            raise ValueError("Unknown exposure state or assessment")
        author = _text(exposure.get("author"), "author")
        evidence = _mapping(exposure.get("evidence"), "decision evidence")
        expires_at = exposure.get("expires_at")
        expiry = None if expires_at is None else _timestamp(expires_at, "expires_at")
        if state in CLOSED and origin["kind"] == "agent-hypothesis":
            raise ValueError("Closing an exposure requires verified evidence")
        required = {
            "mitigated": ("verified_control",),
            "false-positive": ("mismatch",),
            "fixed": (
                ("corrective_revision", "passing_guard")
                if subject["ecosystem"] == "internal"
                else ("upstream_fix", "closure_proof")
            ),
        }.get(state, ())
        for field in required:
            _text(evidence.get(field), f"decision evidence.{field}")
        statement: JsonObject = {
            "subject": subject, "affected": affected, "state": state, "author": author, "evidence": evidence,
            "expires_at": None if expiry is None else expiry.isoformat(),
        }
        fingerprint = _fingerprint(origin, statement)
        replay = self._db.execute(
            """
            SELECT 1 FROM advisory_exposures e JOIN advisory_assertions a
                ON (e.aq_id, e.assertion) = (a.aq_id, a.ordinal)
            WHERE e.aq_id = %s AND a.fingerprint = %s
            """,
            (aq_id, fingerprint),
        ).fetchone()
        if replay is not None:
            return
        key = _subject_key(subject)
        previous = next(
            (event for event in reversed(self._exposures(self._resolve(aq_id)))
             if _subject_key(_mapping(event["subject"], "subject")) == key),
            None,
        )
        if (
            previous and previous["state"] in CLOSED and state not in CLOSED
            and previous["evidence"] == evidence and previous["affected"] == affected
            and previous["subject"] == subject
        ):
            raise ValueError("Reopening requires materially changed evidence")
        assertion = self._append(aq_id, origin, statement)
        self._db.execute(
            """
            INSERT INTO advisory_exposures (aq_id, assertion, subject, affected, state, author, evidence, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (aq_id, assertion, Jsonb(subject), affected, state, author, Jsonb(evidence), expiry),
        )

    def set_exposure(self, aq_id: str, exposure: JsonObject) -> None:
        with self._db.transaction():
            self._lock()
            self._set_exposure(aq_id, exposure)

    def current_exposures(self, aq_id: str, as_of: datetime | None = None) -> list[JsonObject]:
        if as_of is not None and as_of.tzinfo is None:
            raise ValueError("as_of requires a UTC offset")
        with self._db.transaction():
            self._db.execute("LOCK TABLE advisory_records IN SHARE MODE")
            now = datetime.now(UTC) if as_of is None else as_of
            current: dict[str, JsonObject] = {}
            for exposure in self._exposures(self._resolve(aq_id)):
                if _timestamp(exposure["decided_at"], "decided_at") > now:
                    continue
                key = _subject_key(_mapping(exposure["subject"], "subject"))
                expiry = exposure["expires_at"]
                exposure["expired"] = expiry is not None and _timestamp(expiry, "expires_at") <= now
                current[json.dumps(key, sort_keys=True)] = exposure
            return [current[key] for key in sorted(current)]

    def import_triage(self, entries: list[JsonObject]) -> list[str]:
        ids: list[str] = []
        with self._db.transaction():
            self._lock()
            for entry in entries:
                assertions = _objects(entry.get("assertions"), "assertions")
                if not assertions:
                    raise ValueError("Each triage entry needs at least one assertion")
                origin, statement = self._assertion(assertions[0])
                aq_id = self._accept(origin, statement)
                for assertion in assertions[1:]:
                    self._append(aq_id, *self._assertion(assertion))
                for exposure in _objects(entry.get("exposures", []), "exposures"):
                    self._set_exposure(aq_id, exposure)
                ids.append(aq_id)
        return ids

    def export(self) -> JsonObject:
        """Return a consistent, ordered snapshot, including superseded evidence."""
        with self._db.transaction():
            self._db.execute("LOCK TABLE advisory_records IN SHARE MODE")
            self._db.execute("SET LOCAL TIME ZONE 'UTC'")
            rows = self._db.execute(
                """
                SELECT jsonb_build_object(
                    'aq_id', r.aq_id,
                    'redirect_to', r.redirect_to,
                    'origins', COALESCE((
                        SELECT jsonb_agg(DISTINCT s.origin ORDER BY s.origin)
                        FROM advisory_assertions s WHERE s.aq_id = r.aq_id
                    ), '[]'::jsonb),
                    'assertions', COALESCE((
                        SELECT jsonb_agg(to_jsonb(s) ORDER BY s.ordinal)
                        FROM advisory_assertions s WHERE s.aq_id = r.aq_id
                    ), '[]'::jsonb),
                    'aliases', COALESCE((
                        SELECT jsonb_agg(to_jsonb(a) || jsonb_build_object('origin', s.origin) ORDER BY a.assertion)
                        FROM advisory_aliases a JOIN advisory_assertions s
                            ON (a.aq_id, a.assertion) = (s.aq_id, s.ordinal)
                        WHERE a.aq_id = r.aq_id
                    ), '[]'::jsonb),
                    'exposures', COALESCE((
                        SELECT jsonb_agg(to_jsonb(e) || jsonb_build_object('origin', s.origin) ORDER BY e.assertion)
                        FROM advisory_exposures e JOIN advisory_assertions s
                            ON (e.aq_id, e.assertion) = (s.aq_id, s.ordinal)
                        WHERE e.aq_id = r.aq_id
                    ), '[]'::jsonb)
                )
                FROM advisory_records r ORDER BY r.aq_id
                """
            ).fetchall()
        return {"schema_version": 1, "records": [cast("JsonObject", row[0]) for row in rows]}


def lesson_rag_point_id(lesson_id: str, collection: str) -> str:
    """Deterministic UUIDv5 point ID for advisory lessons in RAG collections (PRD-rev3)."""
    lid = _text(lesson_id, "lesson_id").strip()
    col = _text(collection, "collection").strip()
    name = json.dumps([lid, col], ensure_ascii=False, separators=(",", ":"))
    return str(uuid.uuid5(RAG_LESSON_NAMESPACE, name))


def compute_lesson_digest(lesson_path: Path) -> str:
    """Return lowercase SHA-256 hex digest of a merged advisory lesson file."""
    if not lesson_path.is_file():
        raise ValueError(f"Lesson file does not exist: {lesson_path}")
    return hashlib.sha256(lesson_path.read_bytes()).hexdigest()


def _sha256_hex(value: object, label: str) -> str:
    digest = _text(value, label).strip().removeprefix("sha256:")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError(f"{label} must be a lowercase 64-char SHA-256 hex digest")
    return digest


def validate_promotion_candidate(
    lesson: JsonObject,
    receipt: JsonObject,
    *,
    lesson_path: Path | None = None,
) -> JsonObject:
    """Fail-closed validation of an advisory lesson and its independent review receipt."""
    lesson_obj = _mapping(lesson, "lesson")
    receipt_obj = _mapping(receipt, "receipt")

    lesson_id = _text(lesson_obj.get("lesson_id"), "lesson.lesson_id").strip()
    aq_id = _text(lesson_obj.get("aq_id"), "lesson.aq_id").strip()
    summary = _text(lesson_obj.get("summary"), "lesson.summary").strip()
    repo_path = _text(lesson_obj.get("repo_path"), "lesson.repo_path").strip()

    raw_state = _text(lesson_obj.get("state"), "lesson.state").strip().lower()
    if raw_state == "draft":
        raise ValueError(f"Refusing to promote draft advisory lesson {lesson_id}")
    if raw_state not in {"approved", "ready"}:
        raise ValueError(f"Lesson {lesson_id} state must be 'approved' or 'ready', got {raw_state!r}")

    receipt_id = _text(receipt_obj.get("receipt_id"), "receipt.receipt_id").strip()
    reviewer = _text(receipt_obj.get("reviewer"), "receipt.reviewer").strip()
    merge_commit = _text(receipt_obj.get("merge_commit"), "receipt.merge_commit").strip()
    verdict = _text(receipt_obj.get("verdict"), "receipt.verdict").strip().upper()

    if bool(receipt_obj.get("revoked", False)):
        raise ValueError(f"Refusing promotion with revoked receipt {receipt_id}")
    if verdict not in ALLOWED_RECEIPT_VERDICTS:
        raise ValueError(f"Receipt {receipt_id} verdict {verdict!r} is not eligible for promotion")
    if receipt_obj.get("guard_passed") is not True:
        raise ValueError(f"Receipt {receipt_id} requires guard_passed=true")
    if not re.fullmatch(r"[0-9a-f]{7,40}", merge_commit.lower()):
        raise ValueError(f"Receipt {receipt_id} merge_commit {merge_commit!r} is not a valid git commit SHA")

    author_raw = receipt_obj.get("author") or lesson_obj.get("author")
    if not isinstance(author_raw, str) or not author_raw.strip():
        raise ValueError(f"Lesson {lesson_id} requires non-empty author for independent review verification")
    author = author_raw.strip()
    if author.lower() == reviewer.lower():
        raise ValueError(f"Self-review forbidden: reviewer {reviewer!r} matches author {author!r}")

    receipt_digest = _sha256_hex(receipt_obj.get("lesson_digest"), "receipt.lesson_digest")

    has_verified_digest = False
    if "digest" in lesson_obj and lesson_obj.get("digest") is not None:
        lesson_digest = _sha256_hex(lesson_obj.get("digest"), "lesson.digest")
        if lesson_digest != receipt_digest:
            raise ValueError(
                f"Lesson digest mismatch for {lesson_id}: lesson={lesson_digest[:12]} != receipt={receipt_digest[:12]}"
            )
        has_verified_digest = True

    if lesson_path is not None:
        actual_digest = compute_lesson_digest(lesson_path)
        if actual_digest != receipt_digest:
            raise ValueError(
                f"On-disk lesson digest mismatch for {lesson_id}: file={actual_digest[:12]} != receipt={receipt_digest[:12]}"
            )
        has_verified_digest = True

    if not has_verified_digest:
        raise ValueError(f"Lesson {lesson_id} requires either a verified lesson_path or matching lesson.digest")

    collection = str(lesson_obj.get("collection") or "error-solutions").strip() or "error-solutions"
    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    return {
        "lesson_id": lesson_id,
        "aq_id": aq_id,
        "state": "promoted",
        "digest": receipt_digest,
        "repo_path": repo_path,
        "summary": summary[:320],
        "collection": collection,
        "receipt_id": receipt_id,
        "merge_commit": merge_commit,
        "reviewer": reviewer,
        "verdict": verdict,
        "promoted_at": now_iso,
        "fact_key": f"advisory-lesson:{lesson_id}",
        "rag_point_id": lesson_rag_point_id(lesson_id, collection),
    }


def build_memory_broker_fact(record: JsonObject, *, revoked: bool = False) -> JsonObject:
    """Build a bounded (<=500 char) MemoryBroker /api/memory/facts entry for a promoted/revoked lesson."""
    lesson_id = _text(record.get("lesson_id"), "record.lesson_id")
    aq_id = _text(record.get("aq_id"), "record.aq_id")
    digest = _sha256_hex(record.get("digest"), "record.digest")
    repo_path = _text(record.get("repo_path"), "record.repo_path")
    receipt_id = _text(record.get("receipt_id"), "record.receipt_id")
    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")

    if revoked:
        reason = str(record.get("revoke_reason") or "revoked").strip()
        fact_text = (
            f"[REVOKED] Advisory lesson {lesson_id} ({aq_id}) revoked: {reason}. "
            f"path={repo_path} digest={digest[:16]} receipt={receipt_id}"
        )[:500]
        return {
            "fact": fact_text,
            "scope": "security-advisory",
            "confidence": 0.1,
            "source": "aq-advisory-sync",
            "fact_key": f"advisory-lesson:{lesson_id}",
            "valid_from": str(record.get("promoted_at") or now_iso),
            "valid_until": str(record.get("revoked_at") or now_iso),
        }

    summary = str(record.get("summary") or "").strip()
    fact_text = (
        f"Advisory lesson {lesson_id} ({aq_id}): {summary} "
        f"[path={repo_path} digest={digest[:16]} receipt={receipt_id}]"
    )[:500]
    return {
        "fact": fact_text,
        "scope": "security-advisory",
        "confidence": 0.95,
        "source": "aq-advisory-sync",
        "fact_key": f"advisory-lesson:{lesson_id}",
        "valid_from": str(record.get("promoted_at") or now_iso),
    }


class AdvisoryPromotionLedger:
    """Atomic file-backed ledger for promoted and revoked security advisory lessons."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, JsonObject]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Corrupt advisory promotion ledger {self.path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise ValueError(f"Advisory promotion ledger {self.path} must be a JSON object")
        entries_raw = raw.get("entries", {})
        if not isinstance(entries_raw, dict):
            raise ValueError(f"Advisory promotion ledger {self.path} 'entries' must be an object")
        entries: dict[str, JsonObject] = {}
        for key, value in cast("dict[object, object]", entries_raw).items():
            if not isinstance(key, str) or not isinstance(value, dict):
                raise ValueError(f"Invalid ledger entry for key {key!r}")
            entries[key] = cast("JsonObject", value)
        return entries

    def save(self, entries: dict[str, JsonObject]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "updated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "entries": entries,
        }
        fd, tmp_name = tempfile.mkstemp(prefix=".advisory-ledger-", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def _lock_path(self) -> Path:
        return self.path.with_suffix(f"{self.path.suffix}.lock")

    def promote(
        self,
        lesson: JsonObject,
        receipt: JsonObject,
        *,
        lesson_path: Path | None = None,
    ) -> tuple[JsonObject, bool]:
        verified = validate_promotion_candidate(lesson, receipt, lesson_path=lesson_path)
        lesson_id = cast("str", verified["lesson_id"])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._lock_path(), "a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                entries = self.load()
                existing = entries.get(lesson_id)
                if existing is not None:
                    if (
                        existing.get("state") == "promoted"
                        and existing.get("digest") == verified["digest"]
                        and existing.get("receipt_id") == verified["receipt_id"]
                    ):
                        return existing, False
                    if existing.get("state") == "revoked" and existing.get("receipt_id") == verified["receipt_id"]:
                        raise ValueError(
                            f"Lesson {lesson_id} was revoked under receipt {verified['receipt_id']}; a new review receipt is required"
                        )
                entries[lesson_id] = verified
                self.save(entries)
                return verified, True
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def revoke(self, lesson_id: str, *, reason: str, actor: str) -> JsonObject:
        lid = _text(lesson_id, "lesson_id").strip()
        why = _text(reason, "reason").strip()
        who = _text(actor, "actor").strip()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._lock_path(), "a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                entries = self.load()
                existing = entries.get(lid)
                if existing is None:
                    raise ValueError(f"Cannot revoke unknown advisory lesson {lid}")
                updated = dict(existing)
                updated["state"] = "revoked"
                updated["revoked_at"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
                updated["revoke_reason"] = why
                updated["revoked_by"] = who
                entries[lid] = updated
                self.save(entries)
                return updated
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def reconcile(self, *, repo_root: Path | None = None) -> dict[str, object]:
        entries = self.load()
        promoted: list[str] = []
        revoked: list[str] = []
        drifted: list[dict[str, str]] = []
        for lid, rec in sorted(entries.items()):
            state = str(rec.get("state") or "")
            if state == "revoked":
                revoked.append(lid)
                continue
            if state != "promoted":
                drifted.append({"lesson_id": lid, "reason": f"unexpected state {state!r}"})
                continue
            digest = str(rec.get("digest") or "")
            receipt_id = str(rec.get("receipt_id") or "")
            repo_path = str(rec.get("repo_path") or "")
            if not re.fullmatch(r"[0-9a-f]{64}", digest) or not receipt_id or not repo_path:
                drifted.append({"lesson_id": lid, "reason": "missing provenance digest, receipt_id, or repo_path"})
                continue
            if repo_root is not None:
                disk_path = repo_root / repo_path
                if not disk_path.is_file():
                    drifted.append({"lesson_id": lid, "reason": f"lesson file missing: {repo_path}"})
                    continue
                actual = compute_lesson_digest(disk_path)
                if actual != digest:
                    drifted.append({
                        "lesson_id": lid,
                        "reason": f"digest drift: disk={actual[:12]} != ledger={digest[:12]}",
                    })
                    continue
            promoted.append(lid)
        return {
            "ok": len(drifted) == 0,
            "promoted": promoted,
            "revoked": revoked,
            "drifted": drifted,
        }
