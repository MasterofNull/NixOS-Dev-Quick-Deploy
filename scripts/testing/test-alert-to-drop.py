#!/usr/bin/env python3
"""Tests for scripts/ai/aq-alert-to-drop."""
import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ai" / "lib"))
_loader = importlib.machinery.SourceFileLoader("aq_alert_to_drop", str(ROOT / "scripts/ai/aq-alert-to-drop"))
_spec = importlib.util.spec_from_loader("aq_alert_to_drop", _loader)
assert _spec is not None
mod = importlib.util.module_from_spec(_spec)
_loader.exec_module(mod)


def alert(title, detail="", boundary="human_gate", source="health", i="1"):
    return {"id": i, "source": source, "title": title, "detail": detail, "status": "pending",
            "autonomy_boundary": boundary, "proposed_action": "fix it"}


class T(unittest.TestCase):
    def test_tiers(self):
        self.assertEqual(mod.classify(alert("rebuild in progress", boundary="rebuild_required")), 0)
        self.assertEqual(mod.classify(alert("service flap", "transient restarting")), 0)
        self.assertEqual(mod.classify(alert("aq-qa probe failing", "traceback in check")), 1)
        self.assertEqual(mod.classify(alert("sudo required", "policy gate")), 2)
        self.assertEqual(mod.classify(alert("tarpit triggered", "traceback")), 2)

    def _run(self, alerts, d, now=None, dry=False):
        att = d / "ATTENTION.json"
        att.write_text(json.dumps({"alerts": alerts}))
        return mod.run(att, d / "drops", dry, now)

    def test_drop_schema_and_fields(self):
        try:
            from drop_spec import DropSpec
        except ImportError:
            self.skipTest("drop_spec deps (yaml) unavailable")
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            r = self._run([alert("probe defect `x`; rm -rf /", "bad $(thing) && more")], d)
            self.assertEqual(len(r["written"]), 1)
            p = d / "drops" / r["written"][0]
            spec = DropSpec.from_file(p)
            self.assertEqual(spec.role, "implementer")
            import yaml
            raw = yaml.safe_load(p.read_text())
            self.assertEqual(raw["sandbox"], "aq-bwrap-sandbox")
            self.assertEqual(raw["guard"], "aq-guard-fast")
            self.assertIs(raw["requires_pr"], True)
            self.assertIs(raw["no_push_main"], True)

    def test_dedup_cooldown(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            a = [alert("probe defect")]
            r1 = self._run(a, d)
            self.assertEqual(len(r1["written"]), 1)
            r2 = self._run(a, d)  # existing drop pending
            self.assertEqual((len(r2["written"]), r2["deduped"]), (0, 1))
            drops = d / "drops"
            (drops / "archive").mkdir()
            for p in drops.glob("*.drop.yaml"):
                p.rename(drops / "archive" / p.name)
            r3 = self._run(a, d)  # archived within cooldown
            self.assertEqual(r3["deduped"], 1)
            r4 = self._run(a, d, now=__import__("time").time() + mod.COOLDOWN_S + 60)
            self.assertEqual(len(r4["written"]), 1)

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            r = self._run([alert("probe defect")], d, dry=True)
            self.assertEqual(len(r["written"]), 1)
            self.assertFalse((d / "drops").exists())

    def test_tier_counts(self):
        with tempfile.TemporaryDirectory() as t:
            r = self._run([alert("probe defect", i="1"), alert("sudo policy", i="2"),
                           alert("rebuild", boundary="rebuild_required", i="3")], Path(t))
            self.assertEqual((r["tier0"], r["tier1"], r["tier2"]), (1, 1, 1))


if __name__ == "__main__":
    unittest.main()
