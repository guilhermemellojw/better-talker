# Métricas dos cortes P0 — automação dos agentes (P54)

Baseline registrado em 26/12/2026 (missão M2), antes do corte de contexto
(M3/M4). Objetivo: medir o ganho dos cortes P0 com números, não achismo —
sem telemetria nova, sem dashboard, sem script. Se a medição virar projeto,
ela vira o próximo vazamento.

## Método de medição

Três números por missão, coletados nas próprias missões reais:

| Métrica | Como medir |
|---|---|
| **Tokens de recuperação/missão** | Somar os bytes dos docs de leitura obrigatória da sessão ÷ 4 ≈ tokens. Para o supervisor S: os 5 docs do manifesto. Para A–E: a lista do handoff. Registrar também os tokens totais da sessão quando o host expuser. |
| **Chamadas de recuperação** | Contar as chamadas de leitura de contexto antes da primeira ação útil da missão (páginas do manifesto, reads de docs). Contagem manual no relatório da missão. |
| **Execuções de CI por PR** | Na aba Actions (ou `gh run list --branch <branch>`): contar runs por workflow por SHA. |

## Baseline (antes dos cortes)

Medido no clone na main `797f04f` e no GitHub, em 26/12/2026:

| Item | Baseline |
|---|---|
| Supervisor S — docs de governança relidos por retomada | 5 docs, **107 KB, ~27 mil tokens** |
| Supervisor S — tamanho da página de recuperação | **16 linhas** (`CONTEXT_PAGE_MAX_LINES`, `coord_checkpoint.py:43`) |
| Supervisor S — chamadas de recuperação por retomada | **~55 chamadas** sequenciais antes de raciocinar |
| Agentes A–E — leitura obrigatória por retomada | **~144 KB, ~36 mil tokens** (o revisor paga de novo) |
| CI antes da M1 — `coord-python` | **2× por SHA** em PR (push + pull_request; evidência: PR #119, duas execuções success) |
| CI antes da M1 — `android-build` | **2× por SHA** em PR (push em todas as branches + pull_request) |

## Medição da M1 (corte de CI)

PR #120, conferido em 26/12/2026 via check runs do GitHub: **4 checks, um
de cada** — sem duplicata por SHA. A primeira execução do `coord-python`
falhou num teste que exigia o gatilho `push` removido pela M1; a asserção foi
atualizada para o novo conjunto de gatilhos e o PR fechou verde.

| Check | Resultado final |
|---|---|
| `coord-python` | success |
| `host-only` | success |
| `build-apk` | success |
| Cross-UID descartável (manual, SHA certificado) | skipped (esperado: é manual) |

Evidência posterior do efeito da M1: os PRs #124 (kernel, docs) e #125
(checkpoint) dispararam só **um** `coord-python` cada, sem duplicata e sem
`build-apk`/`host-only` em PR de docs.

## Registro de missões

Uma linha por missão medida:

| Data | Missão | Agente | Tokens de recuperação | Chamadas de recuperação | Runs de CI por SHA | Tempo até primeira ação útil |
|---|---|---|---|---|---|---|
| 2026-12-26 | M1 — CI enxuto (PR #120) | coordenação | — | — | 1× por workflow (4 checks, sem duplicata) | — |
| 2026-12-26 | M2 — baseline de métricas (PR #121) | coordenação | ~27 mil (S) / ~36 mil (A–E) | ~55 (S) | 2× (branch da main antiga) | — |
| 2026-12-26 | D-013 — pool de modelos gratuitos (PR #122) | coordenação | — | — | 2× (branch da main antiga) | — |
| 2026-12-26 | M3 — kernel v1 (PR #124) | coordenação | ~3,7 mil (kernel) | 1 leitura | 1× `coord-python` | — |
| 2026-12-26 | M4 — cache por hash / `--kernel` (PR #125) | coordenação | ~3,7 mil + hashes | 1 chamada `--kernel` | 1× `coord-python` | — |
| 2026-12-26 | M5 — remediar e fechar o P0 (este PR) | coordenação | ~3,7 mil (kernel medido) | 1 chamada `--kernel` | 1× esperado | — |

## Antes/depois (medido na M5, 26/12/2026)

Medição na main `ca442c6` (pós M1–M4 mergeadas), no clone local:

- `docs/operations/AGENT_KERNEL.md`: **14.800 bytes ≈ 3.700 tokens**
  (bytes ÷ 4), dentro da meta de 2–4 mil tokens.
- Os 5 docs de governança hoje somam 110.832 bytes (~27,7 mil tokens) —
  o baseline continua existindo como fonte, mas saiu da leitura integral
  obrigatória: entra só a seção que a missão exige, pelo mapa do kernel.
- Páginas de recuperação integral dos 5 docs: **57 páginas** no limite
  antigo (16 linhas) → **14 páginas** no limite novo (200 linhas, teto de
  10.000 bytes mantido). No fluxo novo, a retomada nem pagina: é **1
  chamada** `--kernel` (kernel + hash por documento + resumo de seções);
  documento com hash inalterado não é relido, e página faltante é pedida
  seletivamente (`--context-page N`), sem reiniciar a recuperação.
- Testes do modo kernel: 5/5 verdes localmente
  (`test_coord_checkpoint_kernel.py`), incluindo hash inalterado = sem
  releitura e hash mudado = só aquele documento.
- Limitação da medição: neste ambiente o `gh` não está autenticado, então
  o `--kernel` real retornou `commit não recuperado` (falha segura, sem
  inventar contexto); a prova do comportamento changed/unchanged veio dos
  testes e do modo `--fixture`. A primeira retomada real no Fedora, com
  `gh` autenticado, confirma o ciclo completo.

| Métrica | Antes (baseline) | Depois (M5) | Ganho |
|---|---|---|---|
| Tokens de recuperação — supervisor S | ~27 mil | ~3,7 mil (kernel) + sob demanda | **−86%** |
| Tokens de recuperação — agentes A–E | ~36 mil | ~3,7 mil (kernel) + sob demanda | **−90%** |
| Chamadas de recuperação — supervisor S | ~55 | 1 (`--kernel`) + páginas seletivas só do que mudou | **−98%** no caso sem mudança |
| Páginas de leitura integral (se pedida) | 57 | 14 | −75% |
| Runs de CI por SHA — `coord-python` | 2× | 1× (PRs #120, #124, #125) | −50% |
| Runs de CI por SHA — `android-build` | 2× | 1× (PR #120; ausente em PR de docs) | −50% |

## Fechamento do P0

Provado com número, em 26/12/2026, com M1–M5 mergeadas (PRs #120, #121,
#122, #124, #125 e este):

- CI sem duplicata por SHA e sem suíte completa em PR de docs.
- Retomada de agente em leitura única de ~3,7 mil tokens, contra 27–36 mil
  de releitura integral; gates duros preservados no kernel, com mapa para
  os documentos completos sob demanda.
- Cache por hash: segunda retomada sem mudança de docs = kernel + hashes,
  zero releitura integral; recuperação seletiva por página.
- Estratégia de modelos Free First com pool de todos os gratuitos e rotação
  registrada (D-013), sem lista cravada.

Fica para depois (P1, decisão do mantenedor):

- **Despachante no Fedora**: processo que lê a fila de missões, abre a
  sessão do agente certo na worktree certa e entrega a missão montada —
  agora barato de rodar, com kernel e cache no lugar.
- **Troca automática de modelo** ao atingir limite, inclusive no meio de
  uma tarefa, usando o pool da D-013 (hoje a troca é manual).
- **Um coordenador só** e QA proporcional ao risco, no lugar dos dois
  coordenadores e da revisão em camadas.
- Prova de operação do piloto: sessão real com modelo do pool recebendo
  missão e devolvendo resultado; entrega exatamente-uma-vez continua sem
  prova, e `UNKNOWN` segue bloqueando reenvio cego.
