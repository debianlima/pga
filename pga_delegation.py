#!/usr/bin/env python3
"""Validador puro de delegação federada PGA (PGA-N01).

Verifica autenticidade HMAC-SHA256 (DEV), janela, audiência, escopo, profundidade
e continuidade de uma cadeia de delegações. Não emite grant, não lê rede/banco e
não cria autoridade. Produção deve substituir a chave compartilhada por assinatura
assimétrica; o contrato e a limitação estão registrados no documento da unidade.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
from pathlib import Path
from typing import Any

SCHEMA = "pga-delegation/1"
MAX_DEPTH = 3
SCOPE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*(?::[a-z0-9][a-z0-9_.-]*){1,2}$")


class DelegationError(Exception):
    pass


def _read(path: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DelegationError(f"input_invalido:{path}:{exc}") from exc


def _canonical(grant: dict[str, Any]) -> bytes:
    body = {k: v for k, v in grant.items() if k != "signature"}
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def signature_hex(grant: dict[str, Any], secret: bytes) -> str:
    return hmac.new(secret, _canonical(grant), hashlib.sha256).hexdigest()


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


def _signature(grant: dict[str, Any], trusted_keys: dict[str, tuple[str, bytes]]) -> None:
    key_id = grant.get("issuer_key_id")
    if not isinstance(key_id, str) or not key_id.strip():
        raise DelegationError("issuer_key_id_ausente")
    entry = trusted_keys.get(key_id.strip())
    if entry is None:
        raise DelegationError("issuer_key_id_desconhecido")
    expected_issuer, secret = entry
    if grant["issuer"].strip() != expected_issuer:
        raise DelegationError("emissor_nao_corresponde_a_chave")
    provided = grant.get("signature")
    if not isinstance(provided, str) or not provided.strip():
        raise DelegationError("assinatura_ausente")
    expected = signature_hex(grant, secret)
    if not hmac.compare_digest(provided.strip().lower(), expected):
        raise DelegationError("assinatura_invalida")


def _validate_common(grant: dict[str, Any], trusted_keys: dict[str, tuple[str, bytes]], now: int,
                     max_depth: int) -> dict[str, Any]:
    if not isinstance(grant, dict) or grant.get("schema") != SCHEMA:
        raise DelegationError("grant_schema_invalido")
    for field in ("delegation_id", "issuer", "subject", "audience"):
        if not isinstance(grant.get(field), str) or not grant[field].strip():
            raise DelegationError(f"{field}_ausente")
    if not isinstance(max_depth, int) or isinstance(max_depth, bool) or max_depth > MAX_DEPTH or max_depth < 0:
        raise DelegationError("max_depth_invalido")
    if not isinstance(now, int) or isinstance(now, bool):
        raise DelegationError("now_invalido")
    issuer = grant["issuer"].strip()
    subject = grant["subject"].strip()
    target = grant["audience"].strip()
    if subject == target:
        raise DelegationError("subject_igual_audience")
    parent_id_raw = grant.get("parent_delegation_id", "")
    if not isinstance(parent_id_raw, str):
        raise DelegationError("parent_delegation_id_invalido")
    root_raw = grant.get("root", False)
    if not isinstance(root_raw, bool):
        raise DelegationError("root_invalido")
    not_before = grant.get("not_before")
    expires_at = grant.get("expires_at")
    for name, value in (("not_before", not_before), ("expires_at", expires_at)):
        if not isinstance(value, int) or isinstance(value, bool):
            raise DelegationError(f"{name}_invalido")
    assert isinstance(not_before, int) and not isinstance(not_before, bool)
    assert isinstance(expires_at, int) and not isinstance(expires_at, bool)
    not_before_i = not_before
    expires_at_i = expires_at
    if expires_at_i <= not_before_i:
        raise DelegationError("janela_invalida")
    if now < not_before_i:
        raise DelegationError("ainda_nao_valida")
    if now >= expires_at_i:
        raise DelegationError("expirada")
    depth = grant.get("depth", 0)
    if not isinstance(depth, int) or isinstance(depth, bool) or depth < 0:
        raise DelegationError("depth_invalido")
    if depth > max_depth:
        raise DelegationError("profundidade_excedida")
    scope = _scope(grant.get("scope"), "scope")
    parent_scope_raw = grant.get("parent_scope")
    if parent_scope_raw is not None:
        parent = _scope(parent_scope_raw, "parent_scope")
        amplified = sorted(set(scope) - set(parent))
        if amplified:
            raise DelegationError("ampliacao_de_autoridade:" + ",".join(amplified))
    _signature(grant, trusted_keys)
    return {
        "delegation_id": grant["delegation_id"].strip(),
        "issuer": issuer,
        "subject": subject,
        "audience": target,
        "scope": scope,
        "not_before": not_before_i,
        "expires_at": expires_at_i,
        "depth": depth,
        "root": root_raw,
        "parent_delegation_id": parent_id_raw.strip(),
    }


def verify(grant: dict[str, Any], trusted_keys: dict[str, tuple[str, bytes]], now: int,
           audience: str | None = None, max_depth: int = MAX_DEPTH) -> dict[str, Any]:
    info = _validate_common(grant, trusted_keys, now, max_depth)
    if info["parent_delegation_id"]:
        raise DelegationError("cadeia_requer_verify_chain")
    if not info["root"]:
        raise DelegationError("raiz_nao_marcada")
    if audience is not None and info["audience"] != audience:
        raise DelegationError("audiencia_divergente")
    return {
        "schema": "pga-delegation-result/1",
        "valid": True,
        "delegation_id": info["delegation_id"],
        "issuer": info["issuer"],
        "subject": info["subject"],
        "audience": info["audience"],
        "scope": info["scope"],
        "depth": info["depth"],
        "chain_length": 1,
        "authority_effect": "NONE",
    }


def verify_chain(chain: list[dict[str, Any]], trusted_keys: dict[str, tuple[str, bytes]], now: int,
                 audience: str | None = None, max_depth: int = MAX_DEPTH) -> dict[str, Any]:
    if not isinstance(chain, list) or not chain:
        raise DelegationError("cadeia_vazia")
    if not isinstance(max_depth, int) or isinstance(max_depth, bool) or max_depth > MAX_DEPTH or max_depth < 0:
        raise DelegationError("max_depth_invalido")
    if len(chain) > max_depth + 1:
        raise DelegationError("profundidade_excedida")
    infos = [_validate_common(grant, trusted_keys, now, max_depth) for grant in chain]
    first = infos[0]
    if not first["root"]:
        raise DelegationError("raiz_nao_marcada")
    if first["parent_delegation_id"]:
        raise DelegationError("raiz_com_parent")
    if first["depth"] != 0:
        raise DelegationError("raiz_com_depth")
    for parent, child in zip(infos, infos[1:]):
        if child["root"]:
            raise DelegationError("filho_marcado_raiz")
        if child["parent_delegation_id"] != parent["delegation_id"]:
            raise DelegationError("parent_delegation_id_divergente")
        if child["issuer"] != parent["audience"]:
            raise DelegationError("emissor_nao_e_delegado_do_pai")
        if child["depth"] != parent["depth"] + 1:
            raise DelegationError("depth_fora_da_cadeia")
        if not set(child["scope"]).issubset(set(parent["scope"])):
            raise DelegationError("ampliacao_de_autoridade_na_cadeia")
        if child["not_before"] < parent["not_before"] or child["expires_at"] > parent["expires_at"]:
            raise DelegationError("janela_fora_do_pai")
    leaf = infos[-1]
    if audience is not None and leaf["audience"] != audience:
        raise DelegationError("audiencia_divergente")
    return {
        "schema": "pga-delegation-result/1",
        "valid": True,
        "delegation_id": leaf["delegation_id"],
        "issuer": leaf["issuer"],
        "subject": leaf["subject"],
        "audience": leaf["audience"],
        "scope": leaf["scope"],
        "depth": leaf["depth"],
        "chain_length": len(infos),
        "authority_effect": "NONE",
    }


def _parse_key(spec: str) -> tuple[str, tuple[str, bytes]]:
    parts = spec.split("=", 2)
    if len(parts) != 3:
        raise DelegationError("trusted_key_formato_invalido")
    key_id, issuer, value = (p.strip() for p in parts)
    try:
        secret = bytes.fromhex(value)
    except ValueError as exc:
        raise DelegationError("trusted_key_hex_invalido") from exc
    if not key_id or not issuer or len(secret) < 16:
        raise DelegationError("trusted_key_invalido")
    return key_id, (issuer, secret)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verifica delegação federada PGA.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--grant")
    group.add_argument("--chain")
    parser.add_argument("--trusted-key", action="append", required=True,
                        help="KEY_ID=ISSUER=HEX (segredo HMAC; mínimo 16 bytes)")
    parser.add_argument("--now", type=int, required=True)
    parser.add_argument("--audience")
    args = parser.parse_args(argv)
    try:
        keys = dict(_parse_key(spec) for spec in args.trusted_key)
        if args.chain:
            result = verify_chain(_read(args.chain), keys, args.now, args.audience)
        else:
            result = verify(_read(args.grant), keys, args.now, args.audience)
    except DelegationError as exc:
        print(json.dumps({"schema": "pga-delegation-result/1", "valid": False,
                          "error": str(exc), "authority_effect": "NONE"},
                         ensure_ascii=False, indent=2, sort_keys=True))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
