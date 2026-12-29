# Painel de aprovação — Fase 5

Servidor local pequeno, sem dependência nova, lendo o estado existente
em `~/.local/state/better-talker/`. Desenho completo em
`PHASE5_DESIGN.md`. Merge continua fora do painel até corte próprio
com autorização expressa (D-016).

## Rodar

```bash
cd ~/Documentos/better-talker/repo
python3 .opencode/scripts/coord_panel.py            # http://127.0.0.1:8765
python3 .opencode/scripts/coord_panel.py --once     # snapshot JSON
```

Só escuta em `127.0.0.1`; nada exposto fora da máquina. Atualizar a
página relê o estado. `BETTER_TALKER_REPO` aponta o repo usado ao
aprovar proposta (padrão `~/Documentos/better-talker/repo`).

## Corte 1 — somente leitura (provado em campo em 29/12/2026)

Orçamento/tetos, escalações com link do PR, propostas, missões com
estado/modelo/motivo de pausa e resultados com veredito.

## Corte 2 — controles

- **Aprovar proposta** aguardando: chama o mesmo
  `--approve-proposal` do coordenador; respeita PAUSED e orçamento.
- **Pausar/retomar fila**: arquivo `PAUSED` (kill switch existente).
- **Retomar missão `MODEL_LIMITED`** (AUTO-7 mínimo): reenfileira a
  missão com sufixo `-R1`, `-R2`… sem gerar missão nova manualmente.
- Filtros: uso do dia calculado das avaliações, fila só pendente,
  propostas só aguardando aprovação.

Prova do corte: ciclo inteiro aprovado só pelo painel, sem terminal.
