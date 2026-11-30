# COORD-OPS/P9.8 — prontidão para a janela sintética descartável

**Estado:** parecer de prontidão; **nenhum dispatch, merge, aprovação, sudo no
notebook, serviço operacional, POST real, credencial real, LLM pago, ADB ou
alteração Android nesta rodada.** PR #88 permanece Draft em
`3dd5151a6c729521110a3866338d89a6ca290ba8` e não foi tocado.

**Parecer de B/P9.7:** `GO-DISPOSABLE condicionado`
(comentários `7243191806` e `7243196792`). Não é GO para piloto real.

## 1. Veredito de prontidão

| # | Precondição (B/P9.7) | Resultado P9.8 |
|---|---|---|
| 1 | Workflow dispatchável no ref certificado | **NÃO CONFIRMADO** → resolvido por este PR (§2) |
| 2 | Aprovação humana vinculada ao SHA exato | **PENDENTE** — modelo e regra em §3 |
| 3 | Pós-verificação externa de processos/cleanup | **PREPARADA** em §4; H13 permanece `BLOCKED` |

Com as três condições fechadas, a janela é **GO-DISPOSABLE condicionado**.
Antes delas, **NO-GO para dispatch**. `P9-REVIEW` já emitida; `P9-OPS-APPROVAL`
e `P9-SYNTH-APPROVAL` continuam pendentes e **não foram emitidas aqui**.

Não repetir os 754 testes nem a certificação cross-UID 106/106: não há
evidência de regressão e o delta P9.6 não altera `android/`.

## 2. Disponibilidade do workflow (bloqueador 1)

Evidência observada sem disparar:

- `gh api .../contents/.github/workflows/coord-ops-p9.yml?ref=3dd5151a…` →
  blob `189a99c609748f8487e5d1281355bfd31c295db4`, 9453 bytes.
- `gh workflow view coord-ops-p9.yml` → **active**, ID `433872838`, 1 run
  histórico (`46165739913`, push em commit intermediário `3a88a04e`).
- `gh api .../contents/.github/workflows/coord-ops-p9.yml?ref=main` → **404**;
  `gh api .../contents/docs/operations?ref=main` → nenhum documento P9.
- YAML no SHA certificado: `workflow_dispatch` com `p9_full` e
  `certified_sha`; `if` exige `event_name=workflow_dispatch && p9_full==true &&
  run_attempt==1`; valida `^[0-9a-f]{40}$`, `GITHUB_SHA == certified_sha`,
  `rev-parse HEAD == certified_sha`; `timeout-minutes: 15`;
  `permissions: contents: read`; `persist-credentials: false`; sem `secrets.*`.

O registro na plataforma **não prova** que `gh workflow run coord-ops-p9.yml
--ref <branch>` resolve: GitHub registra workflows manualmente executáveis a
partir da branch padrão; com o arquivo ausente da main, a resolução por nome é
404/422 e depende de um run histórico. Não foi possível confirmar sem
dispatchar, e dispatch antes das aprovações é proibido.

**Resolução mínima e separada (este PR):** adicionar à main **somente** o
arquivo do workflow, com o blob exato do SHA certificado, mais este documento.
A branch de PR #88 não é tocada e não é proposta como atalho. Ao mesclar este
PR (decisão humana, separada), o nome passa a existir na main para registro;
a execução continua apontando para `docs/coord-ops-p9-readiness`, cujo HEAD é
`3dd5151a…`, de modo que `GITHUB_SHA == certified_sha`. Como o blob é
idêntico, um futuro merge de #88 não produz conflito de conteúdo.

## 3. Aprovação vinculada ao SHA (bloqueador 2)

Regra: as duas aprovações só valem se registradas externamente com o texto
literal `3dd5151a6c729521110a3866338d89a6ca290ba8`. conferir no dia da janela:

```bash
test "$(git ls-remote origin refs/heads/docs/coord-ops-p9-readiness | awk '{print $1}')" \
  = 3dd5151a6c729521110a3866338d89a6ca290ba8 || { echo REF-DIVERGENTE; exit 1; }
```

Modelo para o mantenedor publicar (NÃO emitido nesta rodada):

