# 90+ Backend Specification (contract)

This document is the **single source of truth** for the backend. The implementation, the tests and the
local stack are written by different people from this spec alone. If something is not specified here,
choose the simplest behaviour and write it down in your report. Do not silently invent extra API surface.

90+ is a pay-per-view "live" football channel. Uploaded match videos are re-broadcast as **broadcasts**
(one playback of one match, starting at a given time). Users buy a ticket **per broadcast** and get a
time-limited signed URL for the HLS stream. A live-stats service returns score/stats/events for "now".

---

## 1. Services, ports, ownership

| Service | Path in repo | Port (container) | Tech |
|---|---|---|---|
| api | `app/api/` | 8000 | Python 3.12, FastAPI, SQLAlchemy 2, psycopg 3, PyJWT, passlib/bcrypt or argon2 |
| live-stats | `app/live-stats/` | 8001 | Python 3.12, FastAPI, SQLAlchemy 2, psycopg 3 |
| broadcast-scheduler function | `functions/broadcast-scheduler/` | 8091 locally | functions-framework (HTTP) |
| on-match-upload function | `functions/on-match-upload/` | 8090 locally | functions-framework (CloudEvent) |
| PostgreSQL | db-vm / `postgres:16` | 5432 | |
| video-edge (nginx) | `app/video-edge/` | 8081 | nginx `secure_link` |
| origin (agent + nginx) | `app/origin/` | 8082 | Python + ffmpeg + nginx |
| frontend | `app/frontend/` | 3000 | React |
| gateway (local only) | `local/gateway/` | 8080 (host) | nginx, same paths as the GKE Ingress |

Public paths (gateway / Ingress): `/` → frontend, `/api/` → api, `/stats/` → live-stats, `/live/` → video-edge.

Each Python service has a `Dockerfile` (base `python:3.12-slim`, runs `uvicorn` on its port) and a
`requirements.txt` with pinned major versions.

## 2. Environment variables

**api**
| Var | Meaning | Default |
|---|---|---|
| `DATABASE_URL` | SQLAlchemy URL, e.g. `postgresql+psycopg://ninetyplus:pw@postgres:5432/ninetyplus` | required |
| `JWT_SECRET` | HS256 key for user JWTs | required |
| `WATCH_TOKEN_SECRET` | key for signed stream URLs (shared with video-edge) | required |
| `INTERNAL_SECRET` | value of the `X-Internal-Secret` header for internal endpoints | required |
| `TOKEN_GRACE_S` | seconds a watch URL stays valid after the broadcast ends | `60` |
| `JWT_TTL_S` | user JWT lifetime | `86400` |
| `NINETYPLUS_TEST_MODE` | `1` enables the test hooks in §9 | `0` |

**live-stats**: `DATABASE_URL`, `CACHE_TTL_S` (default `2`), `NINETYPLUS_TEST_MODE`.

**functions**: `API_BASE_URL` (e.g. `http://api:8000`), `INTERNAL_SECRET`; scheduler also `PROJECT_ID`,
`ZONE`, `ORIGIN_VM` (if `ORIGIN_VM` is empty the VM watchdog is skipped, which is the local case);
on-match-upload uses the Cloud Storage client (honours `STORAGE_EMULATOR_HOST` for fake-gcs locally).

## 3. Time

All timestamps are UTC, ISO-8601 with offset in JSON (e.g. `2026-12-06T10:00:00+00:00`).
Both services obtain "now" from one function. **In test mode** (`NINETYPLUS_TEST_MODE=1`) a request header
`X-Test-Now: <ISO-8601>` overrides "now" for that request only. Without test mode the header is ignored.

## 4. Data model (PostgreSQL; the api creates the schema on startup with `create_all`)

| Table | Columns |
|---|---|
| `users` | `id` serial PK, `email` text unique (stored lower-cased), `password_hash`, `display_name`, `created_at` |
| `matches` | `id` PK, `slug` unique, `title`, `home_team`, `away_team`, `home_color`, `away_color` (`#RRGGBB`), `competition`, `duration_s` int > 0, `price_cents` int > 0, `status` (`pending`/`ready`), `created_at` |
| `match_events` | `id` PK, `match_id` FK, `video_t` float (s from video start), `minute` int, `type`, `team` (`home`/`away`/null), `player` text null, `detail` jsonb |
| `broadcasts` | `id` PK, `match_id` FK, `price_cents`, `starts_at`, `ends_at` (= `starts_at + duration_s`), `created_by` (`scheduler`/`start-now`), `started_at` null, `finished_at` null, `created_at` |
| `tickets` | `id` PK, `user_id` FK, `broadcast_id` FK, `price_cents`, `created_at`, unique(`user_id`,`broadcast_id`) |

