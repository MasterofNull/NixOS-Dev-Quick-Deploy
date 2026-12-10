#!/usr/bin/env python3
"""Advisory catalog contract and integration tests against a private PostgreSQL cluster."""

from __future__ import annotations

import ast
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "ai-stack/migrations/versions/20261209_01_advisory_catalog.py"
sys.path.insert(0, str(ROOT / "scripts/ai/lib"))

REQUIRED_ORIGINS = {
    "github-advisory", "cisa-kev", "nvd", "osv", "nixos-security", "epss",
    "exploit-db", "vendor-advisory", "internal-issue", "internal-error",
    "internal-review-finding", "internal-scan",
}


def migration_sql() -> tuple[str, ...]:
    for node in ast.parse(MIGRATION.read_text()).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "UPGRADE_SQL"
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise ValueError("catalog migration has no UPGRADE_SQL")


class CatalogContract(unittest.TestCase):
    def test_catalog_schema_and_vocabulary(self) -> None:
        origins = importlib.import_module("advisory_origins").load_origins()
        self.assertLessEqual(REQUIRED_ORIGINS, origins.keys())
        self.assertEqual({name for name in REQUIRED_ORIGINS if origins[name]}, {"epss", "exploit-db"})
        sql = " ".join(" ".join(migration_sql()).lower().split())
        for table in (
            "advisory_records", "advisory_assertions", "advisory_acceptance_keys",
            "advisory_aliases", "advisory_exposures", "advisory_year_counters",
        ):
            self.assertRegex(sql, rf"\bcreate table {table}\s*\(")
        self.assertRegex(sql, r"(?:primary key|unique)\s*\(\s*source\s*,\s*native_id\s*\)")
        self.assertIn("origin jsonb not null", sql)
        for field in ("source", "native_id", "locator", "retrieved_at", "kind", "digest"):
            self.assertRegex(sql, rf"origin->>?'{field}'")
        self.assertEqual(
            sql.count("foreign key (aq_id, assertion) references advisory_assertions (aq_id, ordinal)"), 2
        )
        for field, vocabulary in (
            ("origin->>'kind'", {"upstream-fact", "local-observation", "agent-hypothesis"}),
            ("affected", {"affected", "unaffected", "unknown"}),
            ("state", {"reported", "unresolved", "disputed", "mitigated", "false-positive", "fixed"}),
        ):
            match = re.search(rf"{re.escape(field)} in \(([^)]+)\)", sql)
            self.assertIsNotNone(match, field)
            if match:
                self.assertEqual(set(re.findall(r"'([^']+)'", match[1])), vocabulary)


@contextmanager
def disposable_postgres() -> Iterator[dict[str, str]]:
    with tempfile.TemporaryDirectory(prefix="aq-advisory-", dir="/tmp") as temp:
        root = Path(temp)
        data = root / "data"
        socket = root / "socket"
        socket.mkdir()
        subprocess.run(
            ["initdb", "-D", str(data), "-A", "trust", "-U", "advisory_test",
             "--no-locale", "-E", "UTF8"],
            check=True, stdout=subprocess.PIPE, timeout=30,
        )
        pidfile = data / "postmaster.pid"
        try:
            subprocess.run(
                ["pg_ctl", "-D", str(data), "-l", str(root / "server.log"), "-w", "-t", "15",
                 "-o", f"-h '' -k {socket}", "start"],
                check=True, stdout=subprocess.PIPE, timeout=20,
            )
            port = pidfile.read_text().splitlines()[3]
            yield {
                "host": str(socket), "port": port, "user": "advisory_test", "dbname": "postgres",
                "options": "-c statement_timeout=10000",
            }
        finally:
            if pidfile.exists():
                subprocess.run(
                    ["pg_ctl", "-D", str(data), "-w", "-t", "15", "-m", "immediate", "stop"],
                    check=True, stdout=subprocess.PIPE, timeout=20,
                )


def origin(native_id: str, source: str = "nvd", kind: str = "upstream-fact") -> dict[str, Any]:
    return {
        "source": source, "native_id": native_id, "kind": kind,
        "locator": "https://example.invalid/advisory",
        "retrieved_at": "2026-07-14T00:00:00Z",
        "digest": "sha256:" + "1" * 64,
    }


