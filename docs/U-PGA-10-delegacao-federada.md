# U-PGA-10 — delegação federada e cadeia de confiança (PGA-N01)

**Status:** CANDIDATE / DEV
**Data:** 2026-12-06
**Autoridade:** nenhuma. O validador não emite grant e não amplia autoridade.

## Contrato

Um grant de delegação (`pga-delegation/1`) declara:

- `delegation_id` estável;
- `issuer`, `issuer_key_id` e `signature` que provam a posse da chave do emissor;
- `subject` (quem delega) e `audience` (quem recebe), distintos;
- `scope` explícito, sem wildcard;
- `root` verdadeiro apenas no início da cadeia;
- `parent_delegation_id` e `parent_scope` nos filhos; o escopo deve ser subconjunto do pai;
- `not_before`/`expires_at` em epoch; a janela do filho deve caber na do pai;
- `depth` inteiro, no máximo 3 (constante de política; não há flag para elevar).

A validação é pura e offline. A fonte canônica de emissão, revogação e admissão
permanece no PGA; o validador apenas verifica grants já emitidos.

## Autenticidade (limite explícito)

Nesta fase DEV a assinatura é **HMAC-SHA256 com chave compartilhada**. O mapa
`issuer_key_id -> (issuer, segredo)` liga a chave ao nome do emissor; uma chave
válida não pode assinar em nome de outro emissor. Isso prova posse da chave e
continuidade da cadeia, mas **não é uma PKI federada**. Produção deve substituir
o HMAC por assinatura assimétrica (Ed25519/ECDSA) mantendo os mesmos campos e
regras de cadeia. O HMAC não é aceito como homologação de federação aberta.

## Regras

1. Assinatura ausente, inválida, chave desconhecida ou emissor divergente da chave
   => rejeitado (`assinatura_*`, `issuer_key_id_*`, `emissor_nao_corresponde_a_chave`).
2. Fora da janela => `ainda_nao_valida` / `expirada`.
3. Escopo vazio, token inválido ou wildcard => rejeitado.
4. Escopo não contido em `parent_scope` => `ampliacao_de_autoridade`.
5. Cadeia: raiz marcada, `parent_delegation_id` contínuo, emissor do filho igual à
   audiência do pai, `depth` incrementado, escopo contido e janela contida.
6. `max_depth` é limitado a 3 e não pode ser elevado pelo chamador.
7. Audiência divergente, sujeito igual à audiência ou profundidade excessiva => rejeitado.
8. Toda saída carrega `authority_effect=NONE`.

## Testes

`py -3.14 -m unittest tests.test_pga_delegation -q`: **23/23 PASS**.

Casos cobertos: raiz válida, cadeia válida, emissor forjado, assinatura inválida,
assinatura ausente, chave desconhecida, expirado, ainda não válido, ampliação na
cadeia, wildcard, audiência errada, profundidade, tentativa de elevar `max_depth`,
raiz não marcada, raiz com depth != 0, pai divergente, emissor fora da cadeia,
janela fora do pai, `parent_delegation_id` malformado, `root` não booleano,
`max_depth` inválido, cadeia vazia e CLI inválida com exit 2.

## Fronteira

O PGA governa política e autoridade; não cria worker, scheduler, fila, lease, grant
implícito ou runtime. A emissão real de grants e a revogação continuam nos contratos
canônicos e exigem autoridade humana/PGA competente.

## Rollback

Reverter este contrato, o validador e os testes remove apenas a ferramenta DEV;
nenhum grant, runtime ou autoridade é alterado.