**Broadcast status is derived from time**, never stored: `scheduled` if now < starts_at, `live` if
starts_at ≤ now < ends_at, `finished` if now ≥ ends_at. (`started_at`/`finished_at` are informational,
reported by the origin.)

Event `type` ∈ `kickoff, goal, shot, shot_on_target, corner, foul, yellow, red, sub, half_time, full_time, possession`.
`team` is required for `goal, shot, shot_on_target, corner, foul, yellow, red, sub`, must be null for
`kickoff, half_time, full_time, possession`. `possession` carries `detail: {"home": <0..100>}` (away = 100 − home).

## 5. Media files (bucket / fake-gcs layout, produced by `data/` scripts)

```
matches/<slug>/video.mp4
matches/<slug>/events.json   # list of events, format below
matches/<slug>/meta.json     # uploaded LAST; triggers on-match-upload
```
`meta.json`: `{"slug","title","home_team","away_team","home_color","away_color","competition","duration_s","price_cents"}`
`events.json`: `[{"video_t": 12.5, "minute": 9, "type": "shot", "team": "home", "player": "A. Name", "detail": {}} , ...]`

## 6. Public API (api service). Errors are JSON `{"detail": "<code or message>"}`.

Auth: `Authorization: Bearer <jwt>`. Missing/invalid/expired → **401**.

### Auth
- `POST /api/auth/register` `{email, password, display_name}` → **201** `{id, email, display_name}`.
  Email must be valid; password ≥ 8 chars; display_name 1–40 chars → else **422**. Duplicate email (case-insensitive) → **409** `email_taken`.
- `POST /api/auth/login` `{email, password}` → **200** `{access_token, token_type: "bearer", expires_in}`; wrong email or password → **401** `invalid_credentials` (same message for both).
- `GET /api/me` → **200** `{id, email, display_name}`.

### Catalog
- `GET /api/matches` → **200** list of ready matches `Match = {id, slug, title, home_team, away_team, home_color, away_color, competition, duration_s, price_cents}`, ordered by id.
- `GET /api/matches/{id}` → **200** `Match`; unknown or not ready → **404**.

### Schedule
- `GET /api/schedule` (auth optional) → **200**
  `{now, live: [Broadcast], upcoming: [Broadcast]}`
  - `live`: status live, ordered by `starts_at`.
  - `upcoming`: status scheduled, ordered by `starts_at`: **all** with `starts_at ≤ now + 20 min`; if that is fewer
    than 3, add the next ones (by `starts_at`) until there are 3 or none are left.
  - `Broadcast = {id, match: Match, price_cents, starts_at, ends_at, status, has_ticket}`;
    `has_ticket` is false for anonymous requests.

### Purchase
- `POST /api/broadcasts/{id}/purchase` (auth) `{card_number}` — fake checkout, nothing stored about the card.
  `card_number` = 12–19 digits (spaces allowed and stripped) → else **422**.
  → **201** `Ticket = {id, broadcast_id, price_cents, created_at}` (price copied from the broadcast).
  Unknown broadcast → **404**; finished → **410** `broadcast_finished`; already owned → **409** `already_owned`.
  Buying while scheduled or live is allowed.
- `GET /api/me/tickets` (auth) → **200** list of `{ticket: Ticket, broadcast: Broadcast}` newest first.

### Watch
- `POST /api/watch/{broadcast_id}/token` (auth) → **200** `{url, expires}`
  - unknown → **404**; no ticket → **403** `no_ticket`; finished → **410** `broadcast_finished`;
    more than 30 s before `starts_at` → **409** `not_started`.
  - `expires` = unix seconds of `ends_at + TOKEN_GRACE_S` (int).
  - `url` = `/live/{broadcast_id}/index.m3u8?md5={token}&expires={expires}`
  - `token` = base64url **without padding** of the binary MD5 of the string
    `"{expires}/live/{broadcast_id}/ {WATCH_TOKEN_SECRET}"` (note the single space before the secret).
    This matches nginx `secure_link_md5 "$secure_link_expires/live/$bid/ $secret"`.

