# BL-021 — Referências clicáveis: contrato `ReferenceTarget` e fronteira TRUST

Implementação do UX-REF-1D sobre o discovery `MISS-BL021-DISCOVERY-002`
(30/12/2026). O chat transforma referências detectadas no texto
renderizado em links que entregam ao host um **alvo exato** com âncora;
o host abre o leitor local da Bíblia ou de publicação sem redetectar o
texto e sem chamar o LLM.

## Contrato

- `ReferenceAnchor(blockIndex, occurrenceIndex, start, endExclusive,
  sourceText, messageId?)` identifica a ocorrência no bloco renderizado.
- `ReferenceTarget.Bible(occurrence, anchor)` e
  `ReferenceTarget.Publication(occurrence, anchor)` carregam somente
  endereço/ocorrência; **nunca** versículo, trecho, corpo, snippet ou
  interpretação.
- `InlineBibleLink` e `PublicationDisplayLink` são validados contra o
  `sourceText` do bloco (`start`/`endExclusive`/`raw`/`id`); spans
  adulterados, ids duplicados e sobreposições são descartados e o
  trecho permanece texto comum.
- A URI (`bettertalker-bible://open?i=...` /
  `bettertalker-publication://open?i=...`) resolve apenas pelo `id` no
  mapa de alvos da mensagem (`referenceTargetFromUri`); id desconhecido
  não abre nada e não é reconstruído por `raw`.

## Paths expandidos para o host

- `MarkdownBlocks.kt`: contrato, validação e URI.
- `ChatScreen.kt`: monta o mapa de alvos por bloco, roteia o clique e
  propaga `onOpenReference` (fallback legado mantido para ocorrência
  exata).
- `MainActivity.kt`: host do chat converte `ReferenceTarget` em abertura
  real de `BibleReaderSheet` / `NoteSourceReaderSheet` via
  `BibleReferenceOpenCoordinator` / `PublicationReferenceOpenCoordinator`,
  define `referenceLabel` para loading/título e preserva o chat em
  overlay/sheet.
- `BibleReaderUi.kt`: título com fallback do alvo, heading, live regions,
  ações em `FlowRow` e número de versículo com `widthIn(min = 30.dp)`
  para fonte ampliada.
- `NoteSourceReaderSheet.kt`: `referenceLabel` no loading, heading/live
  regions e rótulo explícito de interpretação.

## Fronteira TRUST

| Camada | Prova | Não prova |
|---|---|---|
| `ReferenceTarget` + `MarkdownBlocks` | Span exato do texto renderizado | Existência, indexação ou apoio factual da fonte |
| Leitores (`BibleReaderUi` / `NoteSourceReaderSheet`) | Texto/estado local recuperado (`READY`/`PARTIAL`/`MISSING`/`truncated`) | Apoio factual, identidade TNM ou selo “verificado” |
| `DeliveryProvenance` (inalterado) | Vínculo/hash e autorização de cópia/inserção | Existência ou apoio semântico da referência |

`DeliveryProvenance`, schema Room, payload e política TRUST **não foram
alterados**. A abertura é somente leitura/navegação local; não cria
turno, não chama LLM e não autoriza copiar/inserir mensagem rejeitada.
A interpretação no leitor de fonte aparece rotulada como
“Interpretação — não é o texto da fonte”.

## Testes

- `ReferenceTargetContractTest`: âncora Bíblia/publicação, span
  adulterado/fonte trocada, id duplicado, conflito Bíblia×publicação e
  resolução de URI somente pelo mapa exato.
- `MarkdownBlocksTest` / `BuildInlinePublicationTest`: links inline com
  o novo contrato e coexistência com markdown jw.org.
- `BibleReaderPresentationTest` / `NoteSourceReaderPresentationTest`:
  título efetivo do leitor e rótulo TRUST da interpretação.
- `:app:testPublicAppDebugUnitTest` completo verde localmente; validação
  visual/física em dispositivo não executada neste ciclo (sem
  autorização específica de aparelho).