```text
P9-OPS-APPROVAL — SHA 3dd5151a6c729521110a3866338d89a6ca290ba8:
autorizo ubuntu-latest padrão, sudo -n somente no runner, unshare -n, UIDs
efêmeros, janela única attempt 1 e teto de infraestrutura 0 USD.

P9-SYNTH-APPROVAL — SHA 3dd5151a6c729521110a3866338d89a6ca290ba8:
autorizo somente o piloto sintético com signer sintético, 0 POST real, nenhuma
credencial real e nenhuma alteração Android.
```

`P9-REAL-APPROVAL`, POST real, credencial real, ADB, deploy e LLM pago
permanecem **fora de escopo**.

## 4. Pós-verificação externa de processos e cleanup (bloqueador 3)

O código certificado copia `p9-wrapper-summary.json` e
`p9-driver-summary.json` para `$OUT` antes do `rmtree`, e grava
`p9-cleanup.json` com `work_root_removed`, `socket_removed`,
`artifacts_preserved` e `external_vm_destroyed:false`. O workflow sanitiza e
faz upload antes de remover, e varre `/proc/*/environ` pelos marcadores
`COORD_P9_RUN_ID` e `COORD_TRUST_RUN_ID` com SIGTERM→SIGKILL por PGID > 1.

**Ressalva de B:** `p9-cleanup.json` é escrito dentro de `cleanup()`, sem
pós-verificação de processos sobreviventes; o item 9 de `disposable.md:47-49`
está otimista ("pós-verifica socket/processos/paths"). Classificação correta:
**preservação de artefatos + limpeza por marcadores; verificação de processos
é evidência externa do operador**. H13 continua `BLOCKED` — esta checagem
não converte `BLOCKED` em `PASS`.

Executar na sessão do runner **antes de destruir a VM**, com `RUN_ID` do run
capturado (formato `<databaseId>-1`):

```bash
set -u
RUN_ID="<databaseId>-1"
OUT="$RUNNER_TEMP/coord-ops-p9-out"
WORK_ROOT="/tmp/coord-trust-p9-${RUN_ID%-*}-1"
survivors=0
for p in /proc/[0-9]*; do
  [ -r "$p/environ" ] || continue
  if tr '\0' '\n' < "$p/environ" | grep -qE \
     "^(COORD_P9_RUN_ID|COORD_TRUST_RUN_ID)=${RUN_ID}$"; then
    echo "SURVIVOR pid=${p##*/} cmd=$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null)"
    survivors=$((survivors+1))
  fi
done
echo "SURVIVORS=$survivors"
for d in "$WORK_ROOT" "$OUT" "$RUNNER_TEMP/coord-ops-p9-home" \
         "$RUNNER_TEMP/coord-ops-p9-tmp"; do
  if [ -e "$d" ]; then echo "PATH-REMAINS $d"; else echo "PATH-REMOVED $d"; fi
done
```

Fora do runner, preservar o artifact e o resultado da checagem:

```bash
gh run download "<databaseId>" -n coord-ops-p9 -D /tmp/p9-evidence-<databaseId>
```

Critério: `SURVIVORS=0` e nenhum `PATH-REMAINS` = cleanup externo **OK**;
qualquer sobrevivente ou path remanescente = **regressão**, parar e registrar,
sem reclassificar H13.

## 5. Comando único de execução (somente após as aprovações)

