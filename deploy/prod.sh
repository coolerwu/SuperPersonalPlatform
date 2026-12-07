#!/usr/bin/env bash
# Production operations for the v1 host, wrapped so agent permission rules can
# allow exactly these verbs and nothing else.
#
#   ./deploy/prod.sh pull            git pull --ff-only and print HEAD/status
#   ./deploy/prod.sh install        reinstall apps/api into the venv
#   ./deploy/prod.sh restart        restart the user service and report state
#   ./deploy/prod.sh status         service state and checked-out commit
#   ./deploy/prod.sh health         authenticated /api/health (token stays on host)
#   ./deploy/prod.sh retention [d]  read session retention; with d, set it (0 = keep)
#   ./deploy/prod.sh smoke-archive  archive/unarchive one live session, then restore it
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
  retention)
    DAYS="${2:-}"
    if [ -n "$DAYS" ]; then
      case "$DAYS" in
        *[!0-9]*) echo "retention days must be a non-negative integer" >&2; exit 1 ;;
      esac
    fi
    ssh "$HOST" "DAYS='$DAYS' bash -s" <<'REMOTE'
set -euo pipefail
tok=$(grep -m1 '^APP_AUTH_TOKEN=' ~/.super-personal-platform/.env | cut -d= -f2-)
if [ -z "$tok" ]; then echo "APP_AUTH_TOKEN missing on host" >&2; exit 1; fi
if [ -n "${DAYS:-}" ]; then
  curl -s --noproxy "*" -X PUT -H "Cookie: acc_auth=$tok" \
    -H "Content-Type: application/json" \
    -d "{\"session_retention_days\":$DAYS}" \
    http://127.0.0.1:8888/api/settings
else
  curl -s --noproxy "*" -H "Cookie: acc_auth=$tok" http://127.0.0.1:8888/api/settings
fi
echo
REMOTE
    ;;
  smoke-archive)
    ssh "$HOST" 'bash -s' <<'REMOTE'
set -euo pipefail
cd ~/SuperPersonalPlatform-v1-deploy
tok=$(grep -m1 '^APP_AUTH_TOKEN=' ~/.super-personal-platform/.env | cut -d= -f2-)
if [ -z "$tok" ]; then echo "APP_AUTH_TOKEN missing on host" >&2; exit 1; fi
ACC_TOKEN="$tok" .venv/bin/python - <<'PY'
import json
import os
import sys
import urllib.request

TOKEN = os.environ["ACC_TOKEN"]
BASE = "http://127.0.0.1:8888"
AGENT = os.environ.get("SMOKE_AGENT", "default")
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE + path, data=data, method="POST" if payload is not None else "GET"
    )
    req.add_header("Cookie", "acc_auth=" + TOKEN)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with opener.open(req, timeout=30) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


def archived_of(rows, session_id):
    for row in rows:
        if row["id"] == session_id:
            return bool(row.get("archived"))
    return None


def set_archived(session_id, archived):
    return call(
        f"/api/sessions/{session_id}/archive?agent_id={AGENT}",
        {"archived": archived},
    )


rows = call(f"/api/agents/{AGENT}/sessions")
if not rows:
    print(f"SKIP: no sessions for agent {AGENT}")
    sys.exit(0)
if "archived" not in rows[0]:
    print("FAIL: sessions API does not expose the archived field")
    sys.exit(1)
target = next(
    (r for r in rows if not r.get("busy") and not r.get("archived")), None
) or next((r for r in rows if not r.get("busy")), None)
if target is None:
    print("SKIP: every session is busy")
    sys.exit(0)
sid = target["id"]
original = bool(target.get("archived"))
print(f"target={sid} original_archived={original}")
try:
    set_archived(sid, True)
    now = archived_of(call(f"/api/agents/{AGENT}/sessions"), sid)
    if now is not True:
        raise SystemExit(f"FAIL: archive not reflected (archived={now})")
    print("archive: OK (list reports archived=True)")

    set_archived(sid, False)
    now = archived_of(call(f"/api/agents/{AGENT}/sessions"), sid)
    if now is not False:
        raise SystemExit(f"FAIL: unarchive not reflected (archived={now})")
    print("unarchive: OK (list reports archived=False)")
finally:
    try:
        set_archived(sid, original)
        print(f"restored original archived={original}")
    except Exception as exc:  # noqa: BLE001
        print(f"WARN: could not restore original state: {exc}", file=sys.stderr)
print("SMOKE PASS")
PY
REMOTE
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
