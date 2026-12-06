"""Testes de autorização/revogação PGA-N02 — puros, sem fornecedor real."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pga_authorization", ROOT / "pga_authorization.py")
assert spec is not None and spec.loader is not None
pa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pa)
spec2 = importlib.util.spec_from_file_location("pga_delegation", ROOT / "pga_delegation.py")
assert spec2 is not None and spec2.loader is not None
pd = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(pd)

KEY_CORE = bytes.fromhex("11" * 32)
KEY_PROJ = bytes.fromhex("22" * 32)
KEYS = {"k-core": ("core", KEY_CORE), "k-proj": ("pga:project-a", KEY_PROJ)}


def sign(grant, key_id, secret):
    grant.setdefault("issuer_key_id", key_id)
    grant["signature"] = pd.signature_hex(grant, secret)
    return grant


def root(**over):
    base = {
        "schema": "pga-delegation/1", "delegation_id": "d-root", "issuer": "core",
        "issuer_key_id": "k-core", "subject": "pga:root", "audience": "pga:project-a",
        "scope": ["project:a:read", "project:a:copy", "project:a:invoke"],
        "not_before": 1000, "expires_at": 2000, "depth": 0, "root": True,
    }
    base.update(over)
    return sign(base, "k-core", KEY_CORE)


def child(**over):
    base = {
        "schema": "pga-delegation/1", "delegation_id": "d-child", "issuer": "pga:project-a",
        "issuer_key_id": "k-proj", "subject": "pga:project-a", "audience": "agent:worker-1",
        "scope": ["project:a:read", "project:a:copy", "project:a:invoke"],
        "parent_scope": ["project:a:read", "project:a:copy", "project:a:invoke"],
        "parent_delegation_id": "d-root", "not_before": 1100, "expires_at": 1900,
        "depth": 1, "root": False,
    }
    base.update(over)
    return sign(base, "k-proj", KEY_PROJ)


def req(**over):
    base = {"schema": "pga-authorization/1", "op_id": "op-1", "requester": "agent:worker-1",
            "resource": "project:a", "action": "read", "revocation_version": 3}
    base.update(over)
    return base


class AuthorizationTests(unittest.TestCase):
    def run_auth(self, request=None, revocations=None, seen=None, chain=None, now=1500):
        return pa.authorize(chain or [root(), child()], KEYS, now, request or req(),
                            revocations or pa.RevocationList(3, set()), seen or pa.SeenOps())

    def test_read_allowed(self):
        r = self.run_auth()
        self.assertTrue(r["allowed"])
        self.assertEqual(r["reason"], "autorizado")
        self.assertEqual(r["authority_effect"], "NONE")

    def test_copy_allowed_when_scope_has_copy(self):
        self.assertTrue(self.run_auth(req(action="copy"))["allowed"])

    def test_copy_denied_when_only_read(self):
        c = child(scope=["project:a:read"], parent_scope=["project:a:read", "project:a:copy"])
        r = self.run_auth(req(action="copy"), chain=[root(), c])
        self.assertFalse(r["allowed"])
        self.assertIn("escopo_insuficiente", r["reason"])

    def test_cross_scope_denied(self):
        r = self.run_auth(req(resource="project:b"))
        self.assertFalse(r["allowed"])
        self.assertIn("escopo_insuficiente", r["reason"])

    def test_revoked_leaf_denied(self):
        r = self.run_auth(revocations=pa.RevocationList(3, {"d-child"}))
        self.assertFalse(r["allowed"])
        self.assertEqual(r["reason"], "revogado")

    def test_revoked_parent_denied(self):
        r = self.run_auth(revocations=pa.RevocationList(3, {"d-root"}))
        self.assertFalse(r["allowed"])
        self.assertEqual(r["reason"], "revogado_na_cadeia")

    def test_stale_revocation_version_denied(self):
        r = self.run_auth(req(revocation_version=2))
        self.assertFalse(r["allowed"])
        self.assertEqual(r["reason"], "revocacao_desatualizada")

    def test_unknown_revocation_version_denied(self):
        r = self.run_auth(req(revocation_version=4))
        self.assertFalse(r["allowed"])
        self.assertEqual(r["reason"], "revocacao_desconhecida")

    def test_replay_denied(self):
        seen = pa.SeenOps()
        self.assertTrue(self.run_auth(seen=seen)["allowed"])
        r = self.run_auth(seen=seen)
        self.assertFalse(r["allowed"])
        self.assertEqual(r["reason"], "replay")

    def test_expired_grant_denied(self):
        r = self.run_auth(now=2000)
        self.assertFalse(r["allowed"])
        self.assertIn("grant_invalido:expirada", r["reason"])

    def test_invalid_signature_denied(self):
        c = child()
        c["audience"] = "agent:other"
        r = self.run_auth(chain=[root(), c])
        self.assertFalse(r["allowed"])
        self.assertIn("grant_invalido:assinatura_invalida", r["reason"])

    def test_invalid_action_denied(self):
        r = self.run_auth(req(action="delete"))
        self.assertFalse(r["allowed"])
        self.assertEqual(r["reason"], "action_invalida")

    def test_invalid_request_schema_denied(self):
        r = self.run_auth({"schema": "other"})
        self.assertFalse(r["allowed"])
        self.assertEqual(r["reason"], "request_schema_invalido")

    def test_audit_has_no_secret_material(self):
        r = self.run_auth()
        self.assertNotIn("signature", r)
        self.assertNotIn("secret", r)
        self.assertNotIn("issuer_key_id", r)

    def test_cli_allow_and_deny(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "chain.json").write_text(json.dumps([root(), child()]), encoding="utf-8")
            (td / "rev.json").write_text(json.dumps({"version": 3, "revoked": []}), encoding="utf-8")
            (td / "req.json").write_text(json.dumps(req()), encoding="utf-8")
            key = "k-core=core=" + KEY_CORE.hex()
            key2 = "k-proj=pga:project-a=" + KEY_PROJ.hex()
            cmd = [sys.executable, str(ROOT / "pga_authorization.py"), "--chain", str(td / "chain.json"),
                   "--request", str(td / "req.json"), "--revocations", str(td / "rev.json"),
                   "--trusted-key", key, "--trusted-key", key2, "--now", "1500"]
            ok = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(ok.returncode, 0)
            self.assertTrue(json.loads(ok.stdout)["allowed"])
            (td / "req.json").write_text(json.dumps(req(action="delete")), encoding="utf-8")
            bad = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(bad.returncode, 2)
            self.assertFalse(json.loads(bad.stdout)["allowed"])


if __name__ == "__main__":
    unittest.main()