### Health
- `GET /healthz` → **200** `{"status":"ok"}` (also reachable as `/api/healthz`).

## 7. Internal API (api service)
Header `X-Internal-Secret: <INTERNAL_SECRET>` required; missing/wrong → **401**.

- `POST /api/internal/match-ready` `{meta: <meta.json>, events: [<event>]}` → **200** `{match_id, events: <count>}`.
  Upsert by `slug` (re-upload replaces fields and **replaces** all events), sets status `ready`.
  Validation → **422**: `duration_s > 0`, `price_cents > 0`, colors `#RRGGBB`, slug `^[a-z0-9-]{1,64}$`,
  each event: `0 ≤ video_t ≤ duration_s`, `minute` 0–130, valid `type`, `team` rule of §4, possession home 0–100.
- `GET /api/internal/schedule/state` → **200**
  `{now, matches: [{id, slug, duration_s}] (ready only), broadcasts: [{id, match_id, starts_at, ends_at, created_by}]}`
  where broadcasts = all with `ends_at > now − 1 h`, ordered by `starts_at`.
- `POST /api/internal/schedule/extend` `{broadcasts: [{match_id, starts_at}]}` → **200**
  `{created: [{id, match_id, starts_at, ends_at}], rejected: [{index, reason}]}`. Items are checked in order;
  accepted items count for later items. Reject reasons: `unknown_match` (missing or not ready),
  `in_past` (`starts_at < now − 60 s`), `over_capacity` (more than 3 broadcasts would overlap at any instant
  of its interval). `created_by = "scheduler"`, `price_cents` copied from the match.
- `GET /api/internal/broadcasts/upcoming` → **200** list of `{id, match_id, slug, starts_at, ends_at, duration_s}`
  for broadcasts with `ends_at > now` and `starts_at ≤ now + 10 min`, ordered by `starts_at` (origin agent).
- `POST /api/internal/broadcasts/{id}/started` and `.../finished` → **200** `{id, started_at|finished_at}`;
  idempotent (first time wins); unknown → **404**.
- `POST /api/internal/broadcasts/start-now` → **201** `{created: [Broadcast]}`: creates **2** broadcasts with
  `starts_at = now` using distinct random ready matches, preferring matches not among the last 2 broadcasts
  (by `starts_at`). If only 1 ready match exists, create 1. If none → **409** `no_ready_matches`.
  Ignores the capacity cap (it is a test/demo tool). `created_by = "start-now"`.

## 8. live-stats service
- `GET /stats/broadcasts/{id}` → **200**, unknown broadcast → **404**:
```json
{
  "broadcast_id": 1, "status": "live", "elapsed_s": 37.0, "duration_s": 90, "minute": 37,
  "match": {"id": 1, "title": "...", "home_team": "...", "away_team": "...", "home_color": "#...", "away_color": "#..."},
  "score": {"home": 1, "away": 0},
  "stats": {"possession": {"home": 55, "away": 45},
            "shots": {"home": 3, "away": 1}, "shots_on_target": {...}, "corners": {...},
            "fouls": {...}, "yellow": {...}, "red": {...}},
  "events": [{"video_t": 12.5, "minute": 9, "type": "goal", "team": "home", "player": "...", "detail": {}}]
}
```
  - `elapsed_s` = clamp(now − starts_at, 0, duration_s). scheduled → 0; finished → duration_s.
  - `minute` = floor(elapsed_s / duration_s × 90), clamped 0–90.
  - Only events with `video_t ≤ elapsed_s` count. `events` excludes `possession`, ordered by `video_t`.
  - `score` = count of `goal` per team. `shots` = shot + shot_on_target + goal; `shots_on_target` = shot_on_target + goal;
    `corners`, `fouls`, `yellow`, `red` = counts of that type.
  - `possession` = latest `possession` event ≤ elapsed; none → 50/50.
  - Response header `Cache-Control: public, max-age=<CACHE_TTL_S>`; responses may be cached in memory for `CACHE_TTL_S`.
- `GET /stats/healthz` → **200** `{"status":"ok"}`.

