# COORD-OPS/P9.9 — final preflight para autorização humana

**Estado:** parecer final de prontidão. **Nenhum dispatch, merge, approvação,
sudo no notebook, serviço operacional, POST real, credencial real ou LLM pago.**
PR #88 permanece em `3dd5151a6c729521110a3866338d89a6ca290ba8` (código P9.6
`aead250c…`) e PR #103 permanece em `4f3f1931694b8c2bd8833c2dee31f5c40aac0ddd`.
Nenhum dos dois foi alterado. Os 754 testes e a certificação 106/106 não foram
repetidos.

**Veredito:** `NO-GO` no SHA certificado atual para a janela, porque o item 1
não é executável como escrito. Há uma solução mínima verificável, que exige
**novo SHA e revisão focal de B** (delta de 58 linhas, somente no workflow;
código P9.6 intacto). Com ela e as duas aprovações re vinculadas, o veredito
passa a **`GO-DISPOSABLE condicionado`**.

## 1. Verificação externa de processos (bloqueador real)

O handoff P9.8 §4 mandava executar a varredura "na sessão do runner antes de
destruir a VM". Isso **não é executável**: `ubuntu-latest` é efêmero, não há
sessão interativa nem SSH para o operador, e o runner é descartado quando o job
termina. Fora do job só chegam os artifacts — e um processo sobrevivente não
aparece em artifact nenhum. Logo, a checagem externa do §4 é inoperante.

**Menor solução verificável (nesta branch):** duas etapas `if: always()` no
próprio workflow, imediatamente após "Limpeza independente da árvore":

1. `Pós-verificação externa no runner (H13 BLOCKED)`: `sudo -n python3` relê
   `/proc/*/environ` pelos dois marcadores (`COORD_P9_RUN_ID` e
   `COORD_TRUST_RUN_ID`), coleta apenas PIDs inteiros e três booleanos de paths
   removidos, e grava `p9-external-verify.json.sanitized` (sem paths nem
   credenciais, `0644`).
2. `Publicar pós-verificação externa`: `actions/upload-artifact@v4`, nome
   `coord-ops-p9-verify`, `if-no-files-found: error`, retenção 7 dias.

A checagem roda **dentro do job, depois da limpeza**, usando o mesmo runner —
é a única forma observável sem acesso externo. **H13 continua `BLOCKED`**: o
artefato é evidência operacional, não conversão de estado. `SURVIVORS > 0` ou
qualquer `paths_removed=false` é regressão e impede classificação PASS.

**Consequência de SHA:** o workflow muda; o SHA executável passa a ser o HEAD
desta branch, não `3dd5151a…`. O código P9.6 não muda (`aead250c…`); a revisão
focal de B cobre só as 58 linhas adicionadas. PR #88 e PR #103 seguem
intocados: #103 mantém o blob antigo apenas para **registrar o nome** do
workflow na main; a execução usa `--ref` apontando para o novo SHA, cujo arquivo
é o efetivamente rodado. As aprovações devem ser re vinculadas ao novo SHA.

## 2. RUN_ID inequívoco

`gh workflow run` não devolve o ID, e `gh run list --limit 1` pega o run mais
recente — que pode ser um dispatch anterior ou o run histórico de push. Capturar
por "último" é ambíguo. O comando abaixo faz **diferença de conjuntos** antes e
depois do dispatch, exige exatamente **um** ID novo e valida `head_sha`,
`event` e `run_attempt`:

```bash
set -euo pipefail
SHA="<novo SHA certificado>"          # HEAD da branch desta proposta
REF=ops/coord-ops-p9-p99-final-preflight
WF=coord-ops-p9.yml
API=repos/guilhermemellojw/better-talker
: "${P9_OPS_APPROVAL:?}"                       # deve ser literalmente $SHA
: "${P9_SYNTH_APPROVAL:?}"                     # deve ser literalmente $SHA
[ "$P9_OPS_APPROVAL" = "$SHA" ] || { echo OPS-DIVERGENTE; exit 1; }
[ "$P9_SYNTH_APPROVAL" = "$SHA" ] || { echo SYNTH-DIVERGENTE; exit 1; }
[ "$(git ls-remote origin "refs/heads/$REF" | awk '{print $1}')" = "$SHA" ] \
  || { echo REF-DIVERGENTE; exit 1; }
gh api "$API/contents/.github/workflows/$WF?ref=main" >/dev/null   # registro
gh api "$API/contents/.github/workflows/$WF?ref=$SHA" >/dev/null   # execução

snapshot() { gh api "$API/actions/workflows/$WF/runs?event=workflow_dispatch&per_page=100" \
  --jq '[.workflow_runs[].id] | sort[]' | sort -u; }
snapshot > /tmp/p9-before.txt

gh workflow run "$WF" --ref "$REF" -f p9_full=true -f certified_sha="$SHA"

DBID=""
for _ in $(seq 1 60); do
  snapshot > /tmp/p9-after.txt
  NEW="$(comm -13 /tmp/p9-before.txt /tmp/p9-after.txt)"
  if [ "$(printf '%s\n' "$NEW" | grep -c .)" -eq 1 ]; then DBID="$NEW"; break; fi
  sleep 5
done
[ -n "$DBID" ] || { echo RUN-ID-AMBIGUO; exit 1; }
gh api "$API/actions/runs/$DBID" > /tmp/p9-run.json
[ "$(jq -r .head_sha /tmp/p9-run.json)" = "$SHA" ] || { echo HEAD-DIVERGENTE; exit 1; }
[ "$(jq -r .event /tmp/p9-run.json)" = workflow_dispatch ] || { echo EVENT-DIVERGENTE; exit 1; }
[ "$(jq -r .run_attempt /tmp/p9-run.json)" = 1 ] || { echo ATTEMPT-DIVERGENTE; exit 1; }
RUN_ID="$DBID-1"
echo "RUN_ID=$RUN_ID  WORK_ROOT=/tmp/coord-trust-p9-$RUN_ID"
```