```bash
set -euo pipefail
SHA=3dd5151a6c729521110a3866338d89a6ca290ba8
REF=docs/coord-ops-p9-readiness
: "${P9_OPS_APPROVAL:?aprovacao de operador ausente}"
: "${P9_SYNTH_APPROVAL:?aprovacao sintetica ausente}"
[ "$P9_OPS_APPROVAL" = "$SHA" ] || { echo OPS-DIVERGENTE; exit 1; }
[ "$P9_SYNTH_APPROVAL" = "$SHA" ] || { echo SYNTH-DIVERGENTE; exit 1; }
[ "$(git ls-remote origin "refs/heads/$REF" | awk '{print $1}')" = "$SHA" ] \
  || { echo REF-DIVERGENTE; exit 1; }
gh workflow list --all | grep -q 'coord-ops-p9.yml' || { echo WORKFLOW-AUSENTE; exit 1; }
gh api repos/guilhermemellojw/better-talker/contents/.github/workflows/coord-ops-p9.yml?ref=main >/dev/null
gh api repos/guilhermemellojw/better-talker/contents/.github/workflows/coord-ops-p9.yml?ref="$SHA" >/dev/null

gh workflow run coord-ops-p9.yml --ref "$REF" \
  -f p9_full=true -f certified_sha="$SHA"

DBID="$(gh run list --workflow coord-ops-p9.yml --event workflow_dispatch \
  --limit 1 --json databaseId --jq '.[0].databaseId')"
echo "RUN_ID=$DBID-1"
gh run watch "$DBID" --exit-status
```

`gh run watch` pode terminar com exit 2 — isso é `BLOCKED` esperado (§6), não
falha. Nenhum segundo dispatch: `concurrency` com `cancel-in-progress:false` e
`run_attempt==1`.

## 6. Matriz de evidências esperada

| Gate | Estado esperado na 1ª janela | Base |
|---|---|---|
| H0, H1, H2 | `BLOCKED` se não executados no driver; **`PASS` se medidos** pelo wrapper/preflight | `pending` do driver; wrapper exige UIDs/GID, `CapEff=0`, `NoNewPrivs=1`, socket `0660` |
| H3 | `PASS`/`FAIL` conforme execução no socket real | executor `9102`, padrão certificado |
| H3b | `BLOCKED` | host-only com fake; socket real multi-UID é delta futuro |
| H4–H10, H12 (sintético) | `PASS`/`FAIL` conforme medição | 9 passos do driver; imports ≠ tráfego ≠ chamadas |
| H11 | `BLOCKED` | rollback/quarentena exige estado real |
| H12-real | `BLOCKED` | sem POST real |
| H13 | **`BLOCKED`** | limpeza da VM/notebook exige operador (§4) |
| H14 | `PASS` **somente** se `real_transport=false` e `mode_synthetic=true` medidos | `_matrix()` do driver |
| H15 | `BLOCKED` | preflight OpenCode real exige autorização |

`overall=PASS` só se toda a matriz for `PASS`; com os bloqueios acima, o
primeiro run deve terminar `overall=BLOCKED`, `P9_FINAL=BLOCKED`, **exit 2**.
`exit 0` = `PASS`, `exit 1` = `FAIL`. Não converter `UNAVAILABLE` em 0 nem
ausência de evidência em `PASS`.

Evidências a arquivar: run ID/attempt/head SHA/inputs; `p9-wrapper-summary.json`,
`p9-driver-summary.json`, `p9-cleanup.json`, `p9-plan.json`, `p9-execute.log`
(sanitizados, artifact `coord-ops-p9`, retenção 7 dias); saída da checagem §4;
texto das duas aprovações com o SHA; atesto de custo §7.

## 7. Limites de custo

- Teto de infraestrutura: **0 USD**. Runner `ubuntu-latest` padrão em
  repositório público (`visibility=PUBLIC`), sem larger runner, GPU, secrets,
  egress externo ou LLM; timeout 15 min; artifact pequeno, retenção 7 dias.
- `sudo -n` apenas dentro do runner; nenhum sudo no notebook, nenhuma VM
  persistente, nenhum serviço operacional local.
- Qualquer indicação de billing, larger runner ou cobrança: **parar** e pedir
  autorização separada com teto explícito. Nenhum custo foi assumido.

## 8. Próximo passo executável

1. Mantenedor: revisar e mesclar **este** PR (apenas registro do workflow na
   main + handoff). Não mesclar #88 como atalho.
2. Mantenedor: publicar as duas aprovações com o SHA literal (§3).
3. Operador: executar o comando único (§5) uma vez, capturar `RUN_ID`.
4. Operador: executar a verificação externa (§4), arquivar artifact (§6).
5. B: revisar matriz observada mantendo H11/H12-real/H13/H15 `BLOCKED`.

Este documento é operacional e não altera código P9 certificado, Android,
versão, testes ou autorizações.