def assertion(native_id: str, **statement: object) -> dict[str, Any]:
    return {"origin": origin(native_id), "statement": statement or {"summary": native_id}}


def exposure(package: str, state: str, summary: str, **fields: object) -> dict[str, Any]:
    return {
        "subject": {"ecosystem": "nixos", "package": package},
        "affected": "unknown", "state": state, "author": "test-reviewer",
        "evidence": {"summary": summary}, "origin": origin("fixture-exposure"), **fields,
    }


class CatalogPostgres(unittest.TestCase):
    connection_options: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        postgres = disposable_postgres()
        cls.connection_options = postgres.__enter__()
        cls.addClassCleanup(postgres.__exit__, None, None, None)
        cls.psycopg = importlib.import_module("psycopg")
        cls.store_type = importlib.import_module("advisory_records").AdvisoryStore
        with cls.psycopg.connect(**cls.connection_options) as conn:
            for statement in migration_sql():
                conn.execute(statement)

    def setUp(self) -> None:
        conn = self.psycopg.connect(**self.connection_options)
        self.addCleanup(conn.close)
        self.store = self.store_type(conn)
        self.conn = conn

    def record(self, aq_id: str) -> dict[str, Any]:
        return next(record for record in self.store.export()["records"] if record["aq_id"] == aq_id)

    def test_assertion_origin_required_and_unknown_rejected(self) -> None:
        aq_id = self.store.accept(assertion("provenance"))
        before = self.record(aq_id)
        with self.assertRaises(ValueError):
            self.store.add_assertion(aq_id, {"origins": [origin("record-label")], "statement": {"summary": "missing"}})
        with self.assertRaises(ValueError):
            self.store.accept({"origin": origin("unknown", "unregistered"), "statement": {"summary": "bad"}})
        self.assertEqual(self.record(aq_id), before)
        second = {"origin": origin("provenance-osv", "osv"), "statement": {"summary": "contradictory fact"}}
        self.store.add_assertion(aq_id, second)
        record = self.record(aq_id)
        self.assertEqual({item["origin"]["source"] for item in record["assertions"]}, {"nvd", "osv"})
        self.assertEqual({item["source"] for item in record["origins"]}, {"nvd", "osv"})

    def test_acceptance_replay_and_concurrency(self) -> None:
        first = self.store.accept(assertion("replay"))
        self.assertRegex(first, r"^AQ-\d{4}-\d{4,}$")
        self.assertEqual(self.store.accept(assertion("replay")), first)
        self.assertEqual(len(self.record(first)["assertions"]), 1)
        self.conn.commit()

        ready = Barrier(2)

        def accept() -> str:
            with self.psycopg.connect(**self.connection_options) as conn:
                ready.wait(timeout=10)
                return self.store_type(conn).accept(assertion("concurrent"))

        with ThreadPoolExecutor(max_workers=2) as threads:
            jobs = [threads.submit(accept) for _ in range(2)]
            accepted = [job.result(timeout=20) for job in jobs]
        self.assertEqual(accepted[0], accepted[1])
        self.assertNotEqual(accepted[0], first)
        self.assertEqual(int(accepted[0].rsplit("-", 1)[1]), int(first.rsplit("-", 1)[1]) + 1)
        self.assertEqual(len(self.record(accepted[0])["assertions"]), 1)

    def test_alias_conflict_quarantines_and_verified_merge_redirects(self) -> None:
        first = self.store.accept(assertion("alias-first"))
        second = self.store.accept(assertion("alias-second"))
        alias = "CVE-2099-1234"
        self.assertEqual(self.store.link_alias(first, alias, origin(alias)), "linked")
        self.assertEqual(
            self.store.merge(second, first, origin(alias), reviewer="independent-reviewer"), "quarantined"
        )
        self.assertEqual(self.store.link_alias(second, alias, origin(alias)), "quarantined")
        self.assertEqual(
            self.store.link_alias(second, alias, origin(alias, kind="agent-hypothesis")), "quarantined"
        )
        self.assertEqual(
            self.store.merge(second, first, origin(alias, kind="agent-hypothesis")), "quarantined"
        )
        self.assertIsNone(self.record(second)["redirect_to"])
        self.store.set_exposure(second, exposure("merge-package", "reported", "observed"))
        before = self.record(second)["exposures"]
        self.assertEqual(self.store.merge(second, first, origin(alias)), "quarantined")
        self.assertEqual(
            self.store.merge(second, first, origin(alias), reviewer="independent-reviewer"), "merged"
        )
        self.assertEqual(self.record(second)["redirect_to"], first)
        self.assertEqual(self.record(second)["exposures"], before)
        self.assertIn("quarantined", [item["outcome"] for item in self.record(second)["aliases"]])

    def test_quarantined_merges_are_not_shared_alias_evidence(self) -> None:
        a = self.store.accept(assertion("evidence-a"))
        b = self.store.accept(assertion("evidence-b"))
        c = self.store.accept(assertion("evidence-c"))
        publisher = origin("CVE-2099-5555")
        self.assertEqual(self.store.merge(b, a, publisher), "quarantined")
        self.assertEqual(self.store.merge(c, a, publisher), "quarantined")
        self.assertEqual(self.store.merge(b, c, publisher, reviewer="independent-reviewer"), "quarantined")
        self.assertEqual(self.store.merge(b, c, publisher), "quarantined")
        self.assertIsNone(self.record(b)["redirect_to"])
        self.assertIsNone(self.record(c)["redirect_to"])

    def test_link_alias_records_event_on_redirect_root(self) -> None:
        root = self.store.accept(assertion("root-record"))
        moved = self.store.accept(assertion("moved-record"))
        shared = "CVE-2099-7777"
        self.assertEqual(self.store.link_alias(root, shared, origin(shared)), "linked")
        self.assertEqual(self.store.link_alias(moved, shared, origin(shared)), "quarantined")
        self.assertEqual(
            self.store.merge(moved, root, origin(shared), reviewer="independent-reviewer"), "merged"
        )
        later = "CVE-2099-7778"
        self.assertEqual(self.store.link_alias(moved, later, origin(later)), "linked")
        self.assertIn(later, [item["alias"] for item in self.record(root)["aliases"]])
        self.assertNotIn(later, [item["alias"] for item in self.record(moved)["aliases"]])
        linked = [
            item["statement"]["alias"] for item in self.record(root)["assertions"]
            if item["statement"].get("outcome") == "linked"
        ]
        self.assertIn(later, linked)

    def test_alias_claim_and_merge_audit_events_do_not_collide(self) -> None:
        target = self.store.accept(assertion("collide-target"))
        source = self.store.accept(assertion("collide-source"))
        hypothesis = origin("collide-claim", kind="agent-hypothesis")
        self.assertEqual(self.store.link_alias(source, target, hypothesis), "quarantined")
        self.assertEqual(self.store.merge(source, target, hypothesis), "quarantined")
        events = sorted(item["event"] for item in self.record(source)["aliases"])
        self.assertEqual(events, ["alias", "merge"])
        self.assertEqual(self.store.merge(source, target, hypothesis), "quarantined")
        events = sorted(item["event"] for item in self.record(source)["aliases"])
        self.assertEqual(events, ["alias", "merge"])

    def test_second_publisher_confirmation_is_merge_evidence(self) -> None:
        first = self.store.accept(assertion("confirm-first"))
        second = self.store.accept(assertion("confirm-second"))
        alias = "CVE-2099-8888"
        self.assertEqual(self.store.link_alias(first, alias, origin(alias, source="nvd")), "linked")
        osv = origin(alias, source="osv")
        self.assertEqual(self.store.link_alias(first, alias, osv), "linked")
        self.assertEqual(self.store.link_alias(second, alias, osv), "quarantined")
        self.assertEqual(self.store.merge(second, first, osv), "merged")
        self.assertEqual(self.record(second)["redirect_to"], first)

    def alias_rows(self, aq_id: str) -> list[tuple[str, str, str]]:
        return [(item["event"], item["outcome"], item["alias"]) for item in self.record(aq_id)["aliases"]]

    def test_i1_identical_assertion_repeat_is_a_noop_and_confirmation_is_once_per_publisher(self) -> None:
        a = self.store.accept(assertion("i1-a"))
        alias = "CVE-2099-0101"
        nvd, osv = origin(alias, source="nvd"), origin(alias, source="osv")
        self.assertEqual(self.store.link_alias(a, alias, nvd), "linked")
        self.assertEqual(self.store.link_alias(a, alias, osv), "linked")
        snapshot = self.record(a)
        self.assertEqual(self.store.link_alias(a, alias, nvd), "linked")
        self.assertEqual(self.store.link_alias(a, alias, osv), "linked")
        self.assertEqual(self.record(a), snapshot)
        self.assertEqual(
            sorted(outcome for _, outcome, _ in self.alias_rows(a)), ["confirmed", "linked"]
        )

    def test_i2_hypothesis_on_any_shared_alias_blocks_merge_without_reviewer(self) -> None:
        a = self.store.accept(assertion("i2-a"))
        b = self.store.accept(assertion("i2-b"))
        publisher = origin("i2-publisher")
        first, second = "CVE-2099-0201", "CVE-2099-0202"
        for alias in (first, second):
            self.assertEqual(self.store.link_alias(a, alias, publisher), "linked")
            self.assertEqual(self.store.link_alias(b, alias, publisher), "quarantined")
        hypothesis = origin("i2-hypothesis", kind="agent-hypothesis")
        self.assertEqual(self.store.link_alias(b, second, hypothesis), "quarantined")
        self.assertEqual(self.store.merge(b, a, publisher), "quarantined")
        self.assertIsNone(self.record(b)["redirect_to"])
        self.assertEqual(self.store.merge(b, a, publisher, reviewer="independent-reviewer"), "merged")
        self.assertEqual(self.record(b)["redirect_to"], a)

    def test_i2_merge_audit_rows_are_not_hypotheses(self) -> None:
        a = self.store.accept(assertion("i2b-a"))
        b = self.store.accept(assertion("i2b-b"))
        alias = "CVE-2099-0211"
        publisher = origin(alias)
        self.assertEqual(self.store.link_alias(a, alias, publisher), "linked")
        self.assertEqual(self.store.link_alias(b, alias, publisher), "quarantined")
        hypothesis = origin("i2b-hypothesis", kind="agent-hypothesis")
        self.assertEqual(self.store.merge(b, a, hypothesis), "quarantined")
        self.assertEqual(self.store.merge(b, a, publisher), "merged")

    def test_i3_merge_replay_is_idempotent(self) -> None:
        a = self.store.accept(assertion("i3-a"))
        b = self.store.accept(assertion("i3-b"))
        alias = "CVE-2099-0301"
        publisher = origin(alias)
        self.assertEqual(self.store.link_alias(a, alias, publisher), "linked")
        self.assertEqual(self.store.link_alias(b, alias, publisher), "quarantined")
        self.assertEqual(self.store.link_alias(b, alias, origin("i3-hyp", kind="agent-hypothesis")), "quarantined")
        self.assertEqual(self.store.merge(b, a, publisher, reviewer="independent-reviewer"), "merged")
        snapshot = (self.record(a), self.record(b))
        self.assertEqual(self.store.merge(b, a, publisher), "merged")
        self.assertEqual(self.store.merge(b, a, publisher, reviewer="independent-reviewer"), "merged")
        self.assertEqual((self.record(a), self.record(b)), snapshot)

    def test_package_history_expiry_and_reopening(self) -> None:
        aq_id = self.store.accept(assertion("exposure-history"))
        expires = datetime.now(timezone.utc) + timedelta(days=1)
        self.store.set_exposure(aq_id, exposure("pkg-a", "reported", "initial evidence"))
        self.store.set_exposure(aq_id, exposure("pkg-b", "reported", "other package"))
        closure = {"upstream_fix": "publisher revision", "closure_proof": "closure check"}
        self.store.set_exposure(
            aq_id,
            exposure("pkg-a", "fixed", "remediation", expires_at=expires.isoformat(), evidence=closure),
        )
        active = {item["subject"]["package"]: item for item in self.store.current_exposures(aq_id)}
        self.assertEqual(active["pkg-a"]["state"], "fixed")
        self.assertFalse(active["pkg-a"]["expired"])
        later = {
            item["subject"]["package"]: item
            for item in self.store.current_exposures(aq_id, as_of=expires + timedelta(seconds=1))
        }
        self.assertTrue(later["pkg-a"]["expired"])
        self.assertEqual(later["pkg-b"]["state"], "reported")
        with self.assertRaisesRegex(ValueError, "materially changed"):
            self.store.set_exposure(
                aq_id, exposure("pkg-a", "unresolved", "unchanged evidence", evidence=closure)
            )
        self.store.set_exposure(aq_id, exposure("pkg-a", "unresolved", "materially changed evidence"))
        history = self.record(aq_id)["exposures"]
        self.assertEqual(
            [item["state"] for item in history if item["subject"]["package"] == "pkg-a"],
            ["reported", "fixed", "unresolved"],
        )
        self.assertEqual(
            [item["state"] for item in history if item["subject"]["package"] == "pkg-b"], ["reported"]
        )

    def test_seed_cli_dry_run_import_and_replay(self) -> None:
        conninfo = self.psycopg.conninfo.make_conninfo(**self.connection_options)
        env = dict(os.environ, POSTGRES_URL=conninfo)
        cli = [sys.executable, str(ROOT / "scripts/ai/aq-triage"), "advisory-catalog"]
        seed_import = ("import", "--input", str(ROOT / "config/advisory-catalog-seeds.json"))

        def invoke(*args: str) -> dict[str, Any]:
            result = subprocess.run(
                [*cli, *args], env=env, check=True, stdout=subprocess.PIPE, timeout=20
            )
            return json.loads(result.stdout)

        before = invoke("export")
        preview = invoke(*seed_import, "--dry-run")
        self.assertTrue(preview["dry_run"])
        self.assertEqual(len(set(preview["aq_ids"])), 6)
        self.assertEqual(invoke("export"), before)
        accepted = invoke(*seed_import)
        self.assertEqual(accepted["aq_ids"], preview["aq_ids"])
        snapshot = invoke("export")
        self.assertEqual(len(snapshot["records"]), len(before["records"]) + 6)
        self.assertEqual(invoke(*seed_import), accepted)
        self.assertEqual(invoke("export"), snapshot)