## 9. Test hooks (only when `NINETYPLUS_TEST_MODE=1`; otherwise **404**)
- `X-Test-Now` header (see §3) on any endpoint of api and live-stats.
- `POST /api/internal/test/reset` (needs `X-Internal-Secret`) → **200**; truncates all tables.
- `GET /api/docs` (Swagger UI) and `GET /api/openapi.json` → **200**; in production both are **404**.

## 10. Scheduler algorithm (`functions/broadcast-scheduler/scheduler.py`)
Pure, deterministic given `rng`:
```python
def plan_broadcasts(now: datetime, matches: list[dict], broadcasts: list[dict], rng: random.Random,
                    horizon_s=1800, gap_range_s=(60, 300), max_concurrent=3,
                    min_upcoming=3) -> list[dict]:
    # matches: [{"id", "duration_s"}]; broadcasts: [{"match_id", "starts_at", "ends_at"}] (existing)
    # returns NEW broadcasts: [{"match_id", "starts_at"}] sorted by starts_at
```
Rules (existing + new broadcasts together):
1. No ready matches → `[]`.
2. **Coverage**: from `now` to the last planned end, at least 1 broadcast is live at every instant. If nothing is
   live at `now`, the first new broadcast starts at `now`.
3. **Gap**: each new start = previous start + uniform random in `gap_range_s`; if that would leave a moment with
   nothing live, start instead at the moment the last live broadcast ends (coverage wins).
4. **Capacity**: never more than `max_concurrent` live at any instant; if a start would exceed it, move it to the
   moment one ends.
5. **Horizon**: keep adding until the latest start ≥ `now + horizon_s` **and** there are at least `min_upcoming`
   broadcasts starting after `now` (the latter may go beyond the horizon).
6. **Repeats**: the match must not be one of the last 2 picks (ordered by starts_at, existing included) when ≥ 3
   matches are ready; with exactly 2 ready, not the last 1; with 1 ready, no restriction. Random among allowed.
`main.py` (`broadcast_tick`): GET state → `plan_broadcasts(...)` → POST extend; then, if `ORIGIN_VM` is set, start
that VM when its status is TERMINATED/STOPPED. Returns 200 with `{created, rejected}` counts.

## 11. on-match-upload (`functions/on-match-upload/main.py`)
CloudEvent `google.cloud.storage.object.v1.finalized`. Only acts on object names matching
`^matches/([a-z0-9-]+)/meta\.json$`; everything else is ignored (log + return). Reads `meta.json` and
`events.json` from the same bucket/prefix and POSTs them to `/api/internal/match-ready` with the secret header.
Missing `events.json` → posts `events: []`.

## 12. Tests (owned by the test author; written from this spec only)
- Location: `tests/backend/` (pytest). Runner: `scripts/test-backend.sh` starts `tests/docker-compose.test.yml`
  (postgres + api + live-stats built from `app/api` and `app/live-stats`, test mode on, fixed secrets), waits for
  health, runs pytest in a local venv, tears down.
- Black-box over HTTP (`API_URL` default `http://localhost:18000`, `STATS_URL` default `http://localhost:18001`,
  `INTERNAL_SECRET` default `test-internal-secret`, `WATCH_TOKEN_SECRET` default `test-watch-secret`).
- Unit tests may import `functions/broadcast-scheduler/scheduler.py` (`plan_broadcasts`) directly.
- Use `/api/internal/test/reset` and `X-Test-Now` for isolation and time control.

---

## 13. Clarifications (added after edge-case review; these override anything above)

**C1 Caching.** live-stats caches the **DB data** of a broadcast (broadcast row, match, events) per broadcast id for
`CACHE_TTL_S`, and always computes the response for the effective "now" (so `X-Test-Now` and the minute stay exact).
The cache is bounded (e.g. LRU of a few hundred broadcasts). The test compose sets `CACHE_TTL_S=0` (no caching).

**C2 Clocks.** Stored timestamps (`created_at`, `started_at`, `finished_at`) use the effective now (so `X-Test-Now`
applies). JWT `iat`/`exp` use the **real** clock. The test compose uses `JWT_SECRET=test-jwt-secret`, so tests may
forge tokens (expired, wrong signature, `alg: none`); all must give 401.

**C3 Intervals and capacity.** A broadcast occupies the half-open interval `[starts_at, ends_at)`. Touching intervals
do not overlap. `over_capacity` means the peak number of simultaneously live broadcasts within the new interval
(existing + already-accepted items of the same batch + the new one) would exceed 3.

