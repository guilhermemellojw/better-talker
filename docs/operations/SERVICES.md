# Serviços supervisionados (Fase 5, corte 3)

Unidades `systemd --user` sobem no login e reiniciam em falha, sem terminal.
**Estado atual no Fedora:** 5 ativas — `bt-painel.service`,
`better-talker-coordenador.service`, `better-talker-dispatcher-auto.service`,
`better-talker-pr-publisher.service` e `better-talker-opencode.service`;
`better-talker-dispatcher-shadow.service` está instalada, porém
`disabled`/inativa (modo sombra dormint intencional, ver
[SHADOW_SERVICE.md](SHADOW_SERVICE.md)).

- `better-talker-opencode.service` — instância OpenCode em
  `127.0.0.1:42623`, senha via credencial cifrada
  (`~/.config/systemd/user/opencode-password.cred`), nunca em argv/log.
- `bt-painel.service` — painel em `127.0.0.1:8765`, senha da mesma
  credencial cifrada, só no ambiente do processo; executa diretamente
  `repo/.opencode/scripts/coord_panel.py` (sem cópia em
  `~/.local/share/better-talker/`).
- `better-talker-coordenador.service` — vigia/propostas do coordenador
  (`coord_watcher.py`).
- `better-talker-dispatcher-auto.service` — despachante autônomo
  (`coord_dispatcher_auto.py`), sujeito a `auto.json`, `PAUSED` e limites.
- `better-talker-pr-publisher.service` — publicador de PR
  (`coord_pr_publisher.py`), sem permissão de merge.
- `better-talker-dispatcher-shadow.service` — modo sombra dry-run,
  inativa/disabled; o módulo continua importado por coordenador,
  dispatcher-auto, publicador e testes.

Instalação/atualização (uma vez, sempre a partir do repo; os espelhos em
`.opencode/systemd/` devem ser idênticos às units instaladas):

```bash
cp .opencode/systemd/bt-painel.service \
  .opencode/systemd/better-talker-opencode.service \
  .opencode/systemd/better-talker-coordenador.service \
  .opencode/systemd/better-talker-dispatcher-auto.service \
  .opencode/systemd/better-talker-pr-publisher.service \
  .opencode/systemd/better-talker-dispatcher-shadow.service \
  ~/.config/systemd/user/
systemctl --user daemon-reload
# Ativar/desativar é decisão do mantenedor (D-016); nunca usar cópia em ~/.local/share.
```

Prova de campo: reiniciar/login sem terminal e a fila andando;
`systemctl --user status` das unidades ativas e portas 42623/8765
escutando só em `127.0.0.1`. Layout de estado/checkpoints em
[LAYOUT.md](LAYOUT.md).
