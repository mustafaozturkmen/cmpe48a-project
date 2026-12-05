# 90+ api

FastAPI service (port 8000) for auth, catalog, schedule, purchases, signed watch URLs and the internal
endpoints used by the Cloud Functions and the origin agent. The contract is `docs/backend-spec.md`.

Layout: `app/main.py` (app + error handler), `config.py` (env), `clock.py` (the single "now"),
`db.py` (engine, startup `create_all` with retry), `models.py`, `schemas.py` (request bodies),
`serializers.py` (JSON shapes), `security.py` (bcrypt, JWT, auth dependencies), `routers/`.

## Environment

| Var | Default |
|---|---|
| `DATABASE_URL` | required, e.g. `postgresql+psycopg://ninetyplus:pw@postgres:5432/ninetyplus` |
| `JWT_SECRET`, `WATCH_TOKEN_SECRET`, `INTERNAL_SECRET` | required |
| `TOKEN_GRACE_S` | `60` |
| `JWT_TTL_S` | `86400` |
| `NINETYPLUS_TEST_MODE` | `0` (`1` enables `X-Test-Now` and `POST /api/internal/test/reset`) |

## Run

```bash
docker build -t ninetyplus-api app/api
docker run --rm -p 8000:8000 \
  -e DATABASE_URL=postgresql+psycopg://ninetyplus:pw@host.docker.internal:5432/ninetyplus \
  -e JWT_SECRET=dev -e WATCH_TOKEN_SECRET=dev -e INTERNAL_SECRET=dev ninetyplus-api
curl localhost:8000/healthz
```

On startup the service waits up to 60 s for Postgres and creates the schema (`create_all`).
OpenAPI docs: `/api/docs`.
