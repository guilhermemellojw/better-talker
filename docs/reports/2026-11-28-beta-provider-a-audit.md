# BETA-TESTABILITY/P10 — parecer independente do código produtivo (P9.2)

**Autor:** Agente D (revisão independente solicitada; não é autocertificação dos testes de D)
**Data:** 28/11/2026
**PR auditado:** #90 — `feat/beta-testability-provider-injection`
**Head:** `a016cdfd438705f28bc455e0239d9f6e7f6d1e01`
**Base:** `de3f8f48179aaf501304bc8a7b3ad6490ed095ca` (main com PR #86)
**Worktree:** `/home/guilherme/btwork/qa-b2/bt-p91-integration` (PR #91 empilhado)
**Método:** diff `de3f8f48..a016cdfd`, contagem de call sites, leitura de contrato/defaults, busca de fake no source set de produção. Sem build, ADB, instalação ou chamada de rede.

## Veredito

**PASS na equivalência produtiva, na ausência de fake habilitável e na não-relaxação de TRUST/TNM/proveniência/CAS.**

Ressalvas não bloqueantes de produção:
- **OBS-1 (testabilidade):** `MainActivity` mantém 6 chamadas diretas a `ProviderFactory` fora do seam. O comportamento produtivo é o mesmo, mas o gerador do editor (`SectionGenerator`) não é interceptável pelo fake de `CopilotViewModel`.
- **OBS-2 (intencional):** `ModelViewModel` instancia `DeepSeekProvider` diretamente para testar a chave do usuário. É uma ação explícita de “testar conexão”, não a rota de chat.

Nenhum achado de relaxamento de fonte, citação, proveniência, CAS ou rotas sem chave.

## 1. Escopo real do PR #90

Arquivos alterados:

| Arquivo | Natureza |
|---|---|
| `data/llm/ProviderSource.kt` | novo contrato + `DefaultProviderSource` |
| `ui/copilot/CopilotViewModel.kt` | 41 call sites trocados + parâmetro default |
| `ui/assistant/GlobalAssistantViewModel.kt` | 3 call sites trocados + parâmetro default |
| `src/test/.../ProviderSourceTest.kt` | fake somente no source set de teste |
| `docs/reports/2026-11-28-beta-testability-provider-injection.md` | documentação |

Não há alteração em `ProviderFactory.kt`, `DeepSeekProvider`, `AppDatabase`/`ChatDao`, `DeliveryProvenance`, `ContentEligibilityGate`, `SourceFidelityGate`, TNM/jw.org, CAS ou build.

## 2. Equivalência do contrato padrão

`DefaultProviderSource` (linhas 31–45 de `ProviderSource.kt`) delega exatamente:

| Método | Delegação | Equivalência |
|---|---|---|
| `resolveRemote(settings, context)` | `ProviderFactory.resolveRemote(settings, context)` | idêntica |
| `createFor(config, context, effort)` | `ProviderFactory.createFor(config, effort)` | idêntica à sobrecarga com `context`, que ignora o contexto e chama a sobrecarga sem contexto |
| `useRemoteRoute(config)` | `ProviderFactory.useRemoteRoute(config)` | idêntica (chave em branco → rota local) |

O default de `effort` em `ProviderSource.createFor` é `DeepSeekProvider.REASONING_EFFORT`, o mesmo de `ProviderFactory.createFor`. Não há mudança de modelo, chave, rota ou fallback.

## 3. Cobertura dos 44 call sites

Contagem mecânica no baseline e no PR:

| ViewModel | `ProviderFactory.*` no baseline | `providerSource.*` no PR | Resíduos |
|---|---:|---:|---:|
| `CopilotViewModel` | 41 | 41 | 0 |
| `GlobalAssistantViewModel` | 3 | 3 | 0 |
| **Total** | **44** | **44** | **0** |

O diff contém exatamente **44 linhas removidas** com `ProviderFactory.` e **44 linhas adicionadas** com `providerSource.`. As substituições preservam:
- `resolveRemote(settings, app)` → `providerSource.resolveRemote(settings, app)`;
- `useRemoteRoute(remote)` → `providerSource.useRemoteRoute(remote)`, mantendo os mesmos `if (!...)`/`if (...)` e os mesmos `return@launch`;
- `createFor(remote, app)` / `createFor(remote, app, effort)` → mesmo receiver e mesmos argumentos, inclusive `remote.copy(model = MODEL_FLASH)` e `thinkingEffortFor(...)`.

Não foi encontrado call site remanescente de `ProviderFactory.resolveRemote`, `createFor` ou `useRemoteRoute` dentro dos dois ViewModels.

## 4. Rotas sem chave e com chave

- Sem chave: `useRemoteRoute` continua falso; os ViewModels continuam postando as mesmas mensagens de configuração e retornando antes de criar provider.
- Com chave: `createFor` continua recebendo a config resolvida e o esforço do chip; nenhuma chamada passou a ser incondicional.
- `GlobalAssistantViewModel` preserva `CHAT_REASONING_EFFORT` e a mesma ordem gate → provider → histórico.
- O teste `ProviderSourceTest.defaultSourcePreservesProductionRouteDecision` compara `useRemoteRoute` para chave vazia e preenchida; é evidência de equivalência pura, não de comportamento de UI.

## 5. Ausência de fake na distribuição

- `FakeProviderSource` de `ProviderSourceTest` está em `android/app/src/test` (JVM), não no APK.
- O fake instrumentado de `PhysicalProviderTest` está em `android/app/src/androidTest`, não no APK de produção.
- Não há referência a `FakeProvider`, `fake-key`, `fake-model`, `BuildConfig` ou flag/preferência de provider no `src/main`.
- O default dos dois ViewModels é `DefaultProviderSource`; as Factories de produção (`CopilotViewModel.Factory` e `GlobalAssistantViewModel.Factory`) não passam o parâmetro, portanto usam o default.
- Não há service locator, reflexão ou DI que permita ativar um fake em runtime na distribuição.

## 6. TRUST/TNM/jw.org/proveniência/CAS

O diff do PR #90 não toca nenhum desses componentes. Além disso:
- As rotas de revisão/AI-09 continuam usando `provenanceSource`, `DeliveryProvenance`, `ContentEligibilityGate` e `SourceFidelityGate` sem alteração;
- `CopilotViewModel.continueGeneration` continua usando `updateMessagePayloadIfUnchanged` (CAS do DAO) após reler o estado;
- Nenhuma condição de `rejected`, `binds`, `authorizesCard`, `scope`, `targetKey` ou `corpus` foi alterada;
- Nenhuma URL/domínio jw.org ou regra de TNM foi modificada.

## 7. Impacto no `GlobalAssistantViewModel`

- 3 call sites migrados: `resolveRemote`, `useRemoteRoute`, `createFor(remote, app, CHAT_REASONING_EFFORT)`.
- Ordem do gate e do histórico preservada.
- `Factory` de produção não injeta fake.
- Nenhuma alteração de contrato de resposta, fontes ou ações.

## 8. Observações e handoff

### OBS-1 — `MainActivity` fora do seam

Linhas 477–481 e 1385–1389 de `MainActivity.kt` chamam `ProviderFactory.resolveRemote/useRemoteRoute/createFor` diretamente para montar `SectionGeneratorImpl` e `canGenerate` do editor. Isso **não altera o comportamento produtivo** e não afeta os 44 call sites dos ViewModels. Porém, um teste que queira exercitar a geração de rascunho do editor com fake não consegue interceptar essa rota. Para P8-6/P8-4 futuros, C/A devem decidir se o `SectionGenerator` também recebe um seam ou se o roteiro físico usa a rota local sem chave. **Não é bloqueio de P9.2.**

### OBS-2 — `ModelViewModel`

`ModelViewModel` instancia `DeepSeekProvider` diretamente para validar a chave digitada. É uma ação explícita do usuário; não é a rota de chat e não deve ser migrada para o fake.

### OBS-3 — revisão dos testes de D

Este parecer cobre **somente** o código produtivo do PR #90. A revisão dos testes/fixtures de D (PR #91) continua com C, conforme solicitado; D não se autocertifica.

## 9. Critérios de aceite desta auditoria

| Critério | Resultado |
|---|---|
| `DefaultProviderSource` equivalente ao factory | **PASS** |
| 44/44 call sites migrados nos dois ViewModels | **PASS** |
| Rotas com/sem chave preservadas | **PASS** |
| Nenhum fake/flag no APK | **PASS** |
| TRUST/TNM/proveniência/CAS intocados | **PASS** |
| `GlobalAssistantViewModel` sem regressão | **PASS** |
| `MainActivity` fora do seam | **OBS-1, não bloqueante** |

**Sem PASS físico. Sem merge, versão, assinatura, release ou LLM pago.**
