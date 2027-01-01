#!/bin/bash
# Gera checkpoint versionado da automação do projeto declarado no registry
# (~/.config/better-talker/panel-projects.json). Não faz commit/push e não
# grava fora do state_dir do projeto (checkpoints/).
set -euo pipefail

PROJECT="better-talker"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --project)
      [ "$#" -ge 2 ] || { echo "uso: $0 [--project <id>]" >&2; exit 2; }
      PROJECT="$2"
      shift 2
      ;;
    --project=*)
      PROJECT="${1#--project=}"
      shift
      ;;
    -h|--help)
      echo "uso: $0 [--project <id>]"
      exit 0
      ;;
    *)
      echo "argumento desconhecido: $1" >&2
      exit 2
      ;;
  esac
done

REGISTRY="${BETTER_TALKER_PANEL_CONFIG:-$HOME/.config/better-talker/panel-projects.json}"
RESOLVED="$(python3 - "$REGISTRY" "$PROJECT" <<'PY'
import json, sys
from pathlib import Path
registry_path = Path(sys.argv[1]).expanduser()
project_id = sys.argv[2]
try:
    data = json.loads(registry_path.read_text(encoding="utf-8"))
except Exception as exc:
    print(f"registry inválido: {exc}", file=sys.stderr)
    raise SystemExit(2)
project = next((p for p in data.get("projects", [])
                if isinstance(p, dict) and p.get("id") == project_id), None)
if not project:
    print(f"projeto não encontrado no registry: {project_id}", file=sys.stderr)
    raise SystemExit(2)
repo = str(Path(str(project.get("repo_path") or "")).expanduser())
state = project.get("state_dir")
if not repo or not Path(repo).is_dir():
    print(f"repo_path inválido para {project_id}: {repo!r}", file=sys.stderr)
    raise SystemExit(2)
if not isinstance(state, str) or not state.strip():
    print(f"state_dir não configurado para {project_id}", file=sys.stderr)
    raise SystemExit(2)
state = str(Path(state).expanduser())
print(repo)
print(state)
PY
)"
mapfile -t _PATHS <<< "$RESOLVED"
[ "${#_PATHS[@]}" -eq 2 ] || { echo "falha ao resolver projeto" >&2; exit 2; }
REPO_PATH="${_PATHS[0]}"
STATE_DIR="${_PATHS[1]}"

STAMP="$(date +%Y%m%d-%H%M%S)"
CHECKPOINT_DIR="$STATE_DIR/checkpoints"
OUT="$CHECKPOINT_DIR/automation-checkpoint-$STAMP.tar.gz"
mkdir -p "$CHECKPOINT_DIR"

mapfile -t REPO_FILES < <(
  cd "$REPO_PATH"
  shopt -s nullglob
  printf '%s\n' \
    .opencode/scripts/*.py \
    .opencode/scripts/ci_netguard/*.py \
    .opencode/systemd/*.service \
    scripts/checkpoint_automation.sh \
    docs/COORDINATOR.md \
    docs/DECISIONS.md \
    docs/TEAM_COORDINATION.md \
    docs/ACTIVE_TASKS.md \
    docs/DELIVERY_POLICY.md \
    docs/AGENT_HANDOFF.md \
    docs/FREEZE.md \
    docs/ROADMAP.md \
    docs/ROADMAP_STATUS.md \
    docs/qa-safe-instrument.md \
    docs/releases/*.md \
    docs/operations/AGENT_KERNEL.md \
    docs/operations/BACKLOG.md \
    docs/operations/DISPATCHER.md \
    docs/operations/AUTO_SERVICE.md \
    docs/operations/PHASE5_DESIGN.md \
    docs/operations/PHASE5_PANEL.md \
    docs/operations/SHADOW_SERVICE.md \
    docs/operations/PHASE4_PR_PUBLISHER.md \
    docs/operations/SERVICES.md \
    docs/operations/AUTOMATION_CLOSING.md \
    docs/operations/DEVICE_GATE.md \
    docs/operations/LAYOUT.md \
    docs/operations/CYCLE_LESSONS_BL098.md
)
missing=0
for f in "${REPO_FILES[@]}"; do
  if [ ! -f "$REPO_PATH/$f" ]; then
    echo "arquivo ativo ausente: $f" >&2
    missing=1
  fi
done
[ "$missing" -eq 0 ] || exit 2

STATE_FILES=()
for f in dispatcher/auto.json dispatcher/coordinator.json endpoint.json; do
  [ -f "$STATE_DIR/$f" ] && STATE_FILES+=("$f")
done
UNIT_FILES=()
for u in bt-painel.service better-talker-coordenador.service \
         better-talker-dispatcher-auto.service \
         better-talker-dispatcher-shadow.service \
         better-talker-opencode.service \
         better-talker-pr-publisher.service; do
  [ -f "$HOME/.config/systemd/user/$u" ] && UNIT_FILES+=("$u")
done

TAR_ARGS=(-C "$REPO_PATH" "${REPO_FILES[@]}")
if [ "${#STATE_FILES[@]}" -gt 0 ]; then
  TAR_ARGS+=(-C "$STATE_DIR" "${STATE_FILES[@]}")
fi
if [ "${#UNIT_FILES[@]}" -gt 0 ]; then
  TAR_ARGS+=(-C "$HOME/.config/systemd/user" "${UNIT_FILES[@]}")
fi
tar -czf "$OUT" "${TAR_ARGS[@]}"

sha256sum "$OUT"
echo "$OUT"
