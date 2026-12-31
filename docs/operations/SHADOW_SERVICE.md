# Serviço sombra do despachante — Fase 1 da visão do aprovador (D-016)

> **Estado atual:** `better-talker-dispatcher-shadow.service` está instalada,
> porém `disabled`/inativa (dormint intencional). O módulo
> `coord_dispatcher_shadow.py` continua importado por `coord_coordinator.py`,
> `coord_dispatcher_auto.py`, `coord_pr_publisher.py` e testes — **não remover**.
> O roteiro abaixo permanece como referência de ativação/validação manual.

Dry-run contínuo no Fedora: valida fila, WIP e modelo e registra no
journal o que despacharia. **Nenhum POST, nunca** — o cliente é somente
leitura por construção e o script
(`.opencode/scripts/coord_dispatcher_shadow.py`) não chama
`dispatch_next`. É a prova sem risco antes da Fase 2 (fila que anda
sozinha): comparar o log do serviço com os dry-runs manuais.

O que o mantenedor deixa de fazer nesta fase: digitar a senha da
instância e confirmar a porta com `ss`. O disparo de missão continua
manual (`--dispatch-next`), como hoje.

## Peças

- **Credencial:** `systemd-creds` de usuário. A senha fica cifrada em
  repouso e só este processo a recebe, em
  `$CREDENTIALS_DIRECTORY/opencode-password`. Nunca em chat, JSON de
  missão, log ou estado; o script recusa arquivo de credencial com
  permissão mais aberta que 0600.
- **Endpoint:** arquivo `~/.local/state/better-talker/endpoint.json`
  (`{"endpoint": "http://127.0.0.1:<porta>"}` ou texto puro), relido a
  cada ciclo — restart da instância com porta nova é só atualizar o
  arquivo, sem reiniciar o serviço.
- **Kill switch:** arquivo `PAUSED` ao lado do estado
  (`~/.local/state/better-talker/dispatcher/PAUSED`) pausa os ciclos;
  `systemctl --user stop` para o serviço. SIGTERM encerra limpo.
- **Log:** uma linha JSON por mudança de decisão no journal (anti-spam:
  decisão repetida não reloga). Bloqueio (fila vazia, WIP, endpoint
  ilegível) registra o motivo e o loop continua.

## Roteiro de instalação e validação (Fedora)

Pré-requisito: main com esta fase mergeada e instância OpenCode no ar.

```bash
cd ~/Documentos/better-talker/repo
git fetch && git checkout origin/main
mkdir -p ~/.config/systemd/user ~/.local/state/better-talker

# 1) Credencial cifrada (digite a senha da instância; ela não aparece
#    no terminal nem fica em texto puro)
systemd-creds encrypt --user --name=opencode-password - \
  ~/.config/systemd/user/opencode-password.cred
chmod 600 ~/.config/systemd/user/opencode-password.cred

# 2) Endpoint atual da instância (ajuste a porta uma única vez)
printf '{"endpoint": "http://127.0.0.1:42623"}\n' \
  > ~/.local/state/better-talker/endpoint.json

# 3) Validação manual de um ciclo, antes de ligar o serviço
#    (usa a credencial cifrada via systemd-run, sem digitar senha)
systemd-run --user --wait --pipe \
  -p LoadCredentialEncrypted=opencode-password:$HOME/.config/systemd/user/opencode-password.cred \
  /usr/bin/python3 .opencode/scripts/coord_dispatcher_shadow.py --once

# 4) Instalar e ligar o serviço
cp .opencode/systemd/better-talker-dispatcher-shadow.service \
  ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now better-talker-dispatcher-shadow.service
systemctl --user status better-talker-dispatcher-shadow.service
journalctl --user -u better-talker-dispatcher-shadow.service -f
```

Validação esperada:

1. O ciclo manual e o journal mostram a mesma decisão do dry-run
   manual (`coord_dispatcher.py` sem `--dispatch-next`) para a mesma
   fila: mesma missão, mesmo modelo, `posts: 0`.
2. A senha não aparece em `ps aux`, no journal nem no estado.
3. Kill switch: `touch ~/.local/state/better-talker/dispatcher/PAUSED`
   registra `paused: true` e para de consultar a instância;
   `rm` do arquivo retoma. `systemctl --user stop
   better-talker-dispatcher-shadow.service` para tudo.
4. Restart da instância com porta nova: atualizar `endpoint.json` e o
   próximo ciclo já usa a porta nova, sem reiniciar o serviço.
5. O serviço sobe no login (`enable`) e se recupera de falha
   (`Restart=on-failure`).

Critério de aceite da fase (plano da visão do aprovador): serviço no
login, sobrevivendo a restart da instância, decisões idênticas às do
disparo manual para a mesma fila, senha fora de `ps`/journal/estado —
observado por alguns dias de uso real antes da Fase 2. A Fase 2 está
preparada e desligada em [AUTO_SERVICE.md](AUTO_SERVICE.md); os dois
serviços não rodam juntos (mesma fila/estado).
