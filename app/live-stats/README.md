# 90+ live-stats

Read-only FastAPI service (port 8001): `GET /stats/broadcasts/{id}` returns score, stats and the events
that have happened so far in a broadcast, computed from the match events and the broadcast start time.
`GET /stats/healthz` for probes. The contract is `docs/backend-spec.md` section 8.

It never writes to the database; the api owns the schema. On startup it waits (up to 120 s) for Postgres
and the api's tables.

## Environment

| Var | Default |
|---|---|
| `DATABASE_URL` | required, same database as the api |
| `CACHE_TTL_S` | `2` (seconds the broadcast/match/events rows are cached in memory per broadcast, LRU of 500; also `Cache-Control: public, max-age=…`) |
| `NINETYPLUS_TEST_MODE` | `0` (`1` honours `X-Test-Now`) |

## Run

```bash
docker build -t ninetyplus-live-stats app/live-stats
docker run --rm -p 8001:8001 \
  -e DATABASE_URL=postgresql+psycopg://ninetyplus:pw@host.docker.internal:5432/ninetyplus \
  ninetyplus-live-stats
curl localhost:8001/stats/healthz
```
