#!/bin/bash
# Gera checkpoint versionado da automação (sem commit/push).
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUPS="$(cd "$REPO/.." && pwd)/backups"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$BACKUPS/automation-checkpoint-$STAMP.tar.gz"
mkdir -p "$BACKUPS"

cd "$REPO"
tar -czf "$OUT" \
  .opencode/scripts/coord_panel.py \
  .opencode/scripts/coord_dispatcher.py \
  .opencode/scripts/coord_dispatcher_auto.py \
  .opencode/scripts/coord_coordinator.py \
  .opencode/scripts/coord_watcher.py \
  .opencode/scripts/coord_pr_publisher.py \
  .opencode/scripts/coord_seat_worktrees.py \
  .opencode/scripts/coord_build_gate.py \
  .opencode/scripts/coord_question_bridge.py \
  .opencode/scripts/test_coord_panel.py \
  .opencode/scripts/test_coord_question_bridge.py \
  .opencode/scripts/test_coord_dispatcher.py \
  .opencode/scripts/test_coord_dispatcher_auto.py \
  .opencode/scripts/test_coord_coordinator.py \
  .opencode/scripts/test_coord_pr_publisher.py \
  .opencode/scripts/test_coord_seat_worktrees.py \
  .opencode/scripts/test_coord_worker_pool.py \
  .opencode/scripts/test_coord_build_gate.py \
  scripts/checkpoint_automation.sh \
  docs/operations/BACKLOG.md \
  docs/operations/DISPATCHER.md \
  docs/operations/AUTO_SERVICE.md \
  docs/operations/PHASE5_PANEL.md \
  "$HOME/.local/state/better-talker/dispatcher/auto.json" \
  "$HOME/.local/state/better-talker/dispatcher/coordinator.json" \
  "$HOME/.config/systemd/user/bt-painel.service" \
  "$HOME/.config/systemd/user/better-talker-coordenador.service" \
  "$HOME/.config/systemd/user/better-talker-dispatcher-auto.service" \
  "$HOME/.config/systemd/user/better-talker-pr-publisher.service" \
  "$HOME/.local/share/better-talker/coord_panel.py"

sha256sum "$OUT"
echo "$OUT"
