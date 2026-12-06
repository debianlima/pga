#!/usr/bin/env python3
"""Validador puro de delegação federada PGA (PGA-N01).

Recebe um grant de delegação já emitido pela autoridade canônica e verifica
emissor confiável, audiência, validade, escopo e ausência de ampliação.
Não emite grant, não lê rede/banco/credenciais e não cria autoridade.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCHEMA = "pga-delegation/1"
SCOPE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*(?::[a-z0-9][a-z0-9_.-]*){1,2}$")


class DelegationError(Exception):
    pass


def _read(path: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DelegationError(f"input_invalido:{path}:{exc}") from exc


def _scope(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not value or any(not isinstance(x, str) for x in value):
        raise DelegationError(f"{field}_invalido")
    out = []
    for item in value:
        token = item.strip()
        if "*" in token or not SCOPE_RE.match(token):
            raise DelegationError(f"{field}_token_invalido:{item}")
        if token not in out:
            out.append(token)
    return out


def verify(grant: dict[str, Any], trusted_issuers: set[str], now: int,
           audience: str | None = None, max_depth: int = 3) -> dict[str, Any]:
    if not isinstance(grant, dict) or grant.get("schema") != SCHEMA:
        raise DelegationError("grant_schema_invalido")
    for field in ("delegation_id", "issuer", "subject", "audience"):
        if not isinstance(grant.get(field), str) or not grant[field].strip():
            raise DelegationError(f"{field}_ausente")
    issuer = grant["issuer"].strip()
    subject = grant["subject"].strip()
    target = grant["audience"].strip()
    if issuer not in trusted_issuers:
        raise DelegationError("issuer_nao_confiavel")
    if not isinstance(now, int) or isinstance(now, bool):
        raise DelegationError("now_invalido")
    if audience is not None and target != audience:
        raise DelegationError("audiencia_divergente")
    not_before = grant.get("not_before")
    expires_at = grant.get("expires_at")
    for name, value in (("not_before", not_before), ("expires_at", expires_at)):
        if not isinstance(value, int) or isinstance(value, bool):
            raise DelegationError(f"{name}_invalido")
    not_before_i = int(not_before)
    expires_at_i = int(expires_at)
    if expires_at_i <= not_before_i:
        raise DelegationError("janela_invalida")
    if now < not_before_i:
        raise DelegationError("ainda_nao_valida")
    if now >= expires_at_i:
        raise DelegationError("expirada")
    scope = _scope(grant.get("scope"), "scope")
    parent_scope_raw = grant.get("parent_scope")
    if parent_scope_raw is not None:
        parent = _scope(parent_scope_raw, "parent_scope")
        amplified = sorted(set(scope) - set(parent))
        if amplified:
            raise DelegationError("ampliacao_de_autoridade:" + ",".join(amplified))
    depth = grant.get("depth", 0)
    if not isinstance(depth, int) or isinstance(depth, bool) or depth < 0:
        raise DelegationError("depth_invalido")
    if depth > max_depth:
        raise DelegationError("profundidade_excedida")
    if subject == target:
        raise DelegationError("subject_igual_audience")
    return {
        "schema": "pga-delegation-result/1",
        "valid": True,
        "delegation_id": grant["delegation_id"].strip(),
        "issuer": issuer,
        "subject": subject,
        "audience": target,
        "scope": scope,
        "depth": depth,
        "authority_effect": "NONE",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verifica delegação federada PGA.")
    parser.add_argument("--grant", required=True)
    parser.add_argument("--trusted-issuer", action="append", required=True)
    parser.add_argument("--now", type=int, required=True)
    parser.add_argument("--audience")
    parser.add_argument("--max-depth", type=int, default=3)
    args = parser.parse_args(argv)
    try:
        result = verify(_read(args.grant), set(args.trusted_issuer), args.now,
                        args.audience, args.max_depth)
    except DelegationError as exc:
        print(json.dumps({"schema": "pga-delegation-result/1", "valid": False,
                          "error": str(exc), "authority_effect": "NONE"},
                         ensure_ascii=False, indent=2, sort_keys=True))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
