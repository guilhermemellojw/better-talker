# COORD-OPS/P12.18 — Preflight operacional e plano de homologação Fedora (SHADOW)

**Data:** 2026-12-01
**PR:** #110 (`coord/p12-2-integrated-candidate`)
**SHA de referência:** `fbabe104e9204cc1da055e48ec2c5b0d1fc4c4bf`
**Contratos base:** P12.14 (`docs/reports/2026-11-30-coord-real-p1214-trust-protection-spec.md`), P12.5, P12.3.
**Modo:** SHADOW. Sem sudo, sem criar contas, sem modificar permissões, sem instalar serviços, sem provisionar chaves, sem alterar sistema, sem merge/deploy/dispatch, sem transporte real, sem LLM pago.

## 1. Inventário somente leitura (host alvo: Fedora notebook, observado 2026-12-01)

> Comandos abaixo são **somente leitura**. Executados neste host; evidências com data/hora local.

| Item | Comando read-only | Evidência observada | Classificação |
|---|---|---|---|
| Host/OS/kernel | `hostnamectl --static`; `cat /etc/fedora-release`; `uname -r` | Fedora 45; kernel `7.2.11-300.fc45.x86_64` | OBSERVADO |
| Usuário | `id`; `umask` | `uid=1000(guilherme) gid=1000(guilherme) grupos=...,10(wheel)`; `umask=0022` | OBSERVADO |
| OpenCode | `opencode --version`; `ss -ltnp \| grep opencode` | `v2.4.2`; listeners `127.0.0.1:38809` (serve), `127.0.0.1:49374` (serve --service) | OBSERVADO |
| Cgroup v2/delegação | `stat -fc %T /sys/fs/cgroup`; `cat .../user@1000.service/cgroup.controllers`; `.../cgroup.subtree_control` | `cgroup2fs`; controllers `cpu io memory pids`; subtree `cpu io memory pids` | OBSERVADO |
| Namespaces/ferramentas | `command -v unshare setpriv nsenter mount ssh-keygen bwrap pasta` | todos presentes | OBSERVADO |
| UIDs/GIDs P9 | `getent passwd 65533 65600-65604`; `getent group 65533` | todos FREE/ausentes | OBSERVADO |
| SHA referência | `git cat-file -t fbabe104...` | commit existe localmente | OBSERVADO |
| PR #110 head remoto | `git ls-remote --heads origin coord/p12-2-integrated-candidate` | `fbabe104e9204cc1da055e48ec2c5b0d1fc4c4bf` | OBSERVADO |
| Contrato HTTP autenticado OpenCode | GET `/openapi.json` com credencial aprovada | Não executado (sem credencial) | **NOT TESTED** |
| Estado trust service real | `systemctl status coord-trust-service` / paths `/etc/better-talker`, `/var/lib/better-talker-coord*` | Não inspecionado como serviço instalado; ambiente alvo de produção não configurado | **NOT TESTED / BLOCKED** |
| Regras firewall/nft | `nft list ruleset`, `firewall-cmd --list-all` | Requer root | **BLOCKED** (sem sudo) |

## 2. Matriz C1–C5 (requisito / evidência / prova pendente / verificação)

Legenda: **RO**=somente leitura; **ADMIN-FUTURO**=exige autorização administrativa futura.

### C1 — Separação identidade operador vs executor