`concurrency` já impede sobreposição, mas não identifica o run; a diferença de
conjuntos é o que remove a ambiguidade.

## 3. Classificação por evidência sanitizada

**Armadilha:** o último passo do workflow faz `exit 2` para `BLOCKED`. Isso
marca o step como falho, portanto o `conclusion` do run é `failure` e
`gh run watch --exit-status` devolve **1**, não o `2` do wrapper. Além disso, o
wrapper fixa H11/H12/H13/H15 como `BLOCKED`, então `overall` do wrapper nunca é
`PASS` e o `exit 0` é inalcançável no código certificado. Classificar pelo exit
do `gh` (ou presumir PASS) é errado nos dois sentidos.

Classificar somente pelos artifacts, com `gh run watch "$DBID"` **sem**
`--exit-status`:

```bash
set -euo pipefail
EV=/tmp/p9-evidence-$DBID
mkdir -p "$EV"
gh run download "$DBID" -n coord-ops-p9        -D "$EV"
gh run download "$DBID" -n coord-ops-p9-verify -D "$EV"

R="$EV/p9-result.json.sanitized"
W="$EV/p9-wrapper-summary.json.sanitized"
V="$EV/p9-external-verify.json.sanitized"
RESULT="$(jq -r '.result // "MISSING"' "$R")"
EXIT="$(jq -r '.exit_code // -1' "$R")"
OVERALL="$(jq -r '.overall // "MISSING"' "$W")"
H13="$(jq -r '.h13 // "MISSING"' "$V")"
SURV="$(jq -r '.survivor_pids | length' "$V")"

case "$RESULT" in
  PASS)    E=0 ;;
  BLOCKED) E=2 ;;
  *)       E=1 ;;
esac
[ "$EXIT" = "$E" ] || { echo EXIT-INCONSISTENTE; exit 1; }
case "$RESULT:$OVERALL" in
  PASS:PASS)         CLASS=PASS ;;
  BLOCKED:BLOCKED)   CLASS=BLOCKED ;;
  *)                 CLASS=FAIL ;;
esac
[ "$H13" = BLOCKED ] || { echo H13-NAO-BLOCKED; exit 1; }
[ "$SURV" -eq 0 ] || { echo SOBREVIVENTES; exit 1; }
echo "CLASS=$CLASS exit=$EXIT overall=$OVERALL survivors=$SURV"
```

Regras: **PASS** exige `result=PASS`, `overall=PASS`, `exit=0`, artifacts
presentes, `survivor_pids=[]`, paths removidos e as duas aprovações com o SHA
exato; **BLOCKED** é o resultado esperado da 1ª janela (`result=overall=BLOCKED`,
`exit=2`, H13 `BLOCKED`); **FAIL** se qualquer gate falhar ou se faltar/inconsistir
evidência. `UNAVAILABLE` nunca vira `0`; ausência de evidência nunca vira PASS;
`conclusion=failure` do run não é, por si, FAIL.

Arquivar com a classificação: run ID/attempt/head SHA/inputs, os cinco
`.sanitized`, o log `p9-execute.log.sanitized`, a saída da classificação e o
texto das aprovações com o SHA.

## 4. Próximo passo para o mantenedor

1. B revisa focalmente o delta de 58 linhas do workflow nesta branch e certifica
   o **novo SHA** (código P9.6 `aead250c…` inalterado; #88 e #103 intactos).
2. Publicar `P9-OPS-APPROVAL` e `P9-SYNTH-APPROVAL` vinculadas literalmente ao
   novo SHA (`P9-REVIEW` já emitida). Sem `P9-REAL-APPROVAL`.
3. Manter PR #103 para o registro do nome na main; a janela roda com `--ref`
   nesta branch.
4. Operador executa o comando único da §2, classifica pela §3 e arquiva.

Nada disso foi executado. Teto de custo inalterado: 0 USD, `ubuntu-latest`
padrão, sem larger runner, secrets, egress, LLM pago ou POST real.
