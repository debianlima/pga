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

KEY_CORE = bytes.fromhex("11" * 32)
KEY_PROJ = bytes.fromhex("22" * 32)
KEY_OTHER = bytes.fromhex("33" * 32)
KEYS = {"k-core": ("core", KEY_CORE), "k-proj": ("pga:project-a", KEY_PROJ),
        "k-other": ("pga:other", KEY_OTHER)}


def sign(grant, key_id, secret):
    grant.setdefault("issuer_key_id", key_id)
    grant["signature"] = pd.signature_hex(grant, secret)
    return grant


def root(**over):
    base = {
        "schema": "pga-delegation/1",
        "delegation_id": "d-root",
        "issuer": "core",
        "issuer_key_id": "k-core",
        "subject": "pga:root",
        "audience": "pga:project-a",
        "scope": ["project:a:read", "task:a:execute", "project:b:read"],
        "not_before": 1000,
        "expires_at": 2000,
        "depth": 0,
        "root": True,
    }
    base.update(over)
    return sign(base, "k-core", KEY_CORE)


def child(**over):
    base = {
        "schema": "pga-delegation/1",
        "delegation_id": "d-child",
        "issuer": "pga:project-a",
        "issuer_key_id": "k-proj",
        "subject": "pga:project-a",
        "audience": "agent:worker-1",
        "scope": ["project:a:read", "task:a:execute"],
        "parent_scope": ["project:a:read", "task:a:execute", "project:b:read"],
        "parent_delegation_id": "d-root",
        "not_before": 1100,
        "expires_at": 1900,
        "depth": 1,
        "root": False,
    }
    base.update(over)
    return sign(base, "k-proj", KEY_PROJ)


class DelegationTests(unittest.TestCase):
    def test_valid_root(self):
        r = pd.verify(root(), KEYS, 1500, "pga:project-a")
        self.assertTrue(r["valid"])
        self.assertEqual(r["chain_length"], 1)
        self.assertEqual(r["authority_effect"], "NONE")

    def test_valid_chain(self):
        r = pd.verify_chain([root(), child()], KEYS, 1500, "agent:worker-1")
        self.assertTrue(r["valid"])
        self.assertEqual(r["chain_length"], 2)
        self.assertEqual(r["scope"], ["project:a:read", "task:a:execute"])

    def test_forged_issuer_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(root(issuer="rogue"), KEYS, 1500)
        self.assertIn("emissor_nao_corresponde_a_chave", str(ctx.exception))

    def test_bad_signature_is_rejected(self):
        g = root()
        g["audience"] = "agent:other"
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(g, KEYS, 1500)
        self.assertIn("assinatura_invalida", str(ctx.exception))

    def test_missing_signature_is_rejected(self):
        g = root()
        del g["signature"]
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(g, KEYS, 1500)
        self.assertIn("assinatura_ausente", str(ctx.exception))

    def test_unknown_key_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(root(issuer_key_id="k-unknown"), KEYS, 1500)
        self.assertIn("issuer_key_id_desconhecido", str(ctx.exception))

    def test_expired_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(root(), KEYS, 2000)
        self.assertIn("expirada", str(ctx.exception))

    def test_not_yet_valid_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(root(), KEYS, 999)
        self.assertIn("ainda_nao_valida", str(ctx.exception))

    def test_scope_amplification_in_chain_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify_chain([root(), child(scope=["project:a:read", "project:c:read"],
                                             parent_scope=["project:a:read", "project:c:read"])], KEYS, 1500)
        self.assertIn("ampliacao_de_autoridade_na_cadeia", str(ctx.exception))

    def test_wildcard_scope_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(root(scope=["project:a:*"]), KEYS, 1500)
        self.assertIn("scope_token_invalido", str(ctx.exception))

    def test_wrong_audience_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(root(), KEYS, 1500, "agent:other")
        self.assertIn("audiencia_divergente", str(ctx.exception))

    def test_depth_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(root(depth=4), KEYS, 1500)
        self.assertIn("profundidade_excedida", str(ctx.exception))

    def test_max_depth_cannot_be_raised(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(root(), KEYS, 1500, max_depth=4)
        self.assertIn("max_depth_invalido", str(ctx.exception))

    def test_single_grant_requires_root(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(child(parent_delegation_id=""), KEYS, 1500)
        self.assertIn("raiz_nao_marcada", str(ctx.exception))

    def test_chain_parent_mismatch_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify_chain([root(), child(parent_delegation_id="d-other")], KEYS, 1500)
        self.assertIn("parent_delegation_id_divergente", str(ctx.exception))

    def test_chain_issuer_must_be_parent_audience(self):
        g = child(issuer="pga:other")
        g["issuer_key_id"] = "k-other"
        g["signature"] = pd.signature_hex(g, KEY_OTHER)
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify_chain([root(), g], KEYS, 1500)
        self.assertIn("emissor_nao_e_delegado_do_pai", str(ctx.exception))

    def test_chain_window_must_fit_parent(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify_chain([root(), child(expires_at=2500)], KEYS, 1500)
        self.assertIn("janela_fora_do_pai", str(ctx.exception))

    def test_root_depth_must_be_zero(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify_chain([root(depth=1), child(depth=2)], KEYS, 1500)
        self.assertIn("raiz_com_depth", str(ctx.exception))

    def test_malformed_parent_id_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(child(parent_delegation_id=123), KEYS, 1500)
        self.assertIn("parent_delegation_id_invalido", str(ctx.exception))

    def test_root_must_be_boolean(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify(root(root="yes"), KEYS, 1500)
        self.assertIn("root_invalido", str(ctx.exception))

    def test_max_depth_type_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify_chain([root()], KEYS, 1500, max_depth="3")  # type: ignore[arg-type]
        self.assertIn("max_depth_invalido", str(ctx.exception))

    def test_empty_chain_is_rejected(self):
        with self.assertRaises(pd.DelegationError) as ctx:
            pd.verify_chain([], KEYS, 1500)
        self.assertIn("cadeia_vazia", str(ctx.exception))

    def test_cli_invalid_returns_2(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "grant.json"
            p.write_text(json.dumps(root(issuer="rogue")), encoding="utf-8")
            key = "k-core=core=" + KEY_CORE.hex()
            proc = subprocess.run([sys.executable, str(ROOT / "pga_delegation.py"),
                                   "--grant", str(p), "--trusted-key", key, "--now", "1500"],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("emissor_nao_corresponde_a_chave", proc.stdout)


if __name__ == "__main__":
    unittest.main()
