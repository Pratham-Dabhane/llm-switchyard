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