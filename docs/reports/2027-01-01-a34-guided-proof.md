# Prova de campo — build real, device gate A34 e missão guiada

**Data:** 01/01/2027 (UTC) · **Base:** `origin/main` = `9a1eafb0` (merge do PR #231).
**Branch da prova:** `proof/a34-guided-20270101`.
**Aparelho:** A34 real `SM-A346M`, Android 17/SDK 37, serial
`adb-RQCX209WR1Z-E8tEKj._adb-tls-connect._tcp` (ADB sem fio, único
transporte conectado).

## 1. AUTO-17 — build gate real (`coord_build_gate.py`)

Executado na worktree da prova
`/home/guilherme/Documentos/better-talker/worktrees/documentos/better-talker-a34-proof`:

| Perfil | Comando | Resultado | Tempo | Log |
|---|---|---|---|---|
| `apk` | `coord_build_gate.py --profile apk --worktree <wt>` | rc=0, BUILD SUCCESSFUL | 3m31s | `/tmp/opencode/a34-build-apk.log` |
| `apk-test` | `coord_build_gate.py --profile apk-test --worktree <wt>` | rc=0, BUILD SUCCESSFUL | 53s | `/tmp/opencode/a34-build-apk-test.log` |
| `test` | `coord_build_gate.py --profile test --worktree <wt>` | rc=0, BUILD SUCCESSFUL | 2m13s | `/tmp/opencode/a34-build-test.log` |

Artefatos (ignorados pelo git):

- APK debug `publicApp`: `android/app/build/outputs/apk/publicApp/debug/app-publicApp-debug.apk`
  - bytes: `117427031`
  - sha256: `c7ddbec7b12c6063c959af9efdcbd08c66e20064d5c724a629c6967faec416f1`
  - versionCode: `82`
- APK de teste `androidTest`: `android/app/build/outputs/apk/androidTest/publicApp/debug/app-publicApp-debug-androidTest.apk`
  - bytes: `1227748`
  - sha256: `9e3adec60884b36c0b667aadd3b5d7a4c34c8291d90609274581636b16700fd9`

Os três perfis rodaram pelo semáforo global (`build-locks/`) com timeout e
liberação de slot; nenhum `gradlew` cru foi usado.

## 2. AUTO-18 — device gate real no A34

- `device-observe` executado no A34 (manual e depois pelo próprio worker da
  missão guiada): `SM-A346M`, SDK 37, release 17, pacote debug instalado
  `com.bettertalker.app.debug` presente; screenshot PNG, `ui.xml` e
  `logcat.txt` coletados.
  - Evidência do worker:
    `/home/guilherme/.local/state/better-talker/device-results/20270101-121611-61296-device-observe/`
  - `observe.txt` registrou foco atual `ResumedActivity ... com.whatsapp/.home.ui.HomeActivity`
    (o worker estava com o WhatsApp em primeiro plano; nada foi alterado).
  - Observação anterior com a main sem o fix de foco/retry:
    `20270101-120355-27449-device-observe` e `20270101-120540-29922-device-observe`
    (a primeira teve `uiautomator`/`logcat` transitórios; a segunda já passou;
    o fix de foco e retry está nesta branch).
- **`device-install` / `device-instrumented` reais NÃO executados** nesta
  prova: o APK debug local tem `versionCode=82` e o A34 tem instalado
  `versionCode=84`; o `safe-instrument.sh` (dry-run) recusou corretamente o
  downgrade (`exit 65`: `APK (82) é downgrade do instalado (84); -d é
  proibido`). Subir `versionCode` exige autorização própria de
  versão/release; os perfis seguem cobertos por testes host-only com mock
  (14 testes em `test_coord_device_gate.py`) e prontos para a próxima prova
  quando houver APK ≥84 autorizado.

Correções de compatibilidade feitas nesta branch durante a prova:

- `scripts/lib/qa-common.sh`: `qa_apk_cert` aceita também a saída do
  `apksigner` 37 (`V2 Signer: certificate SHA-256 digest: ...`) além do
  formato do 36 (`Signer #1 certificate ...`); sem isso o preflight/safe
  instrument falhavam com SDK 37.
- `.opencode/scripts/coord_device_gate.py`: foco também via
  `dumpsys activity activities` (`topResumedActivity`/`ResumedActivity`) no
  Android 17 e retry curto em comandos de observação; teste ajustado.
- `.opencode/scripts/coord_coordinator.py`: `parse_backlog` limita o corpo do
  último item antes da próxima seção `##` (evita o campo `Decisão de
  Guilherme` da seção de decisões sobrescrever o do último item);
  regressão em `BacklogBoundaryTest`.

## 3. AUTO-19/AUTO-20 — missão guiada Nível 1 (campo)

- Proposta gerada com `--guided` e `--seat-worktrees`; missão
  `MISS-AUTO20-TESTE_GUIADO-001`, worktree `worker-1` (atualizada para a
  main `9a1eafb0`), estágio `teste_guiado`, agente A, modelo
  `opencode/muse-ember-1.1-free#high`.
- Registro na fila/estado: `interaction_mode=guided`,
  `question_policy=allow`, `question_auto_answer=off`; permissões com
  `deny *` + `question` + leitura + build gate + device gate, sem
  edit/write (22 comandos `bash` exatos: 4 perfis de build + 18 de device).
- **Pergunta ao vivo pelo painel:** o worker chamou `question`
  (`frm_2d12cf1990018HB3Utcpzgg7c0`, campo `q0` “A34 pronto?” com opções e
  texto livre). A pergunta apareceu em `/api/decisions` do painel ao vivo e
  foi respondida pela rota `/reply-question` do painel:
  > “Conectado. Só observar por enquanto: não instale nem rode instrumentado
  > (o APK local tem versionCode 82, menor que o instalado 84, e downgrade é
  > proibido). Execute device-observe e relate a evidência; depois conclua.”
- Auditoria em `approvals.jsonl`: `action=reply_question`,
  `authorized_by=painel`, `mission_id`, `session_id`, `form_id`, resposta e
  `at=2027-01-01T12:16:09+00:00`.
- Worker executou `coord_device_gate.py --profile device-observe` na sua
  worktree e concluiu:
  - estado `COMPLETED`, outcome `success`, custo `0`, tokens
    input=11002 / output=1389 / reasoning=672, cache read=57144;
  - resultado: `~/.local/state/better-talker/results/MISS-AUTO20-TESTE_GUIADO-001.md`
    (sha256 `0c3d497d0c029b639f3ccf9a28f149e73e916ef0c694440ed1ae371d672e3c7d`);
  - nenhum arquivo do repositório editado; lease do assento liberada
    (`seat-leases.json` vazio); nenhuma missão ativa/UNKNOWN.
- `approvals.jsonl`, tetos e configuração intactos: `auto.json` sha256
  `da8aecdd1fe72e5e35842e50f74e4eb7bd2dc72214ea7872e5841b8c6e3a3647`
  (`coordinator_auto_answer` ausente, `watcher_* = false`, limites
  `80 / 5.000.000 / 0,5`).

## 4. Pendência residual

AUTO-18 permanece em aberto apenas para a prova real de `device-install` e
`device-instrumented`: requer APK debug com `versionCode >= 84` (decisão de
versão do mantenedor) ou aparelho sem versão instalada mais nova. Todo o
restante da prova de campo foi concluído.
