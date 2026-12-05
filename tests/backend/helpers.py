"""Plain helpers shared by the backend tests (no fixtures here)."""
import base64
import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

API_URL = os.environ.get("API_URL", "http://localhost:18000").rstrip("/")
STATS_URL = os.environ.get("STATS_URL", "http://localhost:18001").rstrip("/")
INTERNAL_SECRET = os.environ.get("INTERNAL_SECRET", "test-internal-secret")
WATCH_TOKEN_SECRET = os.environ.get("WATCH_TOKEN_SECRET", "test-watch-secret")
JWT_SECRET = os.environ.get("JWT_SECRET", "test-jwt-secret")
CACHE_TTL_S = int(os.environ.get("CACHE_TTL_S", "0"))
TOKEN_GRACE_S = int(os.environ.get("TOKEN_GRACE_S", "60"))

# Fixed base "now" far in the future, used with X-Test-Now everywhere.
T0 = datetime(2030, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

INTERNAL = {"X-Internal-Secret": INTERNAL_SECRET}


def sec(n):
    return timedelta(seconds=n)


def iso(dt):
    return dt.isoformat()


def at(dt):
    """Headers that pin the server's notion of now."""
    return {"X-Test-Now": iso(dt)}


def parse(s):
    """Parse a server timestamp; must be tz-aware."""
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    assert dt.tzinfo is not None, f"naive timestamp from server: {s}"
    return dt


def uniq(prefix="m"):
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def merge(*dicts):
    out = {}
    for d in dicts:
        out.update(d or {})
    return out


def valid_meta(slug=None, duration_s=90, price_cents=500, **over):
    m = {
        "slug": slug if slug is not None else uniq("match"),
        "title": "Home FC vs Away FC",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "home_color": "#FF0000",
        "away_color": "#0000FF",
        "competition": "Test League",
        "duration_s": duration_s,
        "price_cents": price_cents,
    }
    m.update(over)
    return m


# ---- events -----------------------------------------------------------------
TEAM_REQUIRED = ["goal", "shot", "shot_on_target", "corner", "foul", "yellow", "red", "sub"]
TEAM_NULL = ["kickoff", "half_time", "full_time", "possession"]
ALL_TYPES = TEAM_REQUIRED + TEAM_NULL


def ev(video_t, type_, team="__auto__", minute=None, player="P. Layer", detail=None):
    if team == "__auto__":
        team = "home" if type_ in TEAM_REQUIRED else None
    if detail is None:
        detail = {}
    if type_ == "possession" and not detail:
        detail = {"home": 50}
    return {
        "video_t": video_t,
        "minute": int(video_t) if minute is None else minute,
        "type": type_,
        "team": team,
        "player": player,
        "detail": detail,
    }


def poss(video_t, home):
    return ev(video_t, "possession", team=None, player=None, detail={"home": home})


# ---- watch token ------------------------------------------------------------
def watch_token(broadcast_id, expires, secret=None):
    secret = WATCH_TOKEN_SECRET if secret is None else secret
    s = f"{expires}/live/{broadcast_id}/ {secret}"
    return base64.urlsafe_b64encode(hashlib.md5(s.encode()).digest()).decode().rstrip("=")


def expected_watch(broadcast_id, ends_at):
    expires = int(ends_at.timestamp()) + TOKEN_GRACE_S
    tok = watch_token(broadcast_id, expires)
    return f"/live/{broadcast_id}/index.m3u8?md5={tok}&expires={expires}", expires


# ---- JWT forging (HS256 by hand, no dependency) ------------------------------
def b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def b64u_dec(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def jwt_parts(token):
    h, p, s = token.split(".")
    return json.loads(b64u_dec(h)), json.loads(b64u_dec(p)), s


def forge_jwt(header, payload, secret=None, alg="HS256"):
    h = b64u(json.dumps(header, separators=(",", ":")).encode())
    p = b64u(json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{h}.{p}".encode()
    if secret is None:
        return f"{h}.{p}."
    digest = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}[alg]
    sig = b64u(hmac.new(secret.encode(), signing_input, digest).digest())
    return f"{h}.{p}.{sig}"
