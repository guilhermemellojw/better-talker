# COORD-OPS/P9.19 — correção operacional integrada de F4

**Baseline:** `fb1bb245a579f9396e12b5dc23cbc4d4a06f3758` (PR #105).
**Parecer vigente:** B/P9.18 `issuecomment-7282923222` — retirada do
`GO-DISPOSABLE` anterior; **NO-GO** até esta correção. F1–F3 aprovados.
**Estado:** sem dispatch, retry, merge, deploy, POST real, LLM pago, sudo local,
alteração Android ou modificação da ponte real de A.

## Caminhos corrigidos

1. **Identidade persistida fora de `$OUT`:** o wrapper agora escreve
   `p9-process-identity.json` no caminho passado por `--identity-path`
   (`$RUNNER_TEMP/coord-ops-p9-identity-<RUN_ID>.json`). A job grava antes da
   execução, sanitiza, publica, apaga `$OUT`, e só então pós-verifica lendo o
   arquivo sobrevivente. `identity_observed` é exigido **`true`** no topo da
   evidência e pelo classificador; `run_id` divergente, estrutura inválida,
   `sid`/`pgid` inválidos ou arquivo ausente ⇒ `identity_error` e
   `UNAVAILABLE`. O arquivo é removido no passo final, após a classificação.
2. **Insuficiência sobre todos os PIDs:** `insufficient` percorre todos os PIDs
   observados, não apenas os relevantes. `stat` ilegível vira insuficiência e
   também é tratado como potencial descendente (não se perde vínculo);
   `environ`/`cmdline` ilegíveis contam da mesma forma. Ausência de sinal de
   relevância **nunca** prova irrelevância quando a leitura falhou.
3. **Exclusão estrita do verificador:** são excluídos apenas o próprio
   verificador (`os.getpid()`), seu `sudo` pai (`getppid()`) e o shell do step
   (lido de `/proc/<ppid>/stat`). Não há exclusão genérica por padrão de
   `cmdline`, portanto um sobrevivente do piloto não pode ser ocultado.
4. **Fronteira de processos:** cgroup v2 existe no ambiente, mas
   `cgroup.procs` não é gravável sem privilégio e a delegação systemd não foi
   autorizada; criar uma cgroup dedicada exigiria sudo/configuração fora do
   escopo. A fronteira objetiva adotada é a **sessão/PGID do wrapper**, gravada
   na identidade persistente e vinculada ao RUN_ID. Se a identidade estiver
   ausente ou inválida, a varredura permanece `UNAVAILABLE` (fail-closed).

`survivor_pids` continua contendo todo PID relevante (marcador, `cmdline` do
piloto, sessão/PGID persistente ou descendência). H11/H12-real/H13/H15 seguem
`BLOCKED`; `real_transport=false`; serviço, ledger, autoridade e contadores
inalterados.

## Testes versionados (sequência efetiva)

`.opencode/scripts/test_coord_ops_p9_verification.py` executa o código real
extraído do workflow e do handoff na ordem do job:
**preparação → identidade → execução → sanitização → limpeza (`rm -rf $OUT`) →
pós-verificação → classificação**. Log: `2026-11-30-coord-ops-p9-p919-tests.log`.

| Caso | Cobertura |
|---|---|
| 01 | identidade preservada após limpeza de `$OUT` |
| 02 | descendente reparentado |
| 03 | processo que muda SID/PGID |
| 04 | PID com evidência insuficiente ⇒ `UNAVAILABLE` |
| 05 | verificador/sudo/shell excluídos corretamente |
| 06 | sobrevivente real detectado e classificação recusada |
| 07 | ausência legítima ⇒ `survivor_pids=[]`, `OBSERVED`, `CLASS=BLOCKED` |
| 08 | artefato de identidade ausente ⇒ `MISSING`, `UNAVAILABLE`, recusado |
| 09 | artefato adulterado (RUN_ID divergente) ⇒ recusado |

Resultado: **9/9 OK** (log versionado). Nenhuma tabela documental substitui o
código/log.

## Handoff

Novo SHA no PR #105 (Draft). B recertifica somente este delta corretivo.
Nova janela sintética exige autorização humana explícita.