| Requisito | Evidência disponível | Prova pendente | Comando de verificação |
|---|---|---|---|
| UIDs dedicados distintos (serviço, executor, observer, maintainer, signer, operador) | P9 UIDs 65533/65600-65604 ausentes no host (RO) | Criar/verificar contas dedicadas no alvo | RO: `getent passwd <uids>; getent group <gids>`. ADMIN-FUTURO: provisionamento de contas. |
| Executor sem sudo/capabilities administrativas | `id` mostra usuário normal; sem sudo usado | Confirmar ausência de sudoers/caps para executor dedicado | RO: `id -u; grep -n <user> /etc/sudoers 2>/dev/null` (pode ser negado); `capsh --print`. ADMIN-FUTURO: auditoria sudoers/polkit. |
| `allow_same_uid=false`, registry limita ações | Garantia de código P12.14; config não implantada | Prova no config/serviço alvo | RO (se config existir): `jq '.allow_same_uid,.test_mode,.real_transport' <config>`. ADMIN-FUTURO: instalar/ler config protegida. |
| Peercred/SCM_CREDENTIALS obrigatório | Garantia de código | Teste negativo UID autodeclarado/divergente | RO: revisão de testes `test_coord_trust_*`. ADMIN-FUTURO: executar teste cross-UID no runner descartável. |

### C2 — Proteção independente config, trust store, fonte de revogações, incluindo ancestrais

| Requisito | Evidência disponível | Prova pendente | Comando de verificação |
|---|---|---|---|
| Config root-owned, não gravável pelo executor | Contrato P12.14; não implantado | Evidência no alvo | RO: `namei -l /etc/better-talker/trust-service.json`; `stat -c '%a %U %G %n' ...`; `getfacl --absolute-names ...` (se instalado). |
| Trust store 0600 owner serviço, ancestrais seguros | Garantia de código `_require_private_file/_validate_ancestors` | Evidência no alvo | RO: `namei -l <state_dir>/trust-store.json`; `stat ...`; teste negativo de leitura como executor (ADMIN-FUTURO). |
| Registry 0600 owner serviço | idem | idem | RO: `namei -l <state_dir>/consumers.json`. |
| Anchor fora de state_dir, 0700/0600, forward-only | Garantia de código; âncora não deve estar em backup de ledger | Evidência no alvo; teste restore não rebaixa | RO: `jq/ls` paths; confirmar `anchor_path` não prefixado por `state_dir`. ADMIN-FUTURO: teste de restore/quarentena. |
| Revogações assinadas verificadas; replay não reautoriza | Garantia de código ledger/authority_signed | Teste negativo com revogação válida/expirada/divergente | RO: revisão testes. ADMIN-FUTURO: executar suíte cross-UID/harness em runner descartável. |
| Ancestrais protegidos | `_validate_ancestors` no código | `namei -l` completo em todos os paths críticos | RO: `namei -l /etc/better-talker /var/lib/better-talker-coord /var/lib/better-talker-coord-anchor /run/better-talker-coord`. |

### C3 — Identificação confiável do artefato e SHA efetivamente executados

| Requisito | Evidência disponível | Prova pendente | Comando de verificação |
|---|---|---|---|
| SHA certificado explícito e único | P12.18 referencia `fbabe104e9204cc1da055e48ec2c5b0d1fc4c4bf`; PR #110 head remoto observado | Vincular SHA à janela de homologação aprovada | RO: `git rev-parse HEAD`; `git ls-remote ...`; `gh pr view 110 --json headRefOid`. |
| Artefato corresponde ao SHA | Padrão P9: manifest SHA-256 ao blob HEAD | Gerar/verificar manifest no runner descartável | RO: `git cat-file -e fbabe104^{commit}`. ADMIN-FUTURO/janela: executar harness com `--certified-sha`. |
| Divergência SHA/artefato => fail-closed | Padrão P9 workflow/harness | Teste negativo | RO: revisão workflow/harness. ADMIN-FUTURO: dispatch controlado com SHA divergente deve falhar. |
| Identidade runner/ambiente registrada | Padrão P9 logs | Evidência na execução | RO após execução: verificar `run_id`, `run_attempt`, `head_sha`, `certified_sha`. |

### C4 — Atualização e verificação de revogações na fronteira de transmissão

