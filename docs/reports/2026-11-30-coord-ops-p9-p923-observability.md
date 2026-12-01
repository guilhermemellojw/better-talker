# COORD-OPS/P9.23 — fechamento da observabilidade operacional

**Baseline:** `b94e388ad5f29709bc138ff4c45de4226a931ed8` (PR #105, Draft).
**Parecer:** B/P9.22, `issuecomment-7285518606`.
**Escopo:** diagnóstico das probes e fronteira de processos, somente offline.
**Sem `workflow_dispatch`, retry, execução sintética, merge, deploy, POST real,
credenciais reais, Android, sudo no notebook ou LLM pago.** H3–H10 do parecer
anterior são preservados; não há recertificação deles neste delta.

## F1 — diagnóstico das probes e identidade efetiva

P9.22 não contém o `stderr` nem o código de retorno das cinco probes. Portanto,
a hipótese de falta de `CAP_SYS_ADMIN` **continua não comprovada**; o resultado
anterior `RuntimeError` sozinho não identifica a syscall que falhou.

### Alterações versionadas

- `Probe` preserva por papel: `returncode`, `stage`, erro tipado e
  `stderr_sanitized` limitado a 2.000 caracteres. O sanitizador remove paths
  temporários/checkout e material PEM; não publica ambiente ou credenciais.
- Marcadores separam `unshare_mount_namespace`, `mount_passwd`, `mount_group`,
  `uid_transition` e `identity_probe_execution`. Falha do `unshare` antes de o
  shell começar fica identificada como `unshare_mount_namespace`; os demais
  estágios apontam o comando em execução.
- Ordem confirmada pelo código, sem alegar resultado no runner:
  **root → `unshare -m`/propagation private → bind de passwd/group sintéticos
  como root → `setpriv`/UID+GID → Python de identidade**. Os binds são
  estritamente no mount namespace privado. `setpriv` não precede o `mount`.
- A medição lê os campos real e efetivo de `Uid`/`Gid` em `/proc/self/status`.
  `signer_separate` só fica `OBSERVED` se o EUID do executor for exatamente
  `65600`, o do signer exatamente `65604`, e ambos forem distintos. Identidade
  medida divergente ⇒ `FAIL`; probe ausente/falha ⇒ `UNAVAILABLE`.
- A propriedade de acesso à chave não é inferida dos UIDs declarados: só pode
  ser observada quando ambas as probes válidas demonstram EUID esperado e o
  executor recebe `PermissionError` enquanto o signer lê a chave. Erro,
  `RuntimeError` ou `UNAVAILABLE` não viram `PASS`.
- Novo `probe-preflight` exercita a mesma cadeia antes de iniciar o piloto:
  mount namespace, os dois bind mounts, transição para `65600:65533`, NSS,
  EUID/EGID, `NoNewPrivs=1` e `CapEff=0`. Um resultado diferente de
  `OBSERVED` interrompe o job antes do wrapper. O artifact de preflight contém
  código de retorno, etapa e stderr redigido.

Isso permite que uma execução **futura e autorizada** determine se houve
`EPERM` em `unshare`, falha de bind ou falha de `setpriv`; esta alteração não
afirma qual deles ocorreu no run P9.21.

## F2 — fronteira dedicada e provisionamento

A enumeração ampla de `/proc` (que em P9.21 encontrou 134 `environ` ilegíveis)
foi removida do workflow. Não há exclusão por PID, heurística de `cmdline`,
marcador, sessão ou PGID.

`.opencode/scripts/coord_ops_p9_runner_boundary.py` implementa uma cgroup v2
exclusiva `coord-ops-p9-<RUN_ID>`:

1. O helper root-only confirma mount cgroup v2, `cgroup.procs`, `cgroup.events`
   e `cgroup.kill`; cria somente a cgroup do run em modo `0700`, sem habilitar
   controladores ou delegar acesso.
2. Um processo de preflight descartável é movido para a cgroup e removido;
   membership, `populated` e permissões são verificados antes de o piloto
   começar. Falha deixa o piloto sem execução.
3. O launcher root do workflow é anexado a essa cgroup e então faz `exec` do
   comando já autorizado. Todos os filhos herdam a membership inclusive após
   reparentamento ou mudança de SID/PGID. O shell externo, verificador e
   infraestrutura do runner ficam fora.
4. A limpeza usa `cgroup.kill`; a verificação posterior observa somente
   `cgroup.procs` e `cgroup.events` da cgroup do RUN_ID. Nenhuma leitura dos
   processos globais do runner.
5. O artifact distingue:
   - `boundary.status=UNAVAILABLE` / `finding=BOUNDARY_UNAVAILABLE`;
   - `process_scan.finding=PROCESS_SURVIVOR` com PIDs listados;
   - `process_scan.finding=ABSENCE_PROVEN`, somente com membership vazia,
     `populated=0`, identidade válida e fronteira legível;
   - divergência/identidade/evidência insuficiente ⇒ `UNAVAILABLE`.
   O classificador exige `backend=cgroup-v2`, `OBSERVED`,
   `ABSENCE_PROVEN`, `insufficient_evidence=[]` e `survivor_pids=[]`.

O helper root e o cgroup `0700` não alteram permissões de executor, signer,
serviço, agente ou transporte. Papéis continuam sendo iniciados pelo fluxo
existente de `setpriv`; nenhum processo desses recebe acesso a `cgroup.procs`,
`cgroup.kill` ou controladores.

### Notebook × runner descartável

- **Notebook (observado nesta sessão):** cgroup v2 montado; `cgroup.procs` não
  gravável pelo usuário (`uid=1000`), membership em
  `/user.slice/.../app-com.microsoft.VSCode-...`; sem delegação gravável. Não
  foi usado sudo. Logo, provisionamento cgroup local não é viável neste escopo.
- **Runner GitHub (evidência P9.21):** job usou `sudo -n` e completou
  `unshare -n`; isso **não** prova que o runner permite `mkdir` em
  `/sys/fs/cgroup`, `cgroup.kill` ou `unshare -m`/bind mounts. A viabilidade
  permanece condicional até o novo preflight. O helper aborta sem fallback se
  qualquer capacidade faltar.
- **Proposta de privilégio limitada:** em um `ubuntu-latest` descartável, `sudo`
  cria apenas uma cgroup com nome validado pelo RUN_ID, modo `0700`, sem
  controladores e sem delegação. Apenas o launcher root do job é movido para
  ela; o grupo some após verificação vazia. Sem runner maior, segredo, instalação
  ou privilégio persistente.

## F3 — testes e preflight de uma futura homologação

Testes offline versionados:

- `test_coord_ops_p9_verification.py`: 15 casos para ausência comprovada,
  sobrevivente, fronteira ausente, eventos malformados, identidade ausente ou
  adulterada, membership divergente, identificação exata de mount cgroup v2,
  RUN_ID não injetável em path, ordem/uso do workflow sem scan global e
  independência de markers/SID/PGID.
- `test_coord_ops_p9_pilot.py::test_wrapper_properties_require_observation`:
  divergência de EUID, falha/stage/returncode e redaction de stderr não são
  promovidos a PASS.
- O preflight de probes é testado com subprocessos simulados para falha em
  `mount_passwd` e `unshare` (`Operation not permitted`); a saída inclui etapa,
  return code e stderr redigido. A sintaxe do shell é verificada sem executar
  `unshare` ou `mount`.

Resultado focal: **15/15** testes da nova fronteira e **1/1** teste focal de
propriedades/probes passaram; `py_compile`, YAML, sintaxe bash e `git diff
--check` passaram. São simulações offline, não certificam cgroup, capabilities
ou runner real.

### Preflight mínimo proposto antes de qualquer piloto

P9.21 está consumida. Este delta **não autoriza** execução. Depois de
certificação independente de B e nova autorização humana vinculada ao novo SHA,
o único run autorizado deverá:

1. Validar SHA/ref/tentativa 1, runner padrão descartável, custo zero e nenhuma
   execução sob a autorização nova.
2. Executar `prepare`: mount v2, recursos `cgroup.kill`/`events`/`procs`,
   criação privada, teste de attachment e grupo vazio.
3. Executar `probe-preflight` na ordem documentada e exigir EUID/EGID,
   `NoNewPrivs`, capabilities e NSS exatos.
4. **Abortar antes do piloto** se qualquer preflight for `FAIL`/`UNAVAILABLE`;
   preservar artifact diagnóstico sanitizado e limpar apenas a cgroup vazia.
5. Só então executar o piloto certificado dentro da fronteira; depois classificar
   pelos artifacts. A autorização futura precisará cobrir explicitamente o
   provisionamento privilegiado limitado à cgroup descartável, sem autorizar
   P9-REAL-APPROVAL.

## Estado e handoff

- H3–H10 permanecem certificados pelo parecer anterior e não são reexecutados
  nem reclassificados por este relatório.
- H11/H12-real/H13/H15 continuam `BLOCKED`; `real_transport=false`.
- Nenhum `workflow_dispatch`, sudo local, retry, POST real, LLM pago, Android,
  merge ou deploy foi executado.
- Nova branch HEAD e CI automáticos, se publicados, não equivalem à autorização
  de P9.21 nem autorizam outra janela.
- Solicito revisão focal de B deste delta: diagnóstico, fronteira cgroup e
  preflight; a execução permanece bloqueada até nova autorização explícita.
