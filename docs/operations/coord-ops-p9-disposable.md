# COORD-OPS/P9.6-PREP — execução descartável do wrapper

**Estado:** preparação em branch separada. **Nenhum workflow foi disparado,
nenhum sudo foi executado no notebook, nenhuma VM foi provisionada, nenhum
serviço/piloto foi iniciado e nenhum transporte real foi usado.**

**Candidato preservado:** PR #88, HEAD
`c2f9c3b25fcf9273fa7f8bedc5cb83176ac10303` (B/P9.5 em andamento). Esta
preparação **não** altera o PR #88; vive em
`prep/coord-ops-p9.6-disposable` ou como patch local.
**Código P9.6-prep:** `10a1c14fe146c648f8f064370e1da98febb73353`.

## 1. Estratégia

Reutilizar o padrão opt-in da certificação cross-UID, sem repetir G0–G9:

- `workflow_dispatch` exclusivo, sem gatilho em push/PR;
- `certified_sha` 40-hex, checkout exato, `GITHUB_SHA` e `git HEAD` iguais;
- `run_attempt=1`;
- `permissions: contents: read`, sem secrets;
- `ubuntu-latest` padrão, timeout de 15 min;
- toda a árvore sob `sudo -n setsid --wait unshare -n`, não apenas um probe;
- runtime bundle imutável P9 com os módulos novos e manifesto SHA-256;
- evidência sanitizada publicada antes da limpeza;
- limpeza `always()` por marcador de execução e remoção de `WORK_ROOT`/`OUT`;
- resultado distinto **PASS (0) / FAIL (1) / BLOCKED (2)**.

Workflow preparado: `.github/workflows/coord-ops-p9.yml` (não disparado).

## 2. Runtime bundle P9

O wrapper copia os módulos `.py` não-teste para `$WORK_ROOT/p9-runtime`
(diretório 0555, arquivos 0444), grava
`p9-runtime-manifest.json` com SHA-256 e usa essa cópia para:

- clientes de papel (`service-client`);
- probes de identidade;
- signer helper (`coord_ops_p9_pilot.py`).

O serviço continua usando o runtime bundle do `Harness`; o bundle P9 cobre os
módulos novos sem alterar `RUNTIME_FILES` certificado.

## 3. Isolamento e limpeza

- `setsid --wait unshare -n` coloca wrapper, serviço, clientes e signer no
  mesmo network namespace e sessão/process tree.
- `COORD_P9_RUN_ID` é propagado a clientes/probes/signer; o serviço usa
  `COORD_TRUST_RUN_ID` do harness. A limpeza varre `/proc/*/environ` pelos dois
  marcadores e encerra os process groups, depois remove `WORK_ROOT`, `OUT` e
  temporários.
- Nenhuma credencial, chave privada ou path de estado é enviado a logs; a
  sanitização redige paths e blocos de chave privada antes do artifact.
- O executor não recebe `sudo`; os papéis são `setpriv` sob UIDs distintos; o
  signer usa UID próprio e NSS efêmero.

## 4. Custo zero — verificação

- Repositório verificado como **público** (`gh repo view`: `visibility=PUBLIC`,
  `isPrivate=false`).
- Documentação atual do GitHub: standard GitHub-hosted runners em repositórios
  públicos são gratuitos e não consomem a cota de compute; larger runners são
  cobrados. Referência:
  https://docs.github.com/en/billing/managing-billing-for-your-products/managing-billing-for-github-actions/about-billing-for-github-actions
- O workflow usa somente `ubuntu-latest` padrão, sem larger runner, sem secrets,
  sem LLM e com artifact pequeno (summary/logs sanitizados).
- **Condição:** confirmar que não há runner pago/larger runner nem política de
  billing que transforme a execução em custo; qualquer exceção exige
  autorização separada com teto. Nenhum custo foi assumido nesta rodada.

## 5. Interface do workflow

Inputs:

| Input | Regra |
|---|---|
| `p9_full` | booleano; `true` obrigatório para o job |
| `certified_sha` | 40-hex; `GITHUB_SHA`, checkout e HEAD iguais |

Etapas: validar SHA/attempt → checkout exato → setup Python 3.12 → preflight de
ferramentas/UIDs → `--plan` → `--execute` sob `setsid/unshare -n` → sanitizar →
upload artifact → cleanup → resultado final.

Códigos de saída do wrapper/workflow:

| Código | Resultado | Ação |
|---|---|---|
| `0` | PASS | somente se todas as propriedades/gates executados passarem |
| `2` | BLOCKED | pré-condição/gate não observado; não é PASS |
| `1` | FAIL | divergência/erro |

H11 (rollback/quarentena), H12 (falha interna do serviço real), H13 (limpeza
externa da VM) e H15 (OpenCode real) continuam **BLOCKED/fora**; por isso a
primeira execução pode terminar BLOCKED, nunca PASS artificial. H14 só é PASS
com medição de modo synthetic e `real_transport=false`.

## 6. Autorizações e handoff

- **P9-OPS-APPROVAL:** runner/VM descartável, provedor e teto de infraestrutura.
- **P9-SYNTH-APPROVAL:** signer sintético e piloto.
- **P9-REVIEW:** B/P9.5 (já em andamento).
- **Não solicitadas:** P9-REAL-APPROVAL, POST, credencial real, ADB, deploy ou
  LLM pago.

Quando B publicar P9.5, consolidar os achados em uma única correção focal sobre
o candidato; só então o workflow poderá ser incorporado e, com autorização,
disparado uma vez com o SHA exato. Nenhum dispatch foi feito.
