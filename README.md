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

## Run locally

```bash
uvicorn app.main:app --reload
```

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
