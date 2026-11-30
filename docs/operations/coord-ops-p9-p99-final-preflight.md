# COORD-OPS/P9.11 — final fix (revisão de P9.9 para parecer P9.10)

**Estado:** correção focal de F1–F4 do parecer B/P9.10
(`issuecomment-7262912232`). **Nenhum dispatch, merge, reescrita de branch
compartilhada, sudo no notebook, POST real, deploy, credencial real ou LLM pago.**
**Atualização P9.23 (2026-11-30):** a enumeração global de `/proc` descrita
abaixo é histórica e foi substituída no delta P9.23 pela fronteira cgroup v2
dedicada e pelo preflight das probes. A autorização P9.21 foi consumida; este
branch não tem autorização para `workflow_dispatch`. Não usar o exemplo de
dispatch da §2 sem novo parecer/autorizações vinculadas a um novo SHA.
PR #88 permanece em `3dd5151a6c729521110a3866338d89a6ca290ba8`; código P9.6
`aead250c…` inalterado. 754 testes e certificação 106/106 não repetidos.

**Veredito:** `NO-GO` no SHA `56226ac0…`. Com **F1–F3** fechados e revisão focal
de B sobre o delta corretivo, o candidato executável passa a ser o HEAD da
branch `ops/coord-ops-p9-p99-final-preflight` (reportado diretamente a B). F4 é
sequência de integração decidida por C e **não bloqueia** a execução
(esclarecimento P9.10, `issuecomment-7262931842`). PR #103 permanece em
`4f3f1931694b8c2bd8833c2dee31f5c40aac0ddd` para registro do workflow na main;
#105 permanece como candidato executável. Nenhum dos dois foi alterado.

## 1. F1 — evidências confiáveis (tri-state, sem falso zero; versão histórica)

A pós-verificação roda dentro do job, `if: always()`, depois da limpeza, sob
`sudo -n python3`. A leitura de paths agora usa **`os.lstat`**:

- `FileNotFoundError` → `removed = True` (ausência comprovada);
- qualquer outro `OSError` (permissão, `ENOTDIR`, `ELOOP`, …) → `removed = None`
  (`UNAVAILABLE` no JSON), **nunca** `false`/`0`;
- entrada existente → `removed = False`.

A verificação de processos segue o mesmo princípio: `os.listdir('/proc')` e cada
`open('/proc/<pid>/environ')` são instrumentados. Erro de leitura relevante
produz `process_scan.status = "UNAVAILABLE"` com `unreadable_pids`; somente com
todas as leituras bem-sucedidas o status é `"OBSERVED"`. Um `environ`
inacessível **não** é contado como "sem sobreviventes".

O artifact `p9-external-verify.json.sanitized` contém apenas inteiros,
booleanos/nulos e nomes de erro — nenhum path ou credencial —, é gravado `0644`
e publicado como `coord-ops-p9-verify` (`if-no-files-found: error`, 7 dias).
**H13 continua `BLOCKED`**: evidência não converte estado.

## 2. RUN_ID inequívoco (inalterado, validado)

`gh workflow run` não devolve ID; `gh run list --limit 1` pode capturar dispatch
anterior. Usar diferença de conjuntos e validar o run:

```bash
set -euo pipefail
REF=ops/coord-ops-p9-p99-final-preflight
WF=coord-ops-p9.yml
API=repos/guilhermemellojw/better-talker
SHA="$(git ls-remote origin "refs/heads/$REF" | awk '{print $1}')"
: "${P9_OPS_APPROVAL:?}"   # deve ser literalmente $SHA
: "${P9_SYNTH_APPROVAL:?}" # deve ser literalmente $SHA
[ "$P9_OPS_APPROVAL" = "$SHA" ] || { echo OPS-DIVERGENTE; exit 1; }
[ "$P9_SYNTH_APPROVAL" = "$SHA" ] || { echo SYNTH-DIVERGENTE; exit 1; }
gh api "$API/contents/.github/workflows/$WF?ref=main" >/dev/null
gh api "$API/contents/.github/workflows/$WF?ref=$SHA" >/dev/null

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
echo "RUN_ID=$RUN_ID"
```

## 3. F2/F3 — classificação por evidência, com validação de estrutura e tipos

`gh run watch "$DBID"` **sem** `--exit-status` (o passo final faz `exit 2` para
`BLOCKED`, o que torna o `conclusion=failure` e faz `--exit-status` devolver 1).

