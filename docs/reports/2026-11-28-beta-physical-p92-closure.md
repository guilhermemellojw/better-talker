# BETA-PHYSICAL/P9.2 — fechamento de preparação e handoff

**Data:** 28/11/2026
**Branch:** `test/beta-physical-p91-provider-instrumentation` (PR Draft #91)
**Base:** PR #90 `a016cdfd438705f28bc455e0239d9f6e7f6d1e01`
**Main de referência:** `de3f8f48179aaf501304bc8a7b3ad6490ed095ca` (PR #86)
**HEAD de testes:** `35d12305986b2b8e7038d95a757a106359c5f1ed`
**HEAD documental:** topo do PR #91 (o commit deste relatório) — ver `head.sha` no PR
**Auditoria de A:** `docs/reports/2026-11-28-beta-provider-a-audit.md`
**Matriz:** `docs/reports/2026-11-28-beta-physical-p92-matrix.md`
**Roteiros:** `2026-11-28-beta-physical-p86-script.md`, `2026-11-28-beta-physical-p88-script.md`

**Sem ADB, instalação, connectedAndroidTest, dados reais, merge, versão, assinatura, release ou LLM pago. Sem PASS físico.**

## 1. Auditoria independente de A (PR #90)

**PASS** na equivalência produtiva, ausência de fake no APK e não-relaxação de TRUST/TNM/proveniência/CAS.

- `DefaultProviderSource` delega exatamente a `ProviderFactory` (`resolveRemote`, `createFor`, `useRemoteRoute`).
- **44/44** call sites migrados: 41 em `CopilotViewModel` + 3 em `GlobalAssistantViewModel`; zero resíduos nesses ViewModels.
- Diff: 44 linhas `ProviderFactory.` removidas / 44 `providerSource.` adicionadas; condições de rota e argumentos preservados.
- Nenhum fake, flag, BuildConfig ou preferência no `src/main`; `FakeProviderSource` só em `src/test`/`androidTest`.
- `ProviderFactory.kt`, `DeepSeekProvider`, `DeliveryProvenance`, `ContentEligibilityGate`, `SourceFidelityGate`, TNM/jw.org, CAS e build não foram alterados pelo PR #90.
- **OBS-1 (não bloqueante):** `MainActivity` mantém 6 chamadas diretas ao factory para montar `SectionGenerator` do editor; comportamento produtivo igual, mas fora do seam de fake.
- **OBS-2 (intencional):** `ModelViewModel` instancia `DeepSeekProvider` diretamente para testar a chave do usuário.

## 2. P9.1 — evidências fechadas

| Item | Implementação no teste |
|---|---|
| Aviso terminal da continuação concorrente | 3 testes aguardam a mensagem “A mensagem mudou durante a geração; continuação não aplicada.” persistida no fio |
| Terminal da geração corrente | teste exige `ChatRunState.Generating` antes de liberar a barreira e `Success`/`Cancelled` do turno corrente |
| Parcial cancelada inelegível | teste exige `eligibleCopyText == ""`, histórico com placeholder e `insertEligibleTextIntoScope` sem `insertReq`; **a produção atual falha (GAP-P86-1)** |

### GAP-P86-1 — bloqueante de P8-6

A produção atual (`persistCancelledTurn`) só marca `rejected=true` quando o gate do parcial nega. Um parcial fundamentado permanece autorizado por `eligibleCopyText`/`insertEligibleTextIntoScope`; `lastCopilotText()` (“insira isso”) não ignora `cancelled=1`. A UI `PersistedCancelledItem` esconde copiar/inserir e o histórico via `readableChatTurn` falha fechado, mas o comando pode inserir.

Probe host P9.2 (`p92-cancelled-partial-probe.log`): **1/1 PASS** provou que `forCancelledPartial` aceita parcial sem citação, a proveniência fica `rejected=false` e `forResponseCopy` aceita o texto. O defeito é de produção.

**Recomendação a A:** `rejected=true` para todo parcial cancelado (ou checar `cancelled=1` nas rotas de elegibilidade/última resposta). **P8-4/P8-6 não podem PASS enquanto aberto.** Até a correção, P8-5 deve ser executado por método (AI-09), não pela classe inteira; o teste de cancelamento é o que falha.

## 3. Testes preparados

| Classe | Executáveis | Cobertura |
|---|---:|---|
| `PhysicalCasRoomTest` | 8 | CAS real, dois escritores (1×`1`, 1×`0`), payload/proveniência do vencedor, edição/exclusão/desativação/invalidação/reabertura |
| `PhysicalViewModelRestartTest` | 5 | Room/arquivo, recriação, cópia/inserção, rejeitado, cache×banco, restart |
| `PhysicalProviderTest` | 9 | AI-09 end-to-end/referente, gate antes do provider, histórico, cancelamento após parcial, conteúdo sem fundamento, continuação concorrente |
| `PhysicalCardApplyTest` | 2 | APPEND no alvo correto; REPLACE bloqueado/STALE após edição concorrente |
| **Total executável** | **24** | Room real em arquivo + provider fake único |
| `PhysicalUiSeedTest` | 1 opt-in | Seed de cards/mensagens/mapas do Palco para P8-6/P8-8; só com `-e p8Seed 1` |

Sem sleeps fixos; esperas por `messages`/`runState`/DB/`CompletableDeferred`. O seed não habilita fake no APK público.

## 4. Compilação e testes host

| Item | Resultado |
|---|---|
| `assemblePublicAppDebugAndroidTest` | **BUILD SUCCESSFUL** |
| `assembleSyncBetaDebugAndroidTest` | **BUILD SUCCESSFUL** |
| APK androidTest publicApp SHA-256 | `4761856cd0f49553e63eb2a3687262e8413e3ab82642e6f02d85947894b379f1` |
| APK androidTest syncBeta SHA-256 | `ffccd0b59399f786174f6efd0e35f752a454cf3c1ef9de6207627b2f7050bb18` |
| `ProviderSourceTest` (host) | **5/5**, 0 falhas/erros/skipped |
| Probe GAP-P86-1 (host, temporária) | **1/1 PASS** (comportamento atual); arquivo removido após a prova |
| CI PR #91 | **5 checks PASS** — `build-apk` ×2 (com `Compile androidTest` publicApp/syncBeta), `coord-python` ×2, `propose`; `Cross-UID` skip por design; `mergeable=clean` |

Logs: `audit-evidence/p92-assemble-both-final.log`, `p92-provider-source-unit.log`, `p92-cancelled-partial-probe.log`, `p92-pr91-checks.txt`.

**Compilação/host/CI não é PASS físico.**

## 5. Roteiros P8-6/P8-8

- **P8-6:** card válido, cópia elegível, bloqueio de rejeitado, APPEND no alvo, REPLACE com consentimento, cancelamento do consentimento, alvo concorrente/STALE, cancelamento durante streaming (com GAP-P86-1), recriação de UI, acessibilidade, crash/ANR.
- **P8-8:** J05 João 17:17 com TNM local; F8 sem TNM com recusa segura e zero chamadas; Palco com mapa pré-semeado (sem geração paga), navegação, apresentação, retorno, acessibilidade e estabilidade.
- Seed opt-in documentado; perfil descartável/backup obrigatório.

## 6. Dependências e handoff

| Dono | Pendência |
|---|---|
| **A** | Corrigir GAP-P86-1; decidir se OBS-1 (`MainActivity`/`SectionGenerator`) precisa de seam para testes de editor |
| **C** | Revisão independente dos testes/fixtures; APK assinado do SHA combinado; hash/cert/versão/ABI; update/rollback; seed/DB de homologação se o APK não for instrumentável |
| **A34** | Autorização física, instalação, `connectedAndroidTest` por classe, backup/restauração, execução dos roteiros |
| **P8-7** | C/dispositivo: update preservando dados |
| **Orçamento** | 0 chamadas pagas; smoke real exige autorização separada |

**GO host P8 mantido; distribuição NO-GO. Nenhum PASS físico P8-6/P8-8/P9/P9.2 é declarado.**