**C4 plan_broadcasts details.**
- Inputs/outputs use timezone-aware UTC `datetime` objects (`starts_at`, `ends_at`, `now`). `matches` items: `{"id", "duration_s"}`.
- New starts are never earlier than `now`.
- The planner walks forward in time from `now` and also fills holes between existing broadcasts: whenever nothing
  would be live, a new broadcast starts at the beginning of that hole. Invariants (what tests assert):
  (a) ≥ 1 live at every instant of `[now, latest end]`; (b) ≤ `max_concurrent` live at every instant;
  (c) output sorted by `starts_at`; (d) repeat rule; (e) latest start ≥ `now + horizon_s` and ≥ `min_upcoming`
  starts after `now` (existing + new); (f) for consecutive starts, the gap is within `gap_range_s` **or** the later
  start equals the end of some broadcast (coverage/capacity moved it); (g) same `rng` seed → same output.
- If existing broadcasts already satisfy everything, return `[]`.

**C5 Ids.** Path ids that are not integers → 422 (FastAPI default) or 404; ids that don't fit in a 32-bit signed int
→ 404. **Never 500.** Ids are not guaranteed to restart after reset; tests must never hard-code ids.

**C6 Error bodies.** Coded errors use a string `detail` (`email_taken`, `invalid_credentials`, `already_owned`,
`broadcast_finished`, `no_ticket`, `not_started`, `no_ready_matches`). Validation errors use FastAPI's default 422
body (`detail` is a list).

**C7 Optional auth.** `GET /api/schedule`: no `Authorization` header → anonymous; a present but invalid/expired token → 401.

**C8 Order of checks.**
- purchase: 401 → 422 (body) → 404 → 410 → 409
- watch token: 401 → 404 → 410 → 403 (`no_ticket`) → 409 (`not_started`)
- extend item: `unknown_match` → `in_past` → `over_capacity`
- internal endpoints: 401 (secret) before anything else

**C9 Boundaries.** `in_past` iff `starts_at < now − 60 s` (exactly −60 s is accepted). Watch token allowed iff
`now ≥ starts_at − 30 s` (exactly −30 s allowed). Schedule `upcoming` window is inclusive: `starts_at ≤ now + 1200 s`.
live-stats includes an event iff `video_t ≤ elapsed_s`.

**C10 Auth inputs.** Emails are validated with pydantic `EmailStr`, compared case-insensitively on register and login.
Password length 8–128 characters → else 422 (long passwords must not cause a 500; pre-hash or use argon2).
display_name is stripped; empty after stripping → 422.

**C11 start-now picks.** "Last 2" = the 2 broadcasts with the latest `starts_at` (future ones included). Pick distinct
matches, preferring ones not in that set; if fewer than 2 such matches exist, fill with other distinct ready matches.
1 ready match → 1 broadcast. 0 → 409.

**C12 minute.** `minute = floor(elapsed_s * 90 / duration_s)` clamped 0–90 (multiply before dividing).

**C13 Test-mode-off behaviour** (`X-Test-Now` ignored, reset → 404) is not covered by the automated suite.

**C14 Planner priorities.** When rules conflict: capacity > coverage > repeat > gap. While filling a hole, if no
repeat-allowed match fits, a repeat-disallowed match may be used (coverage beats repeat). A hole that cannot be filled
without exceeding capacity is left empty. `max_concurrent < 1` → `ValueError`.

**C15 Input ranges.** Regex checks use full-string matching (a trailing newline is invalid). `starts_at` in extend and
the `X-Test-Now` value must be within years 2000–2100 → else 422. Over-long strings for DB columns → 422, never 500.

**C16 Robustness.** Concurrent match-ready calls for the same new slug must all succeed (200) and leave one match.
on-match-upload: invalid JSON in meta/events → log and skip (no retry); `meta.slug` must equal the slug in the object
path, else skip; api 5xx or connection error → raise (the trigger retries). broadcast_tick: the origin-VM watchdog runs
first and independently; if the api is unreachable or returns 5xx the function returns **502** with
`{"error": "..."}`; a VM in `TERMINATED`, `STOPPED` or `SUSPENDED` state is started/resumed.

**C17 DB connections.** Each api/live-stats process uses a small pool (`pool_size=5, max_overflow=5, pool_timeout=10`).

