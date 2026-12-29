# Mock chat API

## Files

- `app.py` defines the endpoints, validation, mock provider, configuration and structured logs.
  Choose `model: "mock-timeout"` to simulate a timeout.
- `tests/test_app.py` exercises responses and validation with an in-process client.
  Tests make no external provider calls.
- `requirements.txt` lists runtime and test dependencies.
  Install them into a virtual environment using the commands below.
- `.env.example` documents the optional mock model setting.
  Set `MOCK_MODEL` in `.env` or the environment to override `mock-v1`.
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

The only provider is `mock` (also selected by `auto`). Usage counts are zero because the mock does not tokenize. Limits are enforced by rejecting out-of-range values.