class TriageImport(unittest.TestCase):
    """The --triage-revision parsers: malformed rows, expires= parsing and replay."""

    ORIGIN = {
        "source": "internal-review-finding", "locator": "abc123:.agents/plans/cve-triage-20261002/TRIAGE.md",
        "retrieved_at": "2026-07-14T00:00:00+00:00", "kind": "local-observation", "digest": "2" * 64,
    }
    TABLE = (
        "## Summary table (sorted)\n| package | a | versions | b | c | d | lever | confidence |\n"
        "|---|---|---|---|---|---|---|---|\n"
    )

    def setUp(self) -> None:
        self.importer = importlib.import_module("advisory_catalog_import")

    def test_markdown_malformed_row_and_empty_table_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "malformed triage row"):
            self.importer._markdown_decisions(self.TABLE + "| pkg | only | three |\n", self.ORIGIN)
        with self.assertRaisesRegex(ValueError, "no package decisions"):
            self.importer._markdown_decisions(self.TABLE, self.ORIGIN)
        row = "| pkg | 1 | 1.0 | 2 | 3 | 4 | bump | high |\n## Per-package evidence notes\n- pkg: why\n"
        (entry,) = self.importer._markdown_decisions(self.TABLE + row, self.ORIGIN)
        self.assertEqual(entry["assertions"][0]["statement"]["rationale"], "why")
        self.assertEqual(entry["assertions"][0]["origin"]["native_id"].rsplit(":", 1)[1], "pkg")

    def grype(self, *reasons: str) -> list[dict[str, Any]]:
        rules = "".join(
            f"  - vulnerability: CVE-2099-{n}\n    package:\n      name: pkg{n}\n      version: '1'\n"
            f"    reason: \"{reason}\"\n" for n, reason in enumerate(reasons)
        )
        return self.importer._grype_decisions("ignore:\n" + rules, dict(self.ORIGIN, source="internal-scan"))

    def test_grype_expires_parsing(self) -> None:
        valid, impossible, repeated, absent = self.grype(
            "ok expires=2027-02-15", "bad expires=2027-13-45", "twice expires=2027-01-01 expires=2027-01-02", "none"
        )
        self.assertEqual(valid["exposures"][0]["expires_at"], "2027-02-16T00:00:00+00:00")
        self.assertEqual(valid["assertions"][0]["statement"]["expiry"], "2027-02-15")
        self.assertEqual(valid["assertions"][0]["statement"]["flags"], [])
        for entry in (impossible, repeated):
            self.assertNotIn("expires_at", entry["exposures"][0])
            self.assertEqual(entry["assertions"][0]["statement"]["flags"], ["ambiguous", "undated"])
        self.assertEqual(absent["assertions"][0]["statement"]["flags"], ["undated"])
        with self.assertRaisesRegex(ValueError, "requires a package and reason"):
            self.grype("   ")
        with self.assertRaisesRegex(ValueError, "expected an ignore list"):
            self.importer._grype_decisions("ignore: nope\n", self.ORIGIN)

    def test_revision_import_replay_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-triage-repo-", dir="/tmp") as temp:
            repo = Path(temp)
            files = {
                self.importer.TRIAGE_PATH: self.TABLE + "| pkg | 1 | 1.0 | 2 | 3 | 4 | bump | high |\n",
                self.importer.GRYPE_PATH: (
                    "ignore:\n  - vulnerability: CVE-2099-1\n    package:\n      name: pkg\n"
                    "      version: '1'\n    reason: \"r expires=2027-02-15\"\n"
                ),
            }
            for name, text in files.items():
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / name).write_text(text)
            git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run([*git, "init", "-q"], check=True, timeout=20)
            subprocess.run([*git, "add", "-A"], check=True, timeout=20)
            subprocess.run([*git, "commit", "-q", "-m", "fixture"], check=True, timeout=20)
            first = self.importer.repository_triage("HEAD", repo)
            self.assertEqual(first, self.importer.repository_triage("HEAD", repo))
        self.assertEqual(len(first), 2)
        with disposable_postgres() as options:
            psycopg = importlib.import_module("psycopg")
            with psycopg.connect(**options) as conn:
                for statement in migration_sql():
                    conn.execute(statement)
                store = importlib.import_module("advisory_records").AdvisoryStore(conn)
                ids = store.import_triage(first)
                snapshot = store.export()
                self.assertEqual(store.import_triage(first), ids)
                self.assertEqual(store.export(), snapshot)
                self.assertEqual(len(set(ids)), 2)


