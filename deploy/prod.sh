#!/usr/bin/env bash
# Production operations for the v1 host, wrapped so agent permission rules can
# allow exactly these verbs and nothing else.
#
#   ./deploy/prod.sh pull            git pull --ff-only and print HEAD/status
#   ./deploy/prod.sh install        reinstall apps/api into the venv
#   ./deploy/prod.sh restart        restart the user service and report state
#   ./deploy/prod.sh status         service state and checked-out commit
#   ./deploy/prod.sh health         authenticated /api/health (token stays on host)
#   ./deploy/prod.sh logs [n]       last n journal lines (default 100)
#
# Override with PROD_HOST / PROD_DIR when the host changes.
set -euo pipefail

HOST="${PROD_HOST:-qiuqiu@192.168.1.3}"
DIR="${PROD_DIR:-~/SuperPersonalPlatform-v1-deploy}"
SERVICE="agent-command-center.service"

case "${1:-}" in
  pull)
    ssh "$HOST" "cd $DIR && git pull --ff-only origin main && git rev-parse HEAD && git status --short"
    ;;
  install)
    ssh "$HOST" "cd $DIR && .venv/bin/pip install -e apps/api"
    ;;
  restart)
    ssh "$HOST" "systemctl --user restart $SERVICE && systemctl --user is-active $SERVICE"
    ;;
  status)
    ssh "$HOST" "systemctl --user is-active $SERVICE; cd $DIR && git rev-parse HEAD && git status --short"
    ;;
  health)
    ssh "$HOST" 'tok=$(grep -m1 "^APP_AUTH_TOKEN=" ~/.super-personal-platform/.env | cut -d= -f2-); curl -s --noproxy "*" -H "Cookie: acc_auth=$tok" http://127.0.0.1:8888/api/health; echo'
    ;;
  logs)
    LINES="${2:-100}"
    ssh "$HOST" "journalctl --user -u $SERVICE -n $LINES --no-pager"
    ;;
  *)
    echo "usage: $0 {pull|install|restart|status|health|logs [n]}" >&2
    exit 2
    ;;
esac
