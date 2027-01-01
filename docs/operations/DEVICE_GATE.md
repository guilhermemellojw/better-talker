# Build, dispositivo real e missão guiada (AUTO-17…AUTO-19)

**Decisão do mantenedor (31/12/2026):** o A34 é o aparelho real de teste
dos workers; não há emulador nem marcador rígido de autorização por
janela. Iniciar a missão guiada com o aparelho conectado é a autorização.
Permanecem apenas as proteções técnicas invisíveis no uso: wrapper em vez
de `adb` cru, APK debug, `safe-instrument.sh` (snapshot/rollback/IME) e um
aparelho conectado por vez.

## 1. Build gate (`coord_build_gate.py`) — AUTO-17

Perfis fechados, cada um com um comando exato permitido ao worker (sem
`gradlew` cru nem `--task` arbitrário):

| Perfil | Tarefa | Heap/timeout |
|---|---|---|
| `compile` (default) | `compilePublicAppDebugKotlin` | 1.536 MB / 900s |
| `test` | `:app:testPublicAppDebugUnitTest` | 3.072 MB / 1.800s |
| `apk` | `:app:assemblePublicAppDebug` | 3.072 MB / 1.800s |
| `apk-test` | `:app:assemblePublicAppDebugAndroidTest` | 3.072 MB / 1.800s |

- `test`/`apk`/`apk-test` usam os parâmetros provados no CI contra OOM:
  `--no-daemon --max-workers=1`, `-Dorg.gradle.jvmargs` com 3 GB +
  `MaxMetaspaceSize=768m` + `UseSerialGC`, `kotlin.daemon` 2 GB e
  `kotlin.compiler.execution.strategy=in-process`.
- Semáforo global `flock` em `build-locks/` (default 1 build por vez;
  `max_parallel_builds` até 2 no `auto.json`).
- Timeout de execução encerra o grupo de processos (TERM → KILL) e libera
  o slot; o `--timeout-seconds` continua sendo a espera pelo semáforo.
- `build_command(worktree)` mantém o comando legado de `compile`;
  `build_commands(worktree)` devolve os quatro comandos exatos.
- Missões de código com paths em `android/` (implementação/correção) são
  instruídas a rodar `compile`, `test` e `apk` antes de concluir e relatar
  saída/caminho do APK; diagnóstico de código roda `compile`. Paths
  não-Android não obrigam Gradle. `docs`/`review` continuam sem BUILD.

## 2. Device gate (`coord_device_gate.py`) — AUTO-18

Perfis fechados; os comandos exatos ficam nas permissões do worker e o
wrapper valida tudo (não há `adb` cru):

- **`device-install`**: roda `scripts/preflight-install.sh` (aceitando
  debug no A34) e instala/atualiza com `adb install -r --no-streaming`;
  nunca desinstala nem faz `pm clear`. Usa o APK debug `publicApp` já
  gerado pelo build gate (`--profile apk`).
- **`device-observe`**: coleta modelo/SDK, pacote debug instalado, foco
  atual, screenshot PNG, `uiautomator dump` e `logcat -d -t 300`; não
  altera o app.
- **`device-instrumented --class <fqcn>`**: valida que a classe existe em
  `android/app/src/androidTest/java` e chama `scripts/safe-instrument.sh
  --execute --allow-debug-on-a34` com o APK debug e o APK de teste
  (`--profile apk-test`), preservando snapshot do banco, rollback, IME e
  relançamento do script. Nunca usa `connected*AndroidTest`.

Regras técnicas:

- Exige **um único** transporte ADB conectado; com mais de um, pede para
  desconectar os extras (mesma exigência do executor seguro).
- Lock exclusivo `flock` em `device-locks/device.lock`, com espera padrão
  de 60s; evidências em `device-results/<timestamp>-<pid>-<perfil>/`
  (0600/0700, fora do git, no `state_dir`).
- `device-install` e `device-instrumented` só aceitam o pacote debug
  `com.bettertalker.app.debug`; release, uninstall, `pm clear`, root e
  outros pacotes ficam fora.
- Falha de `preflight-install.sh` ou do executor seguro retorna erro sem
  mascarar; o resultado impresso inclui `DEVICE_SERIAL` e
  `DEVICE_RESULTS`.

## 3. Missão guiada (Nível 1) — AUTO-19

Criada pelo CLI (`coord_coordinator.py --item <ID> --guided`) ou pelo
checkbox **“Teste guiado em aparelho real (perguntas ao vivo)”** no
formulário “Começar item do backlog” do painel:

- `interaction_mode: "guided"`, `task_type: "teste-guiado"`, estágio
  `teste_guiado`; `question_policy=allow` e `question_auto_answer=off`
  obrigatórios (rejeitados `forbid` e `bounded`).
- Permissões: `deny *` + `question` allow + leitura/glob/grep na worktree
  + comandos exatos do build gate e do device gate. **Sem** edit/write,
  sem bash livre, sem release.
- Instruções: não editar arquivos; usar `question` sempre que precisar de
  decisão, confirmação, observação do aparelho, permissão ou próximo
  passo (pode perguntar várias vezes; o mantenedor pode operar o A34
  fisicamente entre os passos). O worker pode construir os APKs se ainda
  não existirem, instalar, observar e rodar classes instrumentadas.
- A pergunta aparece no cartão “Precisa de atenção” do painel; a resposta
  volta pela ponte AUTO-10 (`/reply-question`) e o worker continua. O
  timeout configurado (`question_timeout_seconds`, default 900s) segue
  interrompendo e fechando `CLOSED_UNKNOWN` sem reenvio; `PAUSED` e o
  botão Interromper continuam valendo.
- O padrão global continua `question_policy=forbid`; só a missão guiada
  nasce `allow`. Nível 2 (mensagem livre do humano para o worker) não foi
  implementado nesta fatia.
