# U-PGA-11 — autorização no fornecedor e revogação (PGA-N02)

**Status:** CANDIDATE / DEV
**Data:** 2026-12-06
**Dependências:** PGA-N01 (`pga_delegation.py`), SEC-N01 (auditoria DEV).
**Autoridade:** nenhuma. O módulo não emite grant, não reserva e não altera o fornecedor.

## Contrato

Uma requisição (`pga-authorization/1`) declara:

- `op_id` estável para idempotência/replay;
- `requester` (audiência do grant folha);
- `resource` e `action` (`read`, `copy` ou `invoke`);
- `revocation_version` conhecida pelo chamador.

O módulo verifica a cadeia PGA-N01, aplica a revogação versionada, nega replay e
confirma o escopo exato no momento de cada operação. `read`, `copy` e `invoke` são
separados: `read` não autoriza cópia nem invocação.

## Regras

1. Grant inválido, expirado, assinatura inválida ou audiência divergente => nega
   (`grant_invalido:*`).
2. Escopo ausente ou recurso cruzado => `escopo_insuficiente`.
3. ID revogado na folha => `revogado`; ID revogado em ancestral => `revogado_na_cadeia`.
4. `revocation_version` menor que a lista => `revocacao_desatualizada`; maior =>
   `revocacao_desconhecida`.
5. `op_id` repetido => `replay`.
6. Ação fora de `read|copy|invoke` ou requisição malformada => nega.
7. A auditoria devolve IDs, escopo, ação e razão; nunca assinatura, chave ou segredo.
8. Toda saída carrega `authority_effect=NONE`.

## Online, offline e rejoin

A lista de revogação é versionada. Um participante offline só pode rejoin quando
apresenta versão igual à corrente; versão antiga é negada. Tombstones são
representados pelos IDs revogados; a lista não é apagada por reinício. O cache de
`op_id` é em memória e reinicia com o processo — limite DEV declarado; produção
exige store durável.

## Testes

`py -3.14 -m unittest tests.test_pga_authorization -q`: **15/15 PASS**.

Cobrem: read/copy permitidos, cópia sem escopo negada, cross-scope, revogação da
folha e do pai, versão antiga/desconhecida, replay, grant expirado, assinatura
inválida, ação inválida, schema inválido, ausência de segredo na auditoria e CLI
com exit 0/2.

## Limites

- HMAC compartilhado do PGA-N01 continua sendo DEV; produção exige assinatura
  assimétrica.
- Não há integração com fornecedor real, cópia física, tombstone persistente ou
  store de replay durável.
- Não altera grants, política, runtime ou autoridade.

## Rollback

Reverter este contrato, o módulo e os testes remove a ferramenta DEV; nenhum
grant, revogação real, fornecedor ou runtime é alterado.
