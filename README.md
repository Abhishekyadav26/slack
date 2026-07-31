# Slack Thread / Channel Summarizer

Small FastAPI Slack app that summarizes either:

- the current channel via `/summarize`
- a selected message thread via a message shortcut modal
- a scheduled digest via `/cron/digest`

It uses one LLM call per request when `OPENAI_API_KEY` is configured. If no API key is present, it falls back to a simple extractive summary so the app still runs.

## What it does

- Verifies Slack requests with the signing secret
- Opens a proper modal from the message shortcut flow before summarizing
- Pulls channel history with `conversations.history`
- Pulls thread replies with `conversations.replies`
- Sends a structured summary back to Slack
- Logs summaries to Postgres when `DATABASE_URL` is configured
- Exposes recent summaries at `GET /summaries/recent`
- Supports an optional daily digest endpoint behind `CRON_SECRET`

## Setup

1. Create a Slack app.
2. Add a slash command:
   - Command: `/summarize`
   - Request URL: `https://your-host/slack/summary`
3. Enable Interactivity and point the Request URL to the same endpoint.
4. Add a message shortcut and point it at the same Request URL.
5. Add OAuth scopes:
   - `commands`
   - `chat:write`
   - `channels:history`
   - `groups:history`
   - `im:history`
   - `mpim:history`
6. Install the app to your workspace.

## Environment

Copy `.env.example` to `.env` and fill in:

- `SLACK_SIGNING_SECRET`
- `SLACK_BOT_TOKEN`
- `OPENAI_API_KEY`
- `OPENAI_MODEL`
- `DATABASE_URL` if you want Postgres logging
- `CRON_SECRET` if you want the digest endpoint

## How the code connects

```
Slack sends request → FastAPI (app/main.py) routes
  │
  ├─ POST /slack/summary
  │     │
  │     ├─ slack.py: verify_slack_signature() validates the signing secret
  │     ├─ slack.py: parse_form_payload() parses the form body
  │     ├─ main.py: parse_modal_submission() or _build_summary_job_from_command()
  │     │     extracts channel_id, thread_ts, limit, scope (thread vs channel)
  │     ├─ main.py: _collect_conversation() calls SlackService methods in slack.py
  │     │     ├─ slack.py: fetch_channel_history() → conversations.history
  │     │     └─ slack.py: fetch_thread_replies() → conversations.replies
  │     ├─ main.py: _generate_and_publish_summary()
  │     │     ├─ slack.py: format_conversation_for_llm() builds the transcript text
  │     │     ├─ llm.py: summarizer.summarize() calls OpenAI (or extractive fallback)
  │     │     ├─ slack.py: render_slack_summary() formats the result for Slack
  │     │     ├─ main.py: _log_summary() writes to Postgres via db.py
  │     │     └─ slack.py: post_message() or post_via_response_url() sends back to Slack
  │     └─ main.py: _build_summary_job_from_modal_submission() handles modal submissions
  │
  ├─ GET /summaries/recent
  │     └─ db.py: SummaryStore.list_recent() queries Postgres
  │
  └─ POST /cron/digest
        └─ main.py: cron_digest() validates CRON_SECRET, then uses same flow as above

Key modules:
- app/config.py   — reads env vars (SLACK_SIGNING_SECRET, SLACK_BOT_TOKEN, etc.)
- app/slack.py    — Slack API client (AsyncWebClient), signature verification, formatting
- app/llm.py      — LLM summarization (OpenAI or extractive fallback)
- app/db.py       — asyncpg connection, summary logging and retrieval
- app/main.py    — FastAPI routes, job orchestration, modal parsing
```

## Run locally

```bash
# Copy .env.example to .env, fill in secrets, then:
bash start.sh
```

Or with uvicorn directly (make sure `.env` is loaded):

```bash
source venv/bin/activate && uvicorn app.main:app --reload
```

## Exposing locally via ngrok

For Slack development, expose the local app with ngrok:

```bash
ngrok http 8000
```

Use the `https://*.ngrok-free.app` URL as your Slack Request URL at `https://api.slack.com/apps`.
Notes:
- The free-tier ngrok URL rotates on every restart — update Slack's config each time.
- For a stable URL, sign up at ngrok.com, set your authtoken (`ngrok config add-authtoken <token>`), and use `ngrok http --domain=your-sub.ngrok-free.app 8000`.
- The ngrok inspection dashboard is at `http://127.0.0.1:4040`.

## API

- `GET /health`
- `GET /summaries/recent?limit=10`
- `POST /slack/summary`
- `POST /cron/digest`

## Deploy

### Docker

Build the image and run it with `PORT` and the app env vars set.

### Render

Use `render.yaml` in the repo root. The app is configured as a Docker web service with `/health` as the health check.

### Railway

Use `railway.toml` in the repo root. Railway will build from the Dockerfile and start the app with Uvicorn.

## Notes

- Slash commands cannot be invoked inside message threads, so thread summarization is handled by the message shortcut modal flow.
- The modal lets the user choose between summarizing just the thread or the wider channel, plus a message window size.
- The summarizer truncates very large transcripts so Slack messages stay readable.