| Requisito | Evidência disponível | Prova pendente | Comando de verificação |
|---|---|---|---|
| Revogação verificada antes de reserve/dispatch/transmit | Garantia de código ledger/authority | Teste no harness/serviço | RO: inspeção código/testes. ADMIN-FUTURO: execução cross-UID/harness. |
| Fonte de revogação não substituível pelo executor | C1/C2 | Prova de permissão no alvo | RO: `namei -l`/`stat`. ADMIN-FUTURO: teste negativo sob UID executor. |
| Desatualizada/ausente/divergente => bloqueio | Fail-closed por código | Testes negativos | ADMIN-FUTURO: injetar revogação ausente/inválida/epoch antiga em ambiente descartável. |
| `real_transport=false` | Contrato P12.14/P12.5; P9.30 comprovou em sintético | Prova no ambiente real/shadow alvo | RO: `jq .real_transport config` se existir. ADMIN-FUTURO: `--check` do serviço; teste `transmit` recusado. |

### C5 — Fail-closed evidência ausente/inválida/desatualizada/divergente

| Requisito | Evidência disponível | Prova pendente | Comando de verificação |
|---|---|---|---|
| Ausente => BLOCKED/deny | Código distingue PermissionError/FileNotFoundError; P9/P12 | Testes por ativo crítico | RO: revisão. ADMIN-FUTURO: testes negativos no alvo. |
| Inválida (assinatura/schema/hash/perms/owner/ancestor/symlink) => deny | Validadores no código | Testes negativos | ADMIN-FUTURO: harness/suite descartável. |
| Desatualizada/divergente (SHA, epoch, anchor, revogação) => quarantine/deny | Anchor forward-only; SHA checks | Testes negativos | ADMIN-FUTURO: restore/rollback controlado em descartável. |
| Ambiguidade transmissão => UNKNOWN sem reenvio automático | Padrão P10/P12 | Teste de ambiguidade | RO: testes existentes. ADMIN-FUTURO: cenário controlado com contador auditável. |

## 3. Alternativas: rootless vs administração mínima

| Dimensão | A. Rootless (userns/netns/cgroup delegada) | B. Administração mínima (UIDs/GIDs reais, setpriv/sudo limitado) |
|---|---|---|
| **Identidade** | UIDs mapeados em userns; **não equivale** a separação operacional de UIDs reais. | UIDs/GIDs reais distintos; mais próximo do P9 certificado. |
| **C1** | Parcial: processo isolado, mas DAC do host segue UID real 1000; não comprova separação operador/executor real. | Forte: executor UID real sem sudo, sem acesso a arquivos do signer/serviço. |
| **C2** | Parcial: arquivos podem ser protegidos por dirs 0700 do usuário, mas mesmo UID real pode acessar; ancestrais do host não isolados por userns. | Forte: chown/chmod por UID real; ancestrais validados; executor sem leitura. |
| **C3** | Igual (depende de git/SHA/manifest). | Igual. |
| **C4/C5** | Lógica de código igual; fronteira operacional mais fraca se executor compartilha UID real com dono dos segredos. | Mais forte para proteção de segredos e revogação. |
| **Sudo/admin** | Não requer sudo para namespaces/cgroups delegadas. | Requer sudo limitado para criar contas/dirs/perms e lançar setpriv. |
| **Risco operacional** | Baixo no host; alto risco de falsa confiança se aceito como equivalente. | Médio no host (mudança persistente); mitigável com rollback documentado. |
| **Uso recomendado** | Preflight/POC técnico, evidência de mecânica, **nunca** como certificação equivalente a P9. | Homologação operacional séria / piloto real, após aprovação humana. |

**Decisão:** default = **B para homologação operacional**; A apenas para POC com risco residual explicitamente aceito e não certificado.

## 4. Plano: teste Cross-UID descartável no SHA certificado

**SHA alvo:** `fbabe104e9204cc1da055e48ec2c5b0d1fc4c4bf` (referência).
**Modo:** workflow/runner descartável, SHADOW sintético, `real_transport=false`, sem credenciais reais.

