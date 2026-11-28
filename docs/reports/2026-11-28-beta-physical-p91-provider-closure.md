# BETA-PHYSICAL/P9.1 — provider e instrumentação (fechamento)

**Integração de desenvolvimento exclusiva:** `test/beta-physical-p91-provider-instrumentation`
**Base de composição:** PR #90 `a016cdfd438705f28bc455e0239d9f6e7f6d1e01` (base main `de3f8f48…`, com PR #86)
**Testes PR #89 integrados:** `7bdcfcef` + `42bd9726` (cherry-pick; sem merge na main/PR #90)
**ProviderSource:** contrato publicado em PR #90; implementação padrão preservada.
**Sem ADB, instalação, connectedAndroidTest, dados reais, merge, versão, assinatura, release ou LLM pago.**
**Não há PASS físico.**

## 1. Composição temporária

- Worktree exclusivo derivado de PR #90 (`a016cdfd`), com cherry-pick dos testes do PR #89.
- Nenhuma alteração em arquivos produtivos de A; nenhum merge na main/PR #90.
- `PhysicalProviderPendingTest.kt.pending` promovido para `PhysicalProviderTest.kt` após compilar contra `ProviderSource`.
- Testes independentes de Room/CAS/ViewModel do PR #89 preservados.

## 2. Testes de provider implementados (9)

`PhysicalProviderTest` cobre:

1. `ai09EndToEndPreservaIdentidadeEscopoCorpusEPersisteCardElegivel`
   - identidade exata da mensagem-fonte; `sourceMessageId`; corpus/refs originais; `targetKey`/scope; texto revisado persistido e elegível; sem auto-inserção.
2. `ai09ReferenteCorretoAposRecriacaoDoViewModel`
   - recria o `ViewModelStore`; segunda revisão aponta para a **revisão anterior**, não para o card antigo.
3. `fonteRejeitadaBloqueiaAntesDoProvider`
   - `fake.calls == 0` após o aviso terminal, provando que a ausência de chamada é do gate, não atraso.
4. `historicoEnviadoAoProviderNaoContemRejeitado`
   - `LlmRequest.history` contém o turno válido e não contém o fragmento rejeitado.
5. `cancelamentoSomenteAposParcialObservavelNaoPersisteFinal`
   - aguarda `activeTurn.partialText`/`LocalProgress`; só então chama `stopGeneration`; sem final/card/inserção; parcial cancelado persistido.
6. `conteudoSemFundamentoNaoPersisteCitacaoNemCard`
   - quote/card sem fonte removidos; sem cópia/inserção.
7. `continuacaoConcorrenteComEdicaoNaoSobrescreve`
8. `continuacaoConcorrenteComExclusaoNaoRessuscita`
9. `continuacaoConcorrenteComDesativacaoNaoRessuscita`
   - aguarda o provider, muta o banco e libera a barreira; aguarda o estado terminal do ViewModel; edição/exclusão/desativação preservadas.

### Determinismo

- Sem sleeps fixos de 300/500 ms.
- Esperas por `messages`, `runState` terminal, `activeTurn.partialText`, `CompletableDeferred` (`streamingStarted`, `gate`) e condições de DB com timeout.
- `requests` em `CopyOnWriteArrayList`; `calls` em `AtomicInteger`.
- Cancelamento só ocorre após a parcial observável.
- O fake é o **único** provider; nenhum provider real/rede.

## 3. CAS

- `PhysicalCasRoomTest` reforçado: dois escritores preparados antes da barreira; exatamente um `1`, exatamente um `0`; payload final exatamente do vencedor; proveniência final vincula o texto vencedor.
- Testes de continuação no **ViewModel** distinguem-se do CAS isolado no DAO: o teste end-to-end aguarda o estado terminal e verifica que edição/exclusão/desativação não são sobrescritas/ressuscitadas.
- Room real em arquivo; sem mocks/in-memory nos cenários de persistência.

## 4. Compilação

| Flavor | Resultado | APK androidTest SHA-256 |
|---|---|---|
| publicApp | **BUILD SUCCESSFUL** (2m41s; incremental final 32s) | `0d3b7bf61771ea48bf623c3cdbe99adf68aa8ef885fe824534c79a9650fabff6` |
| syncBeta | **BUILD SUCCESSFUL** | `0d642d1ec02e3232d6b5f650fe3f3dbab516ef90d7604a1e583ba90b7361763a` |

Comando:

```bash
./gradlew :app:assemblePublicAppDebugAndroidTest :app:assembleSyncBetaDebugAndroidTest \
  --offline --no-daemon --max-workers=1 --no-build-cache
```

**Compilação não é PASS físico.**

## 5. Dependências e bloqueios

- **A (PR #90):** `ProviderSource`/`DefaultProviderSource` publicados; testes compilam. A implementação produtiva continua sob revisão de D; nenhuma alteração de A neste branch.
- **C:** APK assinado do SHA combinado, hash/cert/versão, update/rollback.
- **A34:** autorização física, instalação e `connectedAndroidTest` por classe.
- **P8-6:** UI/cópia/inserção/cancelamento/consentimento em Compose ainda precisa de harness/execução física; os testes atuais cobrem ViewModel/cópia/inserção e cancelamento de fluxo.
- **P8-7:** update preservando dados requer C/dispositivo userdebug/root/UID do app.
- **P8-8:** J05/F8/Palco host PASS; smoke físico pendente.
- **Orçamento:** 0 chamadas pagas; smoke real exige autorização separada.

## 6. Revisão

Solicito revisão independente de **C** para os testes/fixtures e para a composição com PR #90. A autoria dos testes não substitui a revisão da implementação produtiva de A nem do candidato combinado.

**Nenhum PASS físico é declarado.**
