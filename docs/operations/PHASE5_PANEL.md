# Painel de aprovação — Fase 5, corte 1 (somente leitura)

Servidor local pequeno, sem dependência nova, lendo o estado existente
em `~/.local/state/better-talker/`. Nenhuma escrita, nenhuma fonte de
verdade nova. Controles são cortes seguintes, cada um com autorização
expressa do mantenedor (D-016). Desenho completo em `PHASE5_DESIGN.md`.

## Rodar

```bash
cd ~/Documentos/better-talker/repo
python3 .opencode/scripts/coord_panel.py            # http://127.0.0.1:8765
python3 .opencode/scripts/coord_panel.py --once     # snapshot JSON
```

Só escuta em `127.0.0.1`; nada exposto fora da máquina. Atualizar a
página relê o estado.

## O que mostra

- Orçamento do dia, tetos configurados, fila e PAUSED.
- Escalações (pronto_para_merge, CI vermelho, tetos) com link do PR.
- Propostas aguardando aprovação.
- Missões com estado, agente, tentativa, modelo e motivo de pausa.
- Resultados recentes com a linha de veredito.

## Prova do corte

Acompanhar um ciclo inteiro pelo painel, sem abrir journal nem colar
comando de leitura no terminal.
