# BETA-TRUST/P26 — source fidelity (DEBUG FIRST)

**Baseline homologada:** `6748073cfb8f7b0edac1dd16e05c623521a0b2d0`  
**Evidências:** `beta-release-p24/P24.2-HANDOFF-TO-C.md`  
**Provider:** fake, zero chamadas pagas. Sem troca de modelo.

## Diagnóstico

1. **Caso 2 — João 17:17 / Despertai! 12/08**
   - `João 17:17` existe na TNM/nota, mas está **fora do escopo do ponto**; o gate o tratava como apoio autorizado via `extraAuthorizedRefs` (dossiê), sem distinção.
   - `Despertai! 12/08` existe no S-34 (`g 12/08 p. 7`), mas sem texto local. `PUB_RE` só reconhece códigos (`g 12/08`), não o nome por extenso; a referência pendente passava batido.
2. **Caso 3 — Romanos 5:12 / card**
   - `Romanos 5:12` não estava na lista autorizada do ponto e foi sinalizado `invented=1`, mas a limpeza atingia **somente o texto dentro de `<texto-do-card>`**; a prosa permaneceu visível.
   - A atribuição «com base em Despertai! de 12/08, que...» não era detectada como ativação indevida de fonte pendente.

## Correção mínima

- `OratoryFidelityCheck.Report` passa a distinguir:
  - `inventedReferences` (sem apoio), `leakedReferences`, `unsupportedNumbers` — **bloqueantes**;
  - `outOfScopeReferences` (existe na nota/TNM, fora do ponto) — informado e bloqueante **quando há atribuição**;
  - `pendingSourceReferences` (S-34 sem conteúdo local) — menção bibliográfica permitida;
  - `unsupportedAttributions` — afirmação atribuída a pendente/fora de escopo — **bloqueante**.
- Detecta nome por extenso (`Despertai! de 12/08`) e códigos do S-34 sem texto.
- `cleanOratoryResponse()` limpa **resposta inteira** (prosa antes/depois + card), preservando marcas do card e a parte pedagógica válida.
- `applyCard`/cópia/inserção continuam usando o corpus verificado; texto que falha na verificação não é autorizado.
- Log `oratória-card` agora inclui os rótulos (`invented=[...]`, `outOfScope=[...]`, `pending=[...]`, `attributed=[...]`), eliminando a ambiguidade de D.

## Artefatos de codificação do prompt

Teste focal com a string `%` de D confirma que `OratoryGeneration.buildCardPrompt()` **não introduz** `%20` nem transforma o pedido: o padrão vem de upstream/log, não do app. Nenhuma normalização produtiva foi adicionada (evitando corromper `%` legítimos).

## Verificação

- Fail-first: 2 testes falharam antes da correção (compile/asserts) e passaram depois.
- `P26SourceFidelityTest` 3/3; `OratoryFidelityTest` 19/19; `OratoryFidelityCanonicalTest` 3/3; `OratoryFidelityCleanupTest` 5/5.
- Suíte JVM completa: **4743 testes, 0 falhas, 0 erros, 3 skipped** (ambientais).
- Sem verifier enfraquecido: referência inventada/vazada/número sem apoio e atribuição indevida continuam bloqueantes.

## Restrições

Sem chamada paga, troca de modelo, conhecimento bíblico externo, assinatura release, bump, merge, tag ou publicação. beta.4 e debug homologado preservados.
