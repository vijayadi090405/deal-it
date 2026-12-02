# Deal-It v1.8 fixes

## Included
- Search prompts appear immediately as chat bubbles; Deal-It replies are shown below them.
- Enter submits the current prompt; Shift+Enter inserts a newline.
- Search errors and no-result outcomes are shown in the conversation instead of silently disappearing.
- SerpAPI shopping response parsing tolerates malformed individual result records and logs a sanitized diagnostic detail for provider failures.
- A lightweight `/api/ready` endpoint is used by the Windows launcher so startup readiness does not depend on slow AI/local-model health checks.

## API key safety and provider errors
- Do not share `.env` or paste API keys into chats or screenshots. Rotate keys that have been exposed.
- Gemini HTTP 429 means the account/project has reached a rate or usage quota. Code changes cannot create quota; check Google AI Studio usage and billing, then retry when quota is available.
- SerpAPI errors are logged without logging request URLs or credentials. If it still fails, inspect `dealit-startup.log` for the new sanitized `detail=` field.
- Real product prices are shown only when returned by a source. Retailer fallback buttons are search links, not claims of exact product pages.

## Run
1. Extract this ZIP.
2. Open the extracted `Deal-It-v1.5` folder.
3. Put newly rotated keys in `.env` (copy `.env.example` if needed).
4. Double-click `run.bat`.
