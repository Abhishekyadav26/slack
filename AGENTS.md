# Repository Guidelines

## Project Structure & Module Organization

Small FastAPI Slack summarizer. Source code in `app/`:

- `app/main.py` - FastAPI routes and request flow
- `app/slack.py` - Slack API helpers, modal parsing, formatting
- `app/llm.py` - summary generation
- `app/db.py` - Postgres logging and recent-summary storage
- `app/config.py` - environment-backed settings

Tests: `tests/test_app.py`. Top-level config: `pyproject.toml`, `requirements.txt`, `Dockerfile`, `render.yaml`, `railway.toml`.

## Dev Environment Setup

1. Install deps: `python -m pip install -r requirements.txt -r requirements-dev.txt` (must use the project venv at `./venv/bin/python`, not system Python — `aiohttp` is a transitive dep of `slack_sdk` that is **not** in `requirements.txt` but is needed at runtime).
2. Copy `.env.example` to `.env` and fill in `SLACK_SIGNING_SECRET`, `SLACK_BOT_TOKEN`, and optional `OPENAI_API_KEY`, `DATABASE_URL`, `CRON_SECRET`.
3. Use `start.sh` to run the app — it loads `.env` into the environment before starting uvicorn: `bash start.sh`
4. Or manually: `source venv/bin/activate && uvicorn app.main:app --host 0.0.0.0 --port 8000`

**Critical**: the `.env` file is **not** auto-loaded by uvicorn. Starting uvicorn directly without sourcing `.env` causes `SLACK_SIGNING_SECRET` to be empty and all Slack requests return 401. The `start.sh` script handles this.

## Build, Test, and Development Commands

- `bash start.sh` - run the API locally (loads `.env`, port 8000)
- `python -m pytest` - run the test suite (uses `fastapi.testclient.TestClient`, no real Slack/DB needed)
- `python -m compileall app` - quick syntax check
- `docker build -t slack-thread-summarizer .` - build container image

## Coding Style & Naming Conventions

Standard Python 3.11+: 4-space indent, `snake_case` for functions/variables, `PascalCase` for classes, type hints on public helpers. PEP 8, no formatter or linter configured. Keep modules focused; prefer small private helpers over large inline blocks.

## Testing Guidelines

Tests in `tests/test_app.py` use pytest naming (`test_*`). They mock Slack, OpenAI, and DB — keep tests isolated from real services. Run with `python -m pytest`.

## ngrok / External Access

The app runs on port 8000. Use ngrok for temporary public URLs (e.g. Slack dev hooks):
- `ngrok http 8000` — free tier, URL rotates on restart
- Permanent URL: sign up at ngrok.com, set `ngrok config add-authtoken`, then `ngrok http --domain=your-sub.ngrok-free.app 8000`
- The ngrok inspection UI is at `http://127.0.0.1:4040` (port 4040, not 4041)

## Commit & Pull Request Guidelines

Short imperative commits (e.g. `Add modal validation`). PRs should describe behavior change, list new env vars or Slack scopes, and include screenshots/sample payloads if UI or Slack responses change.

## Security & Configuration Tips

Do not commit secrets. `.env` is in `.gitignore`. Required env vars: `SLACK_SIGNING_SECRET`, `SLACK_BOT_TOKEN`. Optional: `OPENAI_API_KEY`, `DATABASE_URL`, `CRON_SECRET`. The Dockerfile exposes port 8000.

## Pitfalls

- `aiohttp` is not listed in `requirements.txt` but `slack_sdk` imports it at runtime — install it manually or via `requirements-dev.txt` before testing Slack endpoints
- Starting uvicorn without loading `.env` (e.g. from system Python) causes all Slack requests to fail with 401 "SLACK_SIGNING_SECRET is not configured"
- Port 8000 is hardcoded in `start.sh` and `Dockerfile` — do not change one without the other
- The ngrok free-tier URL changes on every restart; update Slack's Request URL each time unless using a paid ngrok domain
