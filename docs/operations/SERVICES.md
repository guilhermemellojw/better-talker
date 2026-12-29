# Serviços supervisionados (Fase 5, corte 3)

Três unidades `systemd --user` sobem no login e reiniciam em falha,
sem terminal:

- `better-talker-opencode.service` — instância OpenCode em
  `127.0.0.1:42623`, senha via credencial cifrada
  (`~/.config/systemd/user/opencode-password.cred`), nunca em argv/log.
- `better-talker-painel.service` — painel em `127.0.0.1:8765`, senha
  da mesma credencial cifrada, só no ambiente do processo.
- `better-talker-habblaud.service` — escritório em `127.0.0.1:4747`,
  somente leitura do OpenCode, `UPDATE_CHECK/WORLD/TIMELINE`
  desligados, senha em arquivo 600.

Instalação (uma vez):

```bash
cp .opencode/systemd/better-talker-*.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now better-talker-opencode.service \
  better-talker-painel.service better-talker-habblaud.service
```

Prova de campo: reiniciar/login sem terminal e a fila andando;
`systemctl --user status` dos três e portas 42623/8765/4747
escutando só em `127.0.0.1`.
