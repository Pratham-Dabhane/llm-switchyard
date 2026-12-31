# Decisions

## D1 — Provider order (29 Dec 2026)
Primary: Gemini Flash-Lite — [reason: quota]
Fallback: Groq gpt-oss-120b — [reason: strength vs 100/day]
Backup: Z.ai GLM-4.7-Flash — [reason: free, concurrency 1]
Offline: Ollama(Local) — [reason: free, offline]


## D2 — API Contracts
POST /v1/chat takes messages[], provider="auto", temperature 0.2, max_tokens 512, timeout 30s, non-streaming. Every response has request_id + attempts[], one success shape, one error shape. Bad request never falls back; 429/timeout/auth/blocked do.

## D3 — Adapters
Will write my own small adapters per provider instead of using LiteLLM. As there are only 3 providers, will revisit if more are added.

## D5 — Bake-off results (31 Dec 2026) 
Bake-off 31 Dec, 10 prompts: Gemini 10/10 median 3758ms, Groq 10/10 median 1015ms, Z.ai unavailable (1305 overload). Order stays Gemini → Groq → Z.ai: equal quality, Gemini quota 500/day wins primary, Groq speed makes it fallback.

## D4 — Stats
per provider count requests, successes, failures by error code, and store latency samples (or total+count for average). Keys like stats:gemini:requests, stats:gemini:success, stats:gemini:fail:provider_rate_limited, stats:gemini:latency_ms_total, stats:gemini:latency_count