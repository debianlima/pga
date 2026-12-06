"""Testes do validador de delegação PGA-N01 — puros, sem autoridade."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pga_delegation", ROOT / "pga_delegation.py")
assert spec is not None and spec.loader is not None
pd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pd)


def grant(**over):
    base = {
        "schema": "pga-delegation/1",
        "delegation_id": "d-1",
        "issuer": "core",
        "subject": "pga:project-a",
        "audience": "agent:worker-1",
        "scope": ["project:a:read", "task:a:execute"],
        "parent_scope": ["project:a:read", "task:a:execute", "project:b:read"],
        "not_before": 1000,
        "expires_at": 2000,
        "depth": 1,
    }
    base.update(over)
    return base


class DelegationTests(unittest.TestCase):
    def test_valid_grant(self):
        r = pd.verify(grant(), {"core"}, 1500, "agent:worker-1")
        self.assertTrue(r["valid"])
        self.assertEqual(r["authority_effect"], "NONE")

    def test_false_issuer_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(grant(issuer="rogue"), {"core"}, 1500)
        self.assertIn("issuer_nao_confiavel", str(ctx.exception))

    def test_expired_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(grant(), {"core"}, 2000)
        self.assertIn("expirada", str(ctx.exception))

    def test_not_yet_valid_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(grant(), {"core"}, 999)
        self.assertIn("ainda_nao_valida", str(ctx.exception))

    def test_scope_amplification_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(grant(scope=["project:a:read", "project:b:write"]), {"core"}, 1500)
        self.assertIn("ampliacao_de_autoridade", str(ctx.exception))

    def test_wildcard_scope_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(grant(scope=["project:a:*"], parent_scope=["project:a:*"]), {"core"}, 1500)
        self.assertIn("scope_token_invalido", str(ctx.exception))

    def test_wrong_audience_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(grant(), {"core"}, 1500, "agent:other")
        self.assertIn("audiencia_divergente", str(ctx.exception))

    def test_depth_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(grant(depth=4), {"core"}, 1500)
        self.assertIn("profundidade_excedida", str(ctx.exception))

    def test_empty_scope_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(grant(scope=[]), {"core"}, 1500)
        self.assertIn("scope_invalido", str(ctx.exception))

    def test_subject_audience_must_differ(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(grant(audience="pga:project-a"), {"core"}, 1500)
        self.assertIn("subject_igual_audience", str(ctx.exception))

    def test_missing_field_is_rejected(self):
        for field in ("delegation_id", "issuer", "subject", "audience"):
            g = grant()
            del g[field]
            with self.assertRaises(pd.DelegationError) as ctx:
                pd.verify(g, {"core"}, 1500)
            self.assertIn("_ausente", str(ctx.exception))

    def test_cli_invalid_returns_2(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "grant.json"
            p.write_text(json.dumps(grant(issuer="rogue")), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "pga_delegation.py"),
                                   "--grant", str(p), "--trusted-issuer", "core", "--now", "1500"],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("issuer_nao_confiavel", proc.stdout)


if __name__ == "__main__":
    unittest.main()
