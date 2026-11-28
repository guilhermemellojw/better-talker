# BETA-TRUST/P10.2 — elegibilidade de parcial cancelada

**Baseline:** PR #92 @ `d993e49bf596d59e2b1b3db0b53e869c63812159`; parecer D/P9.2 `7242747256` (GAP-P86-1).
**Escopo:** apenas o gap; nenhuma alteração em androidTest de D, MainActivity, versão, assinatura ou funcionalidade nova.

## Causa
`persistCancelledTurn` marcava `rejected=true` somente quando o gate recusava a parcial. Uma parcial **fundamentada** cancelada permanecia elegível para `eligibleCopyText`, `eligibleCardCopyText` e `insertEligibleTextIntoScope`. `lastCopilotText()` ignorava `cancelled=1` e o comando “insira isso” podia inserir a parcial ou, silenciosamente, uma resposta anterior.

## Correção
- Helpers puros: `Map<String,String>.isCancelledTurn()` e `DeliveryProvenance.usableForFinalUse(payload)` — cobre `cancelled=1`, `partial=1`, `rejected=true`, hash do texto e nota/escopo/alvo.
- `persistCancelledTurn` passa a gravar `rejected=true` para **toda** parcial cancelada.
- Cache `messagePayloads` hidratado do payload persistido: registros legados com `rejected=false` também falham fechado, sem depender de nova gravação.
- Cópia, inserção, histórico, card, revisão (`deliveryProvenanceFor`/`launchPointRewrite`) e continuação usam o vínculo utilizável; mensagem cancelada não é fonte.
- `lastCopilotText()` expõe `cancelled`; o comando interrompe com aviso e **não** procura uma resposta anterior como fallback. Recorte usa `insertEligibleSnippetIntoScope` com o vínculo da mensagem original.

## Verificação
- `CancelledEligibilityTest`: **6/6** — cancelada fundamentada, cancelada rejeitada, legada (`rejected=false`), flag `partial`, resposta válida preservada e hash divergente.
- Suíte JVM integral: **4708 testes, 0 falhas, 0 erros, 0 skipped** (472 suítes) — 4702 anteriores preservados + 6 novos.

## Limitações
Sem ADB/dispositivo; testes são host-only/puros. Retry legítimo, consentimento, proveniência e CAS permanecem intactos. Não autocertificando; aguardando D.
