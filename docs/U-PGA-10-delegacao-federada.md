# U-PGA-10 — delegação federada e cadeia de confiança (PGA-N01)

**Status:** CANDIDATE / DEV
**Data:** 2026-12-06
**Autoridade:** nenhuma. O validador não emite grant e não amplia autoridade.

## Contrato

Um grant de delegação (`pga-delegation/1`) declara:

- `delegation_id` estável;
- `issuer` confiável pela cadeia canônica;
- `subject` (quem delega) e `audience` (quem recebe), distintos;
- `scope` explícito, sem wildcard;
- `parent_scope` opcional; o escopo delegado deve ser subconjunto do escopo do pai;
- `not_before`/`expires_at` em epoch; janela válida;
- `depth` inteiro, limitado pela política (`max_depth` padrão 3).

A validação é pura e offline. A fonte canônica de emissão, assinatura, revogação e
admissão permanece no PGA; o validador apenas verifica um grant já emitido.

## Regras

1. Emissor fora da lista confiável => `issuer_nao_confiavel`.
2. Fora da janela => `ainda_nao_valida` / `expirada`.
3. Escopo vazio, token inválido ou wildcard => rejeitado.
4. Escopo não contido em `parent_scope` => `ampliacao_de_autoridade`.
5. Audiência divergente, sujeito igual à audiência ou profundidade excessiva => rejeitado.
6. Toda saída carrega `authority_effect=NONE`.

## Testes

`py -3.14 -m unittest tests.test_pga_delegation -q`: **12/12 PASS**.

Casos cobertos: grant válido, emissor falso, expirado, ainda não válido, ampliação de
escopo, wildcard, audiência errada, profundidade, escopo vazio, sujeito=audiência,
campos ausentes e CLI inválida com exit 2.

## Fronteira

O PGA governa política e autoridade; não cria worker, scheduler, fila, lease, grant
implícito ou runtime. A emissão real de grants e a revogação continuam nos contratos
canônicos e exigem autoridade humana/PGA competente.

## Rollback

Reverter este contrato, o validador e os testes remove apenas a ferramenta DEV;
nenhum grant, runtime ou autoridade é alterado.