## 14. Origin agent (`app/origin/agent.py`; implementation notes and small deviations)

- Output: `{HLS_ROOT}/<id>/index.m3u8` + `seg_NNNNNN.ts`. The first segment number is `floor(offset_s / 2)`
  (+1 after an ffmpeg restart), so segment names never repeat within a broadcast and the media sequence follows the
  video position. Only the first video and first audio stream are mapped (data/tmcd tracks stall the HLS muxer).
- Late start / agent restart: the stale `<id>/` dir is wiped and ffmpeg starts with `-ss (now - starts_at)`.
  An ffmpeg restart during the same agent run does **not** wipe the dir; the new playlist starts with
  `#EXT-X-DISCONTINUITY` (`discont_start`).
- `MAX_RESTARTS` (default 5) bounds restarts. If ffmpeg dies non-zero and restarts are used up, or it dies within the
  last 2 s, the agent appends `#EXT-X-ENDLIST` to the playlist itself and **also** reports `finished`
  (log event `gave_up` resp. `finished`), so players stop cleanly.
- `started` is reported once the first `index.m3u8` exists; reports retry with backoff (1 s → 30 s, up to 30 min, 404 stops).
- Cache: `{CACHE_DIR}/<slug>/video.mp4` + `generation`; re-downloaded only if the GCS object generation changes;
  if GCS is unreachable but a cached copy exists, the cached copy is used.
- Cleanup: `{HLS_ROOT}/<id>/` is removed `HLS_RETENTION_S` after the end; dirs not owned by the running agent
  (left by an earlier run) are removed once their newest file is older than `HLS_RETENTION_S`.
- Logs: one JSON object per line with `ts`, `event` (`agent_up, scheduled, download, download_failed, start, started,
  started_reported, restart, finished, finished_reported, gave_up, skipped, cleanup, poll_failed, worker_error`) and
  `bid`/`slug` where relevant.
- origin-vm: nginx listens on **8082** (firewall `allow_pods_to_origin` now opens 8082, matching `k8s/video-edge.yaml`).
  Terraform uploads `app/origin/{agent.py,requirements.txt}` to `gs://<media bucket>/deploy/origin/`; the startup
  script installs them into a venv and runs the systemd unit `ninetyplus-origin` (env in `/etc/ninetyplus/origin.env`,
  `INTERNAL_SECRET` from instance metadata `internal-secret`, `API_BASE_URL` = the Ingress IP).
- **video-edge signs segment lines:** the edge rewrites every `.ts` line of a playlist to `seg_N.ts?md5=…&expires=…` (same token as the playlist request), so any player that resolves segments relative to the playlist (hls.js, Safari native) stays signed.

## 15. v2 additions (decided 2026-12-05 night): interruption + refund, late-join price, richer match data
All additions are backwards compatible: existing fields keep their meaning; new fields are added.

### 15.1 Interrupted broadcasts and refunds
- New column `broadcasts.interrupted_at` (null). New internal endpoint
  `POST /api/internal/broadcasts/{id}/interrupted` → **200** `{id, interrupted_at}`; idempotent (first time wins);
  unknown → **404**; if now ≥ `ends_at` (the broadcast already ran to its end) → **409** `broadcast_finished`.
- The origin agent calls it (instead of `finished`) whenever it gives up on a broadcast before `ends_at`
  (corrupt/missing video, restarts exhausted), **at any point**: before the first segment or mid-match. No time tolerance.
  It still appends `#EXT-X-ENDLIST`. A normal run to the end keeps calling `finished`.
- Status: `interrupted` whenever `interrupted_at` is set (takes precedence over the time-derived status, also after `ends_at`).
  Interrupted broadcasts appear in neither `live` nor `upcoming` of `/api/schedule`.