class GateMutation(unittest.TestCase):
    """check-advisory-catalog.sh passes on the shipped contract and fails on a schema or vocabulary violation."""

    FILES = (
        "scripts/governance/tier0.d/check-advisory-catalog.sh",
        "scripts/testing/test-advisory-records.py",
        "scripts/ai/lib/advisory_origins.py",
        "scripts/ai/lib/advisory_records.py",
        "ai-stack/migrations/versions/20261209_01_advisory_catalog.py",
        "config/advisory-origins.json",
    )

    def run_gate(self, mutate: tuple[str, str] | None, target: str) -> int:
        with tempfile.TemporaryDirectory(prefix="aq-advisory-gate-", dir="/tmp") as temp:
            for name in self.FILES:
                destination = Path(temp) / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text((ROOT / name).read_text())
            if mutate:
                path = Path(temp) / target
                text = path.read_text()
                self.assertIn(mutate[0], text)
                path.write_text(text.replace(mutate[0], mutate[1], 1))
            gate = Path(temp) / "scripts/governance/tier0.d/check-advisory-catalog.sh"
            return subprocess.run(
                ["bash", str(gate), "--pre-commit"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=60,
            ).returncode

    def test_gate_passes_and_fails_closed(self) -> None:
        migration = "ai-stack/migrations/versions/20261209_01_advisory_catalog.py"
        self.assertEqual(self.run_gate(None, migration), 0)
        self.assertNotEqual(self.run_gate(("origin JSONB NOT NULL", "origin JSONB"), migration), 0)
        self.assertNotEqual(
            self.run_gate(('"osv": false', '"osv-renamed": false'), "config/advisory-origins.json"), 0
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["--contract-only"]:
        unittest.main(argv=[sys.argv[0], "CatalogContract"], verbosity=2)
    unittest.main(verbosity=2)