| Passo | Tipo | Comando/ação proposta | Evidência esperada | Go/No-Go |
|---|---|---|---|---|
| 4.1 Confirmar SHA | RO | `git ls-remote origin coord/p12-2-integrated-candidate`; `gh pr view 110 --json headRefOid` | SHA == fbabe104 ou SHA aprovado substituto | No-Go se divergente |
| 4.2 Confirmar CI verde no SHA | RO | `gh run list -R guilhermemellojw/better-talker --commit fbabe104...` | coord-python/roadmap success | No-Go se failure pendente |
| 4.3 Verificar ausência de execução prévia sob autorização | RO | `gh run list --workflow coord-ops-p9.yml --json headSha` | sem run no SHA/autorização | No-Go se já executado |
| 4.4 Aprovação humana | ADMIN-FUTURO (autorização) | emitir `P9-OPS-APPROVAL` + `P9-SYNTH-APPROVAL` vinculados ao SHA | comentário/registro aprovado | No-Go sem aprovação |
| 4.5 Dispatch único | ADMIN-FUTURO (dispatch autorizado) | `gh workflow run coord-ops-p9.yml --ref ... -f p9_full=true -f certified_sha=...` | 1 run, attempt 1 | No-Go se ambiguo/retry |
| 4.6 Coleta evidência | RO | `gh run download ...`; `sha256sum` | artifacts sanitizados, hashes | No-Go se ausente/divergente |
| 4.7 Classificação | RO | aplicar C1-C5/Cross-UID; não converter indisponível em PASS | relatório BLOCKED/PASS por critério | No-Go se algum critério crítico indisponível |

**Proibido neste plano:** sudo local, criar contas no notebook, provisionar chaves reais, transmitir dados, `real_transport=true`.

## 5. Procedimento de identificação e proteção do artefato executado

| Controle | Tipo | Procedimento | Evidência |
|---|---|---|---|
| Identidade do SHA | RO | Fixar `certified_sha` 40-hex; comparar com `GITHUB_SHA`, `git rev-parse HEAD`, `headRefOid`. | Log `CERTIFIED-SHA-OK`, `CHECKOUT-SHA-OK`. |
| Manifesto de artefatos | RO/janela | Gerar SHA-256 dos scripts/blobs executados; vincular a `HEAD:<path>` do SHA certificado. | `runtime_bundle`/manifest no summary sanitizado. |
| Imutabilidade de execução | ADMIN-FUTURO | Runner descartável; checkout exato; sem edição pós-checkout; `persist-credentials:false`. | Workflow YAML + logs. |
| Proteção local de evidência | RO | Armazenar evidências em dir dedicado; `sha256sum`; não incluir segredos. | `sha256sum` listado no relatório. |
| Divergência | RO | Qualquer mismatch SHA/manifest/checkout => abortar, classificar FAIL/BLOCKED conforme caso. | Exit code/log. |

## 6. Procedimento de verificação da fonte operacional de revogações

| Aspecto | Tipo | Procedimento | Evidência |
|---|---|---|---|
| Localização | RO | Confirmar `trust_store_path`, `consumer_registry_path`, `anchor_path` no config; anchor fora de `state_dir`. | `jq` read-only; `realpath`/comparação de prefixo. |
| Permissões/ancestrais | RO | `namei -l` em config/state/anchor/socket; `stat`; `getfacl` se disponível. | Sem group/world-write; owners corretos; ancestrais não graváveis pelo executor. |
| Atualização de revogação | ADMIN-FUTURO | Publicar revogação assinada pelo canal autorizado; serviço verifica assinatura/policy/digest/validade antes de efetivar. | Registro em ledger `authorization_revocations`; status rejeitado após revogação. |
| Rollback | ADMIN-FUTURO | **Nunca** restaurar anchor para trás. Restaurar ledger/state somente com anchor mais nova/independente e procedimento de quarentena/reconciliação. | Evidência de quarentena, nova epoch assinada, UNKNOWN preservados. |
| Proteção de ancestrais | RO/ADMIN-FUTURO | Verificar owner/modo de todos os dirs pais; impedir symlink/hardlink; staging atômico para updates. | `namei -l`, testes negativos de symlink/writable ancestor. |
| Fail-closed | RO | Revogação ausente/inválida/desatualizada/divergente => deny/quarantine; sem PASS. | Testes negativos. |

