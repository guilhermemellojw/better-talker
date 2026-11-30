# BETA-LOCAL/P31 — leitura bíblica determinística com chave ativa

**Baseline homologada:** `6c4479486781a42dec7146c61d38cd7c236e472a` (P26/P28 GO QUALITY)  
**Candidato beta.5 NO-GO:** `5875cbc7…` (diferença: somente versão 86)  
**Branch:** `fix/deterministic-bible-read-p31`  
**Evidência:** `beta-release-p30/P30-RESULTS.md` §5 (contextual com chave: `route=GENERAL`, `in_tokens=1562`).

## Diagnóstico

O roteamento em `CopilotViewModel.send` afere `providerSource.resolveRemote/useRemoteRoute` **antes** da decisão de leitura bíblica no chat contextual. Com chave ativa, `Leia João 17:17` caía em `Route.General` → `answerRemote()` → `provider.generate()`, enquanto o mesmo pedido sem chave caía no ramo local `answerAsk()`. A rota global já possuía prioridade `GlobalIntentRouter.BibleRead`; faltava a primazia equivalente no caminho contextual.

A correção de P21 (`askRequiresOutline`) atuava dentro de `answerAsk`, mas o caminho remoto nunca a alcançava.

## Correção mínima

Logo após o log do `ChatRouter` e a verificação de falha de histórico, antes da ponte pedagógica, do `SourceGate` e de `resolveRemote`:

```kotlin
if (isDirectBibleRead(text)) {
    answerAsk(text, finalResponse = true)
    return@launch
}
```

`answerAsk()` já resolve a leitura literal com TNM indexada, falha fechada sem fonte e sem chamada ao provider. `isDirectBibleRead` continua exigindo referência bíblica + verbo de leitura literal (`leia`, `leia Jo 17:17`, `o que diz` etc.), portanto explicações e aplicação (`Explique João 17:17`) seguem o roteamento pedagógico/LLM homologado.

## Teste fail-first integrado

`P31DeterministicBibleReadTest` (androidTest) usa `CopilotViewModel` real + Room em arquivo + `AvailableFakeProviderSource` com `useRemoteRoute=true` e contador de `generate()`:

1. leitura literal com esboço — provider **0** chamadas, texto literal da TNM;
2. leitura literal sem esboço — provider **0**, texto literal;
3. TNM ausente — provider **0**, nenhum versículo inventado;
4. referência inexistente (`João 99:99`) — provider **0**, nenhum versículo inventado;
5. explicação (`Explique João 17:17`) — provider **≥1**, confirmando que não houve bloqueio excessivo.

O teste falha se qualquer `generate()` ocorrer nos casos 1–4. Não é teste de função pura nem inspeção estática. Suporte host: `P31DirectReadRouteTest` 2/2 para o classificador.

## Verificação

- Host: `P26SourceFidelityTest` 3/3 (P26 preservado); suíte JVM completa **4745/0/0/3** (4743 + 2 novos).
- androidTest compilado; execução física fica com D no APK debug entregue.
- Sem bump, assinatura release, merge, publicação, backup, ADB, instalação ou LLM pago.

## Restrições preservadas

Nenhuma chave é removida como correção: o fix independe de provider configurado/ausente, chave ativa/ausente, chat global/contextual, nota com/sem esboço ou conexão. P26/P28 e o comportamento pedagógico homologado permanecem.