- Every ticket of the broadcast is refunded when it is interrupted: new ticket columns `refunded_at` (null) and
  `refund_cents` (null; = the ticket's `price_cents`). Tickets bought before interruption only (purchase is refused after).
- Errors: purchase or watch token on an interrupted broadcast → **410** `broadcast_interrupted`
  (checked where `broadcast_finished` is checked today, before it).
- For the scheduler, an interrupted broadcast ends at `interrupted_at`: `/api/internal/schedule/state` reports
  `ends_at = interrupted_at` for it, and the `extend` capacity check uses the same effective end.
- live-stats: `status: "interrupted"`, `elapsed_s` frozen at `interrupted_at − starts_at` (clamped as before).

### 15.2 Late-join price
- `current_price_cents(b, now)`: scheduled → `price_cents`; live → `floor(price_cents × max(0.5, 1 − elapsed_s / duration_s))`
  (drops linearly over the first half, floor 50%); finished/interrupted → `null`.
- `Broadcast` gains `current_price_cents` (int or null). Purchase charges it: `Ticket.price_cents` = current price at purchase.
  `Broadcast.price_cents` stays the full price (shown struck through).

### 15.3 Richer match data (all from our own files/API, no external calls)
- `meta.json` gains **optional** fields (absent → null); `Match` returns them all:
  - `home_short`, `away_short`: 3 upper-case letters.
  - `venue` (text), `attendance` (int ≥ 0), `referee` (text), `weather`: `{"temp_c": int, "condition": text}`.
  - `home_form`, `away_form`: last 5 results, string of `W`/`D`/`L` (exactly 5 chars, newest last).
  - `head_to_head`: `{"home_wins": int, "draws": int, "away_wins": int}`.
  - `tagline`: one-line preview with some personality (≤ 140 chars).
  - `lineups`: `{"home": Lineup, "away": Lineup}`, `Lineup = {"formation": "4-3-3", "players": [{"number": 1-99, "name": text, "pos": "GK"|"DF"|"MF"|"FW"}] (exactly 11), "bench": [same, 0-9]}`.
  Validation → **422** like the other meta fields when present but malformed.
- Events gain an optional `text` field (a commentary line, ≤ 200 chars), and a new type `commentary`
  (team optional, no stat effect) for flavour lines between real events. Commentary events appear in `events`.
- live-stats response gains:
  - `momentum`: list of `{"from_minute": m, "home": x, "away": y}` for consecutive 5-minute buckets up to the current minute;
    pressure per team = 3 × goals + 2 × shots_on_target + 1 × (shots + corners) in that bucket (shot/shot_on_target/goal events
    count once by their own weight; i.e. goal 3, shot_on_target 2, shot 1, corner 1).
  - `last_goal`: the latest goal event ≤ elapsed (or null), for the goal toast.
- `/api/schedule` `Broadcast` gains, for **live** broadcasts only (null otherwise): `live: {"minute": int, "score": {"home","away"}}`
  (same rules as live-stats), so the home page and the ticker need no extra calls; and `tickets_sold` (int) for every broadcast.
- `data/generate_fake_events.py` produces all of the above (deterministic per seed), with fictional teams/people only,
  commentary lines with some humour, and ~1 commentary line per 5 match-minutes.

### 15.4 Implementation notes (backend implementer, where §15 left a choice)
- `Ticket` responses gain `refunded_at` (null) and `refund_cents` (null). `tickets_sold` counts all tickets, refunded ones included.
- Repeating `/interrupted` on an already interrupted broadcast returns the stored `interrupted_at` (200), even after `ends_at`;
  the 409 only applies to a first report at/after `ends_at`. `/internal/broadcasts/upcoming` skips interrupted broadcasts.
- `schedule/state` and the `extend` capacity check use `interrupted_at` verbatim as the end (an interruption before
  `starts_at` yields an empty interval that overlaps nothing); the state's 1 h lookback uses the same effective end.
- `current_price_cents` is computed exactly (rational arithmetic on microseconds), then floored.
- Events (live-stats `events`, `last_goal`) always carry `text` (null when absent). `commentary` events add no pressure.
- `momentum` buckets: `from_minute` = 0, 5, … up to and including the bucket that contains the current `minute`
  (so one bucket at minute 0); events are bucketed by their own `minute` field, events past the last bucket count in it.
- Meta validation details: `formation` = digits separated by `-` (e.g. `4-2-3-1`), player names 1–80 chars,
  `weather.temp_c` −100..100, `venue`/`referee`/`condition` ≤ 200/200/80 chars, `head_to_head` counts ≥ 0.
- Origin: a video still not downloadable `MISSING_VIDEO_GRACE_S` (default 10 s) after `starts_at` → `interrupted`.
  An ffmpeg give-up reports `interrupted` iff now < `ends_at`, else `finished`. A 409 reply to a report is final (no retry).
