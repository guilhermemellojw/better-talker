# COORD-OPS/P12.14 — Contrato operacional Fedora (SHADOW)

**Data:** 2026-11-30 (atualizado 2026-12-01)
**PR alvo:** #110 (`coord/p12-2-integrated-candidate`) — publicação documental.
**Base:** P12.3 (`docs/reports/2026-11-30-coord-real-p123-preflight-alvo.md`), P12.5 (`docs/reports/2026-11-30-coord-real-p125-runbook-ambiente-experimental.md`), arquitetura de referência: `docs/operations/trust-service-deployment.md`, `coord_trust_service.py`, `coord_trust_service_cli.py`, `coord_ops_p9_wrapper.py`, `coord_ops_p9_runner_boundary.py`, deploy examples (observados em FETCH_HEAD/PR #105).
**Classificação:** **SHADOW / DOCUMENTAL / NÃO EXECUTADO**. Sem aplicar configurações reais, sem sudo, sem provisionar credenciais, sem transmitir dados, sem POST, sem LLM pago.

## 1. Objetivo

Definir critérios verificáveis do contrato operacional Fedora para o ambiente OpenCode experimental/real supervisionado, cobrindo: identidade operador/executor, proteção independente de config/trust store/fonte de revogações (incluindo ancestrais), identificação confiável do artefato e SHA efetivamente executados, atualização/verificação de revogações na fronteira de transmissão, e comportamento fail-closed. Separar garantias de código, pré-condições operacionais e provas pendentes.

## 2. Critérios verificáveis

### C1 — Separação entre identidade do operador e executor

| Critério verificável | Garantia de código | Pré-condição operacional | Prova pendente |
|---|---|---|---|
| Executor não possui identidade administrativa do operador; não pode alterar config, usuários, firewall, serviços, trust store, anchor, registry ou chaves. | Registry/peercred limitam ações por UID; serviço rejeita `consumer_id` autodeclarado; `allow_same_uid=false`. | UIDs/GIDs dedicados distintos (serviço, executor, observer, maintainer, signer, operador/admin). Executor sem sudo/capabilities administrativas. systemd/unit sem `User=root`, `NoNewPrivileges=yes`, `CapabilityBoundingSet=` vazio. | Evidência em host alvo: `id`, `getent`, `systemctl cat`, teste negativo de escrita/sudo pelo executor. |
| Operador/admin não é signer automático nem executor do fluxo real. | Código não assina automaticamente com chave do host; aprovação/revogação são objetos assinados. | Conta admin separada de signer e executor; chave privada do signer fora do executor e idealmente fora do host do agente. | Inventário de contas/chaves; revisão de procedimento operacional; teste negativo de acesso à chave pelo executor/admin não autorizado. |
| Mesma fronteira UID = mesma autoridade. | Design SO_PEERCRED/SCM_CREDENTIALS: UID é fronteira. | Não conceder mesmo UID a papéis não equivalentes; não reutilizar UID do serviço para consumidor. | `getent passwd/group`, registry, testes de rejeição UID duplicado/igual ao serviço. |

### C2 — Proteção independente de config, trust store e fonte de revogações (incluindo ancestrais)

| Ativo | Critério verificável | Garantia de código | Pré-condição operacional | Prova pendente |
|---|---|---|---|---|
| Config (`trust-service.json`) | Arquivo regular, owner esperado, não group/world-writable, ancestrais seguros; carregado por `--config`; não por env do chamador. | `_require_config_file`, `ServiceConfig.prepare`, `coord_trust_service_cli.py` usa `--config`. | `root:bt-coord-trust 0640` (ou equivalente aprovado); dir `/etc/better-talker` com owner/modo controlado; sem ACL permissiva. | `stat`, `namei -l`, `getfacl`, teste negativo de escrita pelo executor, teste de rejeição de config inválida. |
| Trust store (`trust-store.json`) | 0600, owner serviço, regular, ancestrais seguros; fora de escrita do executor. | `_require_private_file`, `TrustStore.load`, validação em `prepare()`. | `bt-coord-trust:bt-coord-trust 0600`; `state_dir 0700`. | `stat/namei/getfacl`; leitura negativa por executor (`PermissionError`, não `FileNotFoundError`). |
| Consumer registry (`consumers.json`) | 0600, owner serviço, regular, ancestrais seguros. | `_require_private_file`, `ConsumerRegistry.from_mapping`, `validate_consumers`. | Mesmo domínio de proteção do state_dir. | Testes negativos de leitura/escrita; rejeição de UID desconhecido/duplicado. |
| Fonte de revogação - ledger | DB/sidecars 0600, owner serviço; revogações assinadas verificadas; revogada efetiva não reautoriza replay. | `coord_ledger.py` tabela `authorization_revocations`, verificação de assinatura/policy, checks antes de reserve/dispatch/complete. | state_dir 0700; sem acesso executor; backup consistente sem restaurar silenciosamente. | Teste de revogação assinada válida, revogação expirada/não válida, replay após revogação. |
| Fonte de revogação - âncora | `anchor.json` fora de `state_dir`, 0700/0600, forward-only; nunca restaurada com ledger antigo. | `anchor_path` validado fora de `state_dir`; `_validate_ancestors`; `RollbackAnchor` quarentena/epoch. | dir anchor separado, fora de backup de ledger; restore procedure documentada. | Teste de anchor dentro de state_dir rejeitado; prova de restore que não rebaixa anchor. |
| Ancestrais | Todos os diretórios ancestrais relevantes não podem ser substituídos/tornados graváveis pelo executor. | `_validate_ancestors` para config/state/anchor/socket conforme código. | Owner/modo de `/`, `/etc`, `/var/lib`, `/run`, dirs pais; sem symlink malicioso; mount options adequadas. | `namei -l` completo; teste de symlink/ancestor writability rejeitado. |

### C3 — Identificação confiável do artefato e SHA efetivamente executados

| Critério verificável | Garantia de código | Pré-condição operacional | Prova pendente |
|---|---|---|---|
| SHA certificado/pretendido é explícito e imutável na janela. | Padrões P9/P12: `certified_sha`/`source_head`/`GITHUB_SHA`/`git rev-parse HEAD` comparados; workflow falha se divergir. | Janela define SHA único; sem reexecução em SHA diferente; run_attempt=1 onde aplicável. | Log/evidência com `CERTIFIED-SHA-OK`, `CHECKOUT-SHA-OK`, `head_sha` == SHA aprovado. |
| Artefato executado corresponde ao SHA certificado. | Harness P9 vincula runtime bundle/manifest SHA-256 ao blob `HEAD:.opencode/scripts/<name>` do SHA certificado; importação e ancestrais verificados. | Execução a partir de checkout/bundle verificado; sem edição local após certificação. | Manifesto SHA-256, `source_head`/`certified_sha` no summary, hashes de artefatos. |
| Identificação do ambiente/runner é registrada. | Workflow registra runner, run_id, attempt, ref, sha. | Runner descartável/padrão aprovado; sem reuso não autorizado. | `github.run_id`, `run_attempt`, `runner.temp`, imagem/labels quando disponíveis. |
| Divergência SHA/artefato => fail-closed. | Workflow/harness aborta em SHA divergente, manifest divergente, checkout divergente. | Operador não ignora falha; sem override manual. | Teste negativo: SHA divergente => `CERTIFIED-SHA-INVALID`/`CHECKOUT-SHA-DIVERGENT`/falha. |

### C4 — Atualização e verificação de revogações na fronteira de transmissão

| Critério verificável | Garantia de código | Pré-condição operacional | Prova pendente |
|---|---|---|---|
| Antes de qualquer transmissão/reserva efetiva, revogação aplicável é verificada no estado atual. | `coord_ledger.py` verifica `authorization_revocations` antes de reserve/dispatch/complete conforme fluxo; `coord_authority_signed.py` verifica assinatura/policy/validade. | Serviço trust com ledger/anchor íntegros; trust store atualizado por procedimento aprovado. | Teste: revogação válida bloqueia transmissão/reserva; evidência de consulta ao ledger. |
| Fonte de revogação não é substituível pelo executor. | Executor não tem acesso a ledger/anchor/trust store/config; peercred+registry. | Permissões/UIDs conforme C1/C2. | Teste negativo de escrita/leitura de ledger/anchor pelo executor. |
| Revogação desatualizada/ausente/divergente na fronteira => bloqueio. | Falha de verificação de assinatura/policy/validade/epoch retorna erro; quarentena/UNKNOWN conforme caso. | Atualização de trust store/revogação por canal autorizado; relógio confiável; NTP/política de tempo definida. | Testes com trust store desatualizado, revogação inválida, anchor atrasada, epoch antiga. |
| `real_transport=false` até autorização separada. | `TransportDisabled`/`real_transport=false` em config e guards. | Config protegida; sem mudança para `true` sem P-REAL-APPROVAL. | `--check`/config mostra `real_transport=false`; tentativa de transmit recusada. |

### C5 — Fail-closed diante de evidência ausente, inválida, desatualizada ou divergente

| Condição | Comportamento exigido | Garantia de código | Pré-condição operacional | Prova pendente |
|---|---|---|---|---|
| Evidência ausente | **BLOCKED/deny**; não converter em PASS. | Checks retornam erro/quarentena; `PermissionError` vs `FileNotFoundError` distinguido em P4. | Coleta de evidência obrigatória; operador não “assume ok”. | Teste com arquivo ausente em cada ativo crítico. |
| Evidência inválida (assinatura, schema, hash, permissão, owner, ancestor, symlink) | **deny/fail-closed**. | Validadores de schema/signature/paths/perms; `_safe_reason` allowlisted. | Arquivos implantados por staging atômico validado. | Testes negativos por classe de invalidez. |
| Evidência desatualizada (anchor atrasada, revogação antiga, SHA divergente, epoch antiga) | **quarantine/deny**; sem rollback silencioso. | RollbackAnchor/quarentena; SHA checks; revogação por digest/epoch. | Backup/restore não rebaixa anchor; janela usa SHA único. | Testes de rollback, epoch antiga, SHA divergente. |
| Evidência divergente (UID/GID/peer/service_id/sha/manifest/path) | **deny/fail-closed**. | Peercred mismatch, service_id mismatch, manifest mismatch, config mismatch. | Registry/config imutáveis para executor. | Testes negativos de divergência. |
| Erro ambíguo de transmissão/ação | **UNKNOWN sem reenvio automático**. | Padrão P10/P12: falha ambígua => UNKNOWN; próxima missão PROPOSED. | Operador não reenvia sem reconciliação. | Teste de ambiguidade com contador HTTP/audit. |

## 3. Garantias de código, pré-condições operacionais e provas pendentes

### 3.1 Garantias de código (referência observada)

- Config por arquivo `--config`; validação de campos/perms/owners/ancestors/symlinks.
- Identidade por `SO_PEERCRED`/`SCM_CREDENTIALS`; `consumer_id` autodeclarado não autoriza.
- `allow_same_uid=false`, `test_mode=false`, `real_transport=false` por design/config.
- Trust store/registry/anchor/ledger validados pelo serviço; revogação assinada verificada; replay histórico não reautoriza.
- Âncora forward-only fora de `state_dir`; quarentena em rollback/atraso.
- Padrões P9/P12: SHA certificado verificado, manifest SHA-256, falha ambígua => UNKNOWN, próxima missão PROPOSED.

### 3.2 Pré-condições operacionais (Fedora, não executadas)

- UIDs/GIDs/contas dedicadas e separadas (serviço, executor, observer, maintainer, signer, operador).
- Árvore de diretórios com owner/modo/ACL corretos, incluindo ancestrais.
- systemd hardening e env controlado; sem sudo para executor.
- Procedimento de backup/restore que nunca rebaixa anchor.
- Relógio confiável e política de atualização de revogações.
- Janela autorizada, SHA único, runner descartável, evidência sanitizada.

### 3.3 Provas pendentes

- Execução em host Fedora alvo com evidência de C1–C5.
- Prova de revogação na fronteira de transmissão real (SHADOW/real autorizado futuro).
- Prova de identificação de SHA/artefato no caminho de deploy real P12.
- Prova de isolamento de rede “somente endpoint autorizado” ponta-a-ponta.
- Prova de separação de chave signer inacessível ao executor no alvo escolhido (A rootless ou B admin mínima).

## 4. Handoff

### Para A (integração/app/contrato de chamada)

- Consumir apenas contrato mínimo da Seção 7 de P12.14/P12.13: socket Unix, peercred, ações por registry, sem env sensível, sem identidade autodeclarada.
- Não assumir `real_transport=true`, same UID, test mode, ou fallback pago.
- Tratar UNKNOWN como não-sucesso; não reenviar automaticamente.
- Exigir evidência de SHA/artefato certificado antes de fluxo real.

### Para B (certificação/revisão)

- Auditar C1–C5 com evidência objetiva; não converter indisponibilidade em PASS.
- Verificar separação código x OS x prova pendente.
- Exigir testes negativos para evidência ausente/inválida/desatualizada/divergente.
- Confirmar publicação documental na PR #110 e que nenhum gate real foi aberto.

### Para S (segurança/operação)

- Validar modelo de identidade (A rootless vs B admin mínima) sem presumir equivalência userns==multi-UID.
- Revisar hardening systemd, ancestrais, ACLs, backup/restore da âncora, rotação/revogação de chaves.
- Definir procedimento de incidente: parar, revogar, preservar evidência, restaurar sem rebaixar anchor, reconciliar UNKNOWN.

## 5. Limites

SHADOW documental. Nenhuma configuração real aplicada, nenhum sudo, nenhuma credencial provisionada, nenhuma transmissão. `P9-REAL-APPROVAL` e qualquer aprovação real permanecem pendentes.
