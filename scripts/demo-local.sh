#!/usr/bin/env bash
# Helpers for a manual walkthrough of the local stack (http://localhost:8080).
# Usage:
#   scripts/demo-local.sh reset              wipe the DB and start everything fresh (down -v + up-local)
#   scripts/demo-local.sh status             live + upcoming broadcasts: ids, minute, score, price, next goal
#   scripts/demo-local.sh start-now          start 2 broadcasts right now
#   scripts/demo-local.sh kickoff [s] [slug] schedule a broadcast that starts in s seconds (default 40, match-04)
#   scripts/demo-local.sh interrupt <id>     simulate the origin giving up on broadcast <id> (refunds its tickets)
#   scripts/demo-local.sh security <id>      show that unsigned video and /api/docs are refused
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${BASE_URL:-http://localhost:8080}"
SECRET="${INTERNAL_SECRET:-$(grep '^INTERNAL_SECRET=' "$ROOT/local/.env" | cut -d= -f2-)}"
export BASE SECRET ROOT

py() { python3 -I - "$@"; }

case "${1:-status}" in
  reset)
    "$ROOT/scripts/down-local.sh" -v
    "$ROOT/scripts/up-local.sh"
    ;;
  start-now)
    "$ROOT/scripts/start-now.sh" "$BASE"
    ;;
  status)
    py <<'EOF'
import json, os, urllib.request
from datetime import datetime
base, root = os.environ["BASE"], os.environ["ROOT"]
d = json.load(urllib.request.urlopen(f"{base}/api/schedule"))
now = datetime.fromisoformat(d["now"])
def secs(t): return (datetime.fromisoformat(t) - now).total_seconds()
def money(c): return "-" if c is None else f"${c/100:.2f}"
def goals(slug):
    p = os.path.join(root, "media/stats/processed", slug, "events.json")
    try: return [e["video_t"] for e in json.load(open(p)) if e["type"] == "goal"]
    except OSError: return []
print(f"now {now:%H:%M:%S} UTC")
print("LIVE")
for b in d["live"]:
    m, lv = b["match"], b.get("live") or {}
    sc = lv.get("score") or {}
    el = -secs(b["starts_at"])
    nxt = [g - el for g in goals(m["slug"]) if g > el]
    ng = f"next goal in {nxt[0]:.0f}s" if nxt else "no more goals"
    print(f"  #{b['id']:<4} {m['home_team']} {sc.get('home','?')}-{sc.get('away','?')} {m['away_team']}"
          f"  {lv.get('minute','?')}'  ends in {secs(b['ends_at']):.0f}s"
          f"  price {money(b.get('current_price_cents'))} (full {money(b['price_cents'])})  {ng}")
if not d["live"]: print("  (none)")
print("UPCOMING")
for b in d["upcoming"][:6]:
    m = b["match"]
    print(f"  #{b['id']:<4} {m['home_team']} v {m['away_team']}  starts in {secs(b['starts_at']):.0f}s  {money(b['price_cents'])}")
print(f"  ... {len(d['upcoming'])} upcoming in total")
EOF
    ;;
  kickoff)
    DELAY="${2:-40}" SLUG="${3:-match-04}" py <<'EOF'
import json, os, urllib.request
from datetime import datetime, timedelta, timezone
base, secret = os.environ["BASE"], os.environ["SECRET"]
delay, slug = int(os.environ["DELAY"]), os.environ["SLUG"]
ms = json.load(urllib.request.urlopen(f"{base}/api/matches"))
mid = next(m["id"] for m in ms if m["slug"] == slug)
start = (datetime.now(timezone.utc) + timedelta(seconds=delay)).isoformat()
req = urllib.request.Request(f"{base}/api/internal/schedule/extend", method="POST",
      data=json.dumps({"broadcasts": [{"match_id": mid, "starts_at": start}]}).encode(),
      headers={"Content-Type": "application/json", "X-Internal-Secret": secret})
r = json.load(urllib.request.urlopen(req))
if r["created"]:
    print(f"broadcast #{r['created'][0]['id']} ({slug}) starts in {delay}s -> open {base}/watch/{r['created'][0]['id']}")
else:
    print(f"rejected: {r['rejected']} (3 broadcasts already overlap then; use the first UPCOMING from 'status' instead)")
EOF
    ;;
  interrupt)
    [ -n "${2:-}" ] || { echo "usage: $0 interrupt <broadcast_id>"; exit 2; }
    curl -sS -X POST --data "" -H "X-Internal-Secret: $SECRET" "$BASE/api/internal/broadcasts/$2/interrupted"; echo
    ;;
  security)
    [ -n "${2:-}" ] || { echo "usage: $0 security <broadcast_id>"; exit 2; }
    echo "unsigned playlist  : $(curl -s -o /dev/null -w '%{http_code}' "$BASE/live/$2/index.m3u8")  (expect 403)"
    echo "forged signature   : $(curl -s -o /dev/null -w '%{http_code}' "$BASE/live/$2/index.m3u8?md5=AAAAAAAAAAAAAAAAAAAAAA&expires=4102444800")  (expect 403)"
    echo "token, no login    : $(curl -s -o /dev/null -w '%{http_code}' -X POST --data "" "$BASE/api/watch/$2/token")  (expect 401)"
    echo "/api/docs          : $(curl -s -o /dev/null -w '%{http_code}' "$BASE/api/docs")  (expect 404, docs are test-mode only)"
    ;;
  *)
    sed -n '2,9p' "$0"; exit 2 ;;
esac
