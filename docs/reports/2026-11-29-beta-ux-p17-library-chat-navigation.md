# BETA-UX/P17 — P16-D2: Abrir conversa na Biblioteca

**Estado:** PR Draft #97 publicado, sem merge, assinatura, ADB, instalação,
bump de versão ou publicação de release. Nenhuma frente nova foi iniciada.

**Baseline:** `02491822cbf52a6935a47a6fb93ed050db170261` (base do PR #96:
`fix/physical-tests-p14`).
**HEAD final:** `b5912c5f6035391e610821247db41b5a931a2345`.
**Código da correção:** `7c5b33a17bc1a666d28143310ef9ffb1dd52921f`.
**Defeito:** P16-D2 — na aba Biblioteca, `content-desc="Abrir conversa"` não
abre a conversa; o app permanece na Biblioteca.

## 1. Causa raiz

A Biblioteca é a rota `Routes.LIBRARY` e renderiza `LibraryScreen`. No baseline:

- `LibraryScreen` não declarava `onOpenChat` e seu `TopAppBar` não tinha
  `actions`;
- a rota `Routes.LIBRARY` em `MainActivity` passava `onBack`, `linkNoteId`,
  `onOpenModel` e `showBack`, mas nenhum callback de conversa;
- os caminhos equivalentes do Assistente (`AssistantTopBar`,
  `AssistantWalkieScreen`, `AssistantGlobalRoute`) já conectavam `onOpenChat`
  e abriam o chat global/do item de conversa.

Ou seja, o ícone observado na homologação física não tinha destino ligado na
rota da Biblioteca: evento ausente, não um evento consumido ou redirecionado.

## 2. Evidência fail-first

Execução local (sem dispositivo) sobre o baseline, verificando código-fonte:

```text
PASS rota Library encontrada
FAIL LibraryScreen declara onOpenChat
FAIL TopAppBar liga IconButton
FAIL content-desc preserve
FAIL MainActivity passa onOpenChat
FAIL navegacao singleTop
rc=1
```

A suíte JVM `LibraryChatNavigationTest` foi adicionada no mesmo desenho. Com
`ANDROID_HOME`/`ANDROID_SDK_ROOT` configurados para o SDK restaurado, a suíte
focal executou localmente: `testPublicAppDebugUnitTest` e
`testSyncBetaDebugUnitTest`, **11/11 OK** em cada sabor (5 testes P17 + 6
`RoutesTest`), sem APK assinado/ADB.

## 3. Correção mínima

- `LibraryScreen` recebe `onOpenChat: () -> Unit = {}` e mantém
  `content-desc="Abrir conversa"` em um `IconButton` nas ações do TopAppBar.
- `Routes.libraryChatDestination(linkNote)` retorna:
  - `chat/<noteId>` quando a Biblioteca foi aberta com nota vinculada;
  - `assistant` quando não há nota vinculada.
- `MainActivity`, na rota da Biblioteca:
  - sem nota: incrementa `assistantChatRequest` e chama `goAssistant()`;
  - com nota: `nav.navigate(destination) { launchSingleTop = true }`.

Preservados: `onBack`, `showBack`, `linkNoteId`, ViewModel/estado da
Biblioteca, histórico do NavHost, demais abas, semântica de acessibilidade e
os demais caminhos de abertura do chat. Nenhuma tela nova, redesenho,
alteração de versão ou funcionalidade não relacionada.

## 4. Testes

Host-only (sem ADB):

- `LibraryChatNavigationTest.bibliotecaTemBotaoAbrirConversa`
- `LibraryChatNavigationTest.mainActivityLigaBotaoDaBiblioteca`
- `LibraryChatNavigationTest.navegacaoRepetidaNaoDuplicaDestino`
- `LibraryChatNavigationTest.demaisCaminhosDeAberturaPermanecem`
- `LibraryChatNavigationTest.estadoDaBibliotecaEBackSaoPreservados`
- `RoutesTest.biblioteca_chatRespeitaNotaVinculadaOuAssistenteGlobal`

Cobertura: destino correto, retorno à Biblioteca, contexto da nota, toques
repetidos sem duplicação, demais caminhos e acessibilidade.

## 5. CI

Workflow: `.github/workflows/android-build.yml`. O resultado no SHA final
`b5912c5f6035391e610821247db41b5a931a2345` é registrado no comentário externo
do PR #97. Nenhum APK assinado, instalação, ADB ou LLM pago foi executado
nesta rodada.

## 6. Roteiro físico focal para D

1. Abrir o app no A34 e tocar na aba Biblioteca.
2. Confirmar ícone superior `content-desc="Abrir conversa"`.
3. Tocar no ícone: esperado abrir a conversa do Assistente (chat global).
4. Voltar: esperado retornar à Biblioteca com o estado anterior.
5. Repetir o toque: esperado um único destino de conversa.
6. Abrir Biblioteca com nota vinculada (fluxo de vincular): esperado chat da
   nota correspondente; Voltar retorna à Biblioteca.
7. Confirmar que as abas Assistente/Preparo/Treino/Palco seguem inalteradas.

## 7. Publicação

PR Draft #97 aberto sobre `fix/physical-tests-p14`, base do PR #96, a partir de
`fix/beta-p17-library-chat-nav`. Push realizado sem force. Nenhum merge ou
dispatch foi feito.

## 8. Handoff para C

C deve revisar o delta focal (Biblioteca + Routes + MainActivity), a matriz de
testes e o resultado do CI; D executa o roteiro físico acima. B/PQA permanece
responsável pela recertificação do dispositivo. Nenhuma outra frente foi
aberta.