## 7. Checklist autorização humana, parada de emergência, reconciliação UNKNOWN

### 7.1 Autorização humana (antes de qualquer janela)

- [ ] SHA certificado identificado e CI verde.
- [ ] Escopo SHADOW explícito: `real_transport=false`, sem POST, sem credenciais reais, sem LLM pago.
- [ ] Alternativa escolhida (A rootless ou B admin mínima) com risco residual aceito por escrito.
- [ ] Se B: sudo limitado/comandos exatos/rollback aprovados.
- [ ] Run-id, janela, timeout, teto de custo, responsável.
- [ ] Aprovação vinculada ao SHA; consumida por uma única execução.
- [ ] Critério de aborto definido.

### 7.2 Parada de emergência

| Gatilho | Ação imediata | Tipo |
|---|---|---|
| Divergência de SHA/manifest | Abortar; não executar | RO/operacional |
| `real_transport` != false / POST detectado | Abortar; quarentena; preservar evidência | operacional |
| Evidência ausente/inválida/divergente | Fail-closed BLOCKED | operacional |
| Ambiguidade de transmissão/resultado | Marcar UNKNOWN; parar reenvio | operacional |
| Suspeita de comprometimento de chave/config/socket | Parar serviço; revogar; preservar logs/anchor; não restaurar anchor para trás | ADMIN-FUTURO |

### 7.3 Reconciliação UNKNOWN

1. Não reenviar automaticamente.
2. Coletar evidência autenticada: ledger, recibos, counters HTTP/audit, logs sanitizados.
3. Classificar: não enviado / enviado sem recibo / recebido sem confirmação / divergente.
4. Somente após evidência suficiente: reconciliar para estado terminal ou manter UNKNOWN.
5. Próxima missão permanece `PROPOSED` até reconciliação e nova autorização.

## 8. Plano do primeiro piloto (uma missão, baixo impacto, transporte real desabilitado)

| Item | Definição |
|---|---|
| Objetivo | Validar cadeia operacional C1–C5 em SHADOW com uma missão sintética/de baixo impacto. |
| SHA | `fbabe104e9204cc1da055e48ec2c5b0d1fc4c4bf` ou SHA certificado aprovado subsequente. |
| Missão | Uma única missão de baixo impacto, pré-definida, sem efeito externo; payload sintético/benigno. |
| Transporte | `real_transport=false`; nenhuma transmissão real; POST real proibido. |
| Modelo | Somente ID `*-free` aprovado; sem fallback pago; teto `US$ 0,00`. |
| Identidade | Papéis executor/signer/observer separados conforme alternativa aprovada; sem same UID. |
| Evidência | Manifest SHA, logs sanitizados, cgroup/process scan, verificação de revogação, resultado UNKNOWN/PASS/BLOCKED por critério. |
| Critério de sucesso | Todos C1–C5 aplicáveis com evidência objetiva; nenhum critério crítico BLOCKED por falta de controle; zero POST real; zero custo. |
| Critério de parada | Qualquer falha fechada, divergência, ambiguidade não reconciliada, ou sinal de transporte real. |
| Saída | Relatório com hashes, classificação por critério, próxima missão `PROPOSED` apenas. |

## 9. Aprovação objetiva (Go/No-Go)

**GO** apenas se: SHA certificado + CI verde + autorização humana vinculada; C1–C5 têm evidência ou plano de prova aprovado; alternativa A/B explicitamente aceita; `real_transport=false`; allowlist free + teto zero; rollback/stop/UNKNOWN definidos.
**NO-GO/BLOCKED** se: SHA divergente, prova pendente crítica, sudo/credencial/transporte real necessário sem aprovação, evidência ausente/inválida/desatualizada/divergente, ou userns tratado como equivalente a multi-UID real.