```bash
set -euo pipefail
EV=/tmp/p9-evidence-$DBID
mkdir -p "$EV"
gh run download "$DBID" -n coord-ops-p9        -D "$EV"
gh run download "$DBID" -n coord-ops-p9-verify -D "$EV"
python3 - "$EV" "$RUN_ID" <<'PY'
import json, os, sys
ev, expected_run_id = sys.argv[1:3]

def load(name):
    path = os.path.join(ev, name)
    if not os.path.isfile(path):
        raise SystemExit("EVIDENCIA-AUSENTE " + name)
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)

def require(ok, why):
    if not ok:
        raise SystemExit("INVALIDO " + why)

r = load("p9-result.json.sanitized")
w = load("p9-wrapper-summary.json.sanitized")
v = load("p9-external-verify.json.sanitized")
require(all(isinstance(x, dict) for x in (r, w, v)), "estrutura")
result = r.get("result")
exit_code = r.get("exit_code")
overall = w.get("overall")
require(result in ("PASS", "BLOCKED", "FAIL"), "result")
require(type(exit_code) is int, "exit_code")
require(overall in ("PASS", "BLOCKED", "FAIL"), "overall")

# F3: identidade do run conferida também na classificação externa.
require(v.get("run_id") == expected_run_id, "run_id")
require(v.get("work_root_matches_run_id") is True, "work_root_matches_run_id")
require(v.get("h13") == "BLOCKED", "h13")
# P9.19: identidade persistente precisa ser observada e válida no runner.
require(v.get("identity_observed") is True, "identity_observed")
boundary = v.get("boundary")
require(isinstance(boundary, dict)
        and boundary.get("backend") == "cgroup-v2"
        and boundary.get("status") == "OBSERVED",
        "dedicated_cgroup_boundary")

surv = v.get("survivor_pids")
require(isinstance(surv, list) and all(type(p) is int for p in surv)
        and not surv, "survivor_pids")
scan = v.get("process_scan")
require(isinstance(scan, dict)
        and scan.get("backend") == "cgroup-v2"
        and scan.get("status") == "OBSERVED"
        and scan.get("finding") == "ABSENCE_PROVEN"
        and scan.get("insufficient_evidence") == [],
        "process_scan")

# F2: os três paths_removed devem ser True; false/null/ausente => FAIL.
paths = v.get("paths_removed")
require(isinstance(paths, dict), "paths_removed")
for key in ("work_root", "home", "tmp"):
    require(paths.get(key) is True, "paths_removed." + key)

require(exit_code == {"PASS": 0, "BLOCKED": 2, "FAIL": 1}[result],
        "exit_code inconsistente")
if result == "PASS" and overall == "PASS":
    classification = "PASS"
elif result == "BLOCKED" and overall == "BLOCKED":
    classification = "BLOCKED"
else:
    classification = "FAIL"
print("CLASS=%s exit=%d overall=%s run_id=%s survivors=0"
      % (classification, exit_code, overall, expected_run_id))
PY
```

Regras: **PASS** exige `result=PASS`, `overall=PASS`, `exit=0`, estrutura
válida, `boundary.backend=cgroup-v2/status=OBSERVED`,
`process_scan=OBSERVED/finding=ABSENCE_PROVEN`,
`insufficient_evidence=[]`, `survivor_pids=[]`, os três `paths_removed=true`,
`work_root_matches_run_id=true`, `run_id` igual ao esperado e as duas aprovações
com o SHA exato. **BLOCKED** é o esperado na 1ª janela (`result=overall=BLOCKED`,
`exit=2`, H13 `BLOCKED`). **FAIL** se qualquer campo estiver ausente, `null`,
`false`, com tipo errado ou inconsistente. `UNAVAILABLE` nunca vira `0`;
`conclusion=failure` do run não é FAIL por si.

## 4. F4 — fora do escopo corretivo (sequência de integração)

B esclareceu (`issuecomment-7262931842`): o conflito add/add entre #103 e #105
**não bloqueia a execução** se #103 registrar o workflow na main e a janela usar
`--ref` no SHA de #105. A consolidação dos dois PRs é decisão de C, não
requisito do piloto. Nenhuma alteração foi feita em #103, #105 ou #88 nesta
rodada; nenhum merge, rebase ou reescrita de branch compartilhada.

## 5. Validação focal (positiva e negativa)

Executada localmente contra o código exato do workflow e do classificador
acima, sem dispatch:

| Bloqueador | Caso positivo | Caso negativo |
|---|---|---|
| F1 | paths inexistentes → `True`; `environ` legível → `OBSERVED` | `PermissionError` em `lstat` → `None` (não `False`); `environ` ilegível → `UNAVAILABLE` com `unreadable_pids` |
| F2 | `paths_removed` com três `true` → classificação calculada | `false`, `null` ou campo ausente → `INVALIDO paths_removed.*`; tipo errado → `INVALIDO` |
| F3 | `run_id` igual ao esperado e `work_root_matches_run_id=true` → OK | `run_id` divergente ou `work_root_matches_run_id=false/null` → `INVALIDO` |

Resultados detalhados no comentário de entrega a B.

## 6. Próximo passo

B revisa somente o delta corretivo e certifica o HEAD final. **Antes de qualquer
dispatch**, o mantenedor deve publicar `P9-OPS-APPROVAL` e `P9-SYNTH-APPROVAL`
vinculadas literalmente a esse SHA (`P9-REVIEW` já emitida; sem
`P9-REAL-APPROVAL`). A janela roda com `--ref` no candidato executável #105;
operador executa §2, classifica §3 e arquiva. C decide a consolidação futura
dos PRs (F4).

Teto de custo inalterado: 0 USD, `ubuntu-latest` padrão, sem larger runner,
secrets, egress, LLM pago, POST real ou deploy.
