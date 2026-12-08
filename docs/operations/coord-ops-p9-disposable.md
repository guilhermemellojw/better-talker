# COORD-OPS/P9.6 — execução descartável do wrapper

**Estado:** implementação consolidada no PR #88 (Draft), pronta para B/P9.7.
**Nenhum workflow foi disparado, nenhum sudo foi executado no notebook, nenhuma
VM foi provisionada, nenhum serviço/piloto foi iniciado e nenhum transporte
real foi usado.**

**Candidato final P9.6:** PR #88, código
`aead250c06be9fec586d31a8fcf72e02df381295` (HEAD documental definido no
comentário externo).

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

## 1.1 Nove ajustes B/P9.5 consolidados

1. `_network_probe` exige `BLOCKED:`; falha de `unshare`/Python vira
   `UNAVAILABLE`, nunca `OBSERVED`.
2. Módulos P9 e dependências entram no `RUNTIME_FILES` do `Harness`; manifesto
   SHA-256 e filhos usam o bundle com `PYTHONPATH`, sem `__file__` do checkout.
3. UIDs do signer/executor vêm de `/proc`/probes observados; ausência vira
   `UNAVAILABLE`; `signer_separate` não usa constantes.
4. Medição inicial antes de H3 e final após H3b/negativos; tráfego soma todos
   os cenários.
5. Auditoria distingue `UNAVAILABLE` de zero real; planos não carregam
   contadores literais.
6. Imports de LLM/OpenCode são metadados; `http_posts` conta apenas tráfego
   HTTP/AF_INET observado; `llm_calls`/`open_code_calls` ficam `UNAVAILABLE` se
   não houver auditoria de chamada.
7. H0/H2 exigem UID/GID, `CapEff=0`, `NoNewPrivs=1`, trust/registry/âncora,
   chave negada e socket `0660` com dono/grupo observados.
8. `overall=BLOCKED` retorna **2**; `PASS=0`, `FAIL=1`.
9. Cleanup copia `p9-driver-summary.json` e `p9-cleanup.json` para `$OUT` antes
   de remover o work root; pós-verifica socket/processos/paths e não apaga
   artefatos preservados.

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
com medição de modo synthetic e `real_transport=false`. O wrapper agora mede
H0/H1/H2 com os valores observados; H3–H10/H3b são hosts/negativos no socket
real; H14 somente medido.

## 6. Autorizações e handoff

- **P9-OPS-APPROVAL:** runner/VM descartável, provedor e teto de infraestrutura.
- **P9-SYNTH-APPROVAL:** signer sintético e piloto.
- **P9-REVIEW:** B/P9.5 (já em andamento).
- **Não solicitadas:** P9-REAL-APPROVAL, POST, credencial real, ADB, deploy ou
  LLM pago.

Quando B publicar P9.5, consolidar os achados em uma única correção focal sobre
o candidato; só então o workflow poderá ser incorporado e, com autorização,
disparado uma vez com o SHA exato. Nenhum dispatch foi feito.
