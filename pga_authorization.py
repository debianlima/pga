#!/usr/bin/env python3
"""Autorização e revogação no fornecedor — DEV (PGA-N02).

Verifica o grant no momento de cada operação, aplica revogação versionada,
nega replay e separa leitura, cópia e invocação. Não emite grant, não fala com
fornecedor real e não cria autoridade. Usa o validador PGA-N01 como dependência.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from pga_delegation import DelegationError, verify_chain

SCHEMA = "pga-authorization/1"
ACTIONS = ("read", "copy", "invoke")


class AuthorizationError(Exception):
    pass


class RevocationList:
    """Lista versionada; `version` menor que a do pedido é rejeitada."""

    def __init__(self, version: int, revoked_ids: set[str]) -> None:
        if not isinstance(version, int) or isinstance(version, bool) or version < 0:
            raise AuthorizationError("revocation_version_invalida")
        if not isinstance(revoked_ids, set) or any(not isinstance(x, str) for x in revoked_ids):
            raise AuthorizationError("revocation_ids_invalidos")
        self.version = version
        self.revoked_ids = set(revoked_ids)

    @classmethod
    def from_dict(cls, value: Any) -> "RevocationList":
        if not isinstance(value, dict):
            raise AuthorizationError("revocation_doc_invalido")
        revoked = value.get("revoked", [])
        if not isinstance(revoked, list) or any(not isinstance(x, str) for x in revoked):
            raise AuthorizationError("revocation_ids_invalidos")
        return cls(value.get("version"), set(revoked))


class SeenOps:
    """Cache em memória de op_id; reinício limpa o cache (limite DEV)."""

    def __init__(self) -> None:
        self._seen: set[str] = set()

    def check_and_record(self, op_id: str) -> None:
        if op_id in self._seen:
            raise AuthorizationError("replay")
        self._seen.add(op_id)


def _request(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        raise AuthorizationError("request_schema_invalido")
    for field in ("op_id", "requester", "resource"):
        if not isinstance(value.get(field), str) or not value[field].strip():
            raise AuthorizationError(f"{field}_ausente")
    if value.get("action") not in ACTIONS:
        raise AuthorizationError("action_invalida")
    version = value.get("revocation_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 0:
        raise AuthorizationError("revocation_version_invalida")
    return {
        "op_id": value["op_id"].strip(),
        "requester": value["requester"].strip(),
        "resource": value["resource"].strip(),
        "action": value["action"],
        "revocation_version": version,
    }


def _result(allowed: bool, reason: str, **extra: Any) -> dict[str, Any]:
    out = {
        "schema": "pga-authorization-result/1",
        "allowed": allowed,
        "reason": reason,
        "authority_effect": "NONE",
    }
    out.update(extra)
    return out


def authorize(chain: list[dict[str, Any]], trusted_keys: dict[str, tuple[str, bytes]],
              now: int, request: Any, revocations: RevocationList,
              seen_ops: SeenOps) -> dict[str, Any]:
    try:
        req = _request(request)
    except AuthorizationError as exc:
        return _result(False, str(exc))
    try:
        leaf = verify_chain(chain, trusted_keys, now, audience=req["requester"])
    except DelegationError as exc:
        return _result(False, f"grant_invalido:{exc}")
    required = f'{req["resource"]}:{req["action"]}'
    if required not in leaf["scope"]:
        return _result(False, "escopo_insuficiente:" + required,
                       op_id=req["op_id"], grant_id=leaf["delegation_id"])
    if req["revocation_version"] != revocations.version:
        reason = ("revocacao_desatualizada" if req["revocation_version"] < revocations.version
                  else "revocacao_desconhecida")
        return _result(False, reason, op_id=req["op_id"], grant_id=leaf["delegation_id"])
    chain_ids = [g.get("delegation_id") for g in chain if isinstance(g, dict)]
    revoked = [x for x in chain_ids if x in revocations.revoked_ids]
    if revoked:
        reason = "revogado" if leaf["delegation_id"] in revoked else "revogado_na_cadeia"
        return _result(False, reason, op_id=req["op_id"], grant_id=leaf["delegation_id"])
    try:
        seen_ops.check_and_record(req["op_id"])
    except AuthorizationError as exc:
        return _result(False, str(exc), op_id=req["op_id"], grant_id=leaf["delegation_id"])
    return _result(True, "autorizado", op_id=req["op_id"],
                   grant_id=leaf["delegation_id"], issuer=leaf["issuer"],
                   requester=req["requester"], resource=req["resource"],
                   action=req["action"], scope=leaf["scope"],
                   revocation_version=revocations.version)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Autoriza operação contra grant e revogação.")
    parser.add_argument("--chain", required=True)
    parser.add_argument("--request", required=True)
    parser.add_argument("--revocations", required=True)
    parser.add_argument("--trusted-key", action="append", required=True,
                        help="KEY_ID=ISSUER=HEX")
    parser.add_argument("--now", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        from pga_delegation import _parse_key
        keys = dict(_parse_key(spec) for spec in args.trusted_key)
        chain = json.loads(Path(args.chain).read_text(encoding="utf-8"))
        request = json.loads(Path(args.request).read_text(encoding="utf-8"))
        revocations = RevocationList.from_dict(json.loads(Path(args.revocations).read_text(encoding="utf-8")))
        result = authorize(chain, keys, args.now, request, revocations, SeenOps())
    except (OSError, json.JSONDecodeError, AuthorizationError) as exc:
        print(json.dumps(_result(False, f"input_invalido:{exc}"), ensure_ascii=False, sort_keys=True))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["allowed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
