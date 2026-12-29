# Decisions

## D1 — Provider order (29 Dec 2026)
Primary: Gemini Flash-Lite — [reason: quota]
Fallback: Groq gpt-oss-120b — [reason: strength vs 100/day]
Backup: Z.ai GLM-4.7-Flash — [reason: free, concurrency 1]
Offline: Ollama(Local) — [reason: free, offline]

### Verified Limits 
- Gemini 3.5 Flash Lite: 15 RPM / 250K TPM / 500 RPD
- Gemini 3.8 Flash: 5 RPM / 250K TPM / 20 RPD
- Groq openai/gpt-oss-120b: 10 RPM / 100 RPD / 8K TPM / 200K TPD
- Z.ai GLM-4.7-Flash: concurrency 1

## D2 — API Contracts
POST /v1/chat takes messages[], provider="auto", temperature 0.2, max_tokens 512, timeout 30s, non-streaming. Every response has request_id + attempts[], one success shape, one error shape. Bad request never falls back; 429/timeout/auth/blocked do.

## D3 - Adapters
Will write my own small adapters per provider instead of using LiteLLM. As there are only 3 providers, will revisit if more are added.