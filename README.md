# Chat API

## Files

- `app.py` defines the endpoints, validation, provider selection and structured logs.
  Choose `model: "mock-timeout"` to simulate a timeout.
- `providers.py` defines the provider interface, mock and Gemini adapter.
  Gemini translates messages and maps provider responses to common results and errors.
- `tests/test_app.py` exercises responses and validation with an in-process client.
  Tests make no external provider calls.
- `requirements.txt` lists runtime and test dependencies.
  Install them into a virtual environment using the commands below.
- `tests/test_gemini.py` checks Gemini using an in-memory HTTP transport.
  It covers translation, parsing, blocked responses, status codes and timeouts.
- `.env.example` lists configuration variables.
  Set `GEMINI_API_KEY` and `GEMINI_MODEL` in `.env` or the environment to use Gemini.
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

`auto` selects the mock. Set `provider` to `gemini` to call Gemini directly.
Gemini always uses `GEMINI_MODEL`; the request's `model` field applies to the mock.
Gemini STOP and MAX_TOKENS map to `stop` and `length`. SAFETY and prompt blocks return `content_blocked`.
Usage is null when Gemini omits metadata. Mock token counts are zero.
There is no fallback. Limits reject out-of-range values.
