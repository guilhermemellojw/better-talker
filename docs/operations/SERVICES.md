# Serviços supervisionados (Fase 5, corte 3)

Duas unidades `systemd --user` sobem no login e reiniciam em falha,
sem terminal:

- `better-talker-opencode.service` — instância OpenCode em
  `127.0.0.1:42623`, senha via credencial cifrada
  (`~/.config/systemd/user/opencode-password.cred`), nunca em argv/log.
- `bt-painel.service` — painel em `127.0.0.1:8765`, senha
  da mesma credencial cifrada, só no ambiente do processo.

Instalação (uma vez):

```bash
cp .opencode/systemd/better-talker-opencode.service \
  .opencode/systemd/bt-painel.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now better-talker-opencode.service \
  bt-painel.service
```

Prova de campo: reiniciar/login sem terminal e a fila andando;
`systemctl --user status` dos dois e portas 42623/8765
escutando só em `127.0.0.1`.
