# Chat API

## Files

- `app.py` defines the endpoints, validation, configuration and structured logs.
  Choose `model: "mock-timeout"` to simulate a timeout.
- `providers.py` defines the provider interface and mock, Gemini and shared OpenAI-compatible adapters.
  Groq and Z.ai use their respective model and key settings.
- `router.py` selects providers sequentially and records each attempt.
  It stops on invalid requests, rejects empty responses and records attempt latency.
- `stats.py` stores per-provider counters in Redis and reads them for `GET /stats`.
  If Redis is unavailable, the endpoint returns zero counters with `available: false`.
- `tests/conftest.py` supplies a fake counter store to every test.
  `tests/test_stats.py` checks counters, response shape and Redis failure behavior.
- `Dockerfile` builds the gateway image and `.dockerignore` excludes local files.
  `docker-compose.yml` runs the gateway with Redis and a persistent data volume.
- `tests/test_routing.py` tests routing, adapter payloads and empty responses.
  All provider HTTP traffic in the tests uses in-memory transports.
- `tests/test_app.py` exercises responses and validation with an in-process client.
  Tests make no external provider calls.
- `requirements.txt` lists runtime and test dependencies.
  Install them into a virtual environment using the commands below.
- `tests/test_gemini.py` checks Gemini using an in-memory HTTP transport.
  It covers translation, parsing, blocked responses, status codes and timeouts.
- `.env.example` lists configuration variables.
  Set each provider's `*_API_KEY` and `*_MODEL` in `.env` or the environment.
- `.gitignore` excludes local environment files and generated Python files.
  `decisions.md` contains existing project notes and is unused by the app.

## Run in PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log
```

## Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

`auto` tries Gemini, Groq and Z.ai in order. Set `provider` to `gemini`, `groq` or `zai` to pin one.
Use `provider: "mock"` for local responses. Real providers use their configured models.
Gemini STOP and MAX_TOKENS map to `stop` and `length`. SAFETY and prompt blocks return `content_blocked`.
Usage is null when metadata is absent. Mock token counts are zero.
Failed attempts include `error_code`. Z.ai requests run one at a time per app process.
Empty content triggers fallback in auto mode. Limits reject out-of-range values.

## Run with Compose

Create `.env` from `.env.example` if needed, then fill in provider settings.
Compose supplies `REDIS_URL=redis://redis:6379/0` to the gateway. Outside Compose,
the default is `redis://localhost:6379/0`.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose up --build
```

Open `http://localhost:8000/stats` to view counters. Each provider attempt counts
once, including failures. Tests use the fake store and need no running Redis.
