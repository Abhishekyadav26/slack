from __future__ import annotations

import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from .config import settings
from .db import SummaryLogEntry, SummaryStore
from .llm import summarizer
from .slack import (
    MODAL_CALLBACK_ID,
    SlackConversation,
    SlackRequestError,
    SlackService,
    build_summary_modal,
    channel_shortcut_context,
    clamp_text,
    format_conversation_for_llm,
    parse_form_payload,
    parse_modal_submission,
    render_slack_summary,
    verify_slack_signature,
)


@dataclass
class SummaryJob:
    channel_id: str
    channel_name: str
    kind: str
    source_ts: str | None
    response_url: str | None
    thread_ts: str | None
    limit: int
    requested_by: str | None = None
    source_excerpt: str = ""
    summary_title: str = ""


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = SummaryStore(settings.database_url, settings.summaries_table)
    await store.start()
    app.state.summary_store = store
    yield
    await store.close()


app = FastAPI(title=settings.app_name, lifespan=lifespan)
slack = SlackService(settings.slack_bot_token)


def _reply_acknowledgement(message: str) -> JSONResponse:
    return JSONResponse(
        {
            "response_type": "ephemeral",
            "text": message,
        }
    )


async def _build_summary_job_from_command(payload: dict[str, str]) -> SummaryJob:
    channel_id = payload.get("channel_id", "")
    channel_name = payload.get("channel_name") or channel_id
    response_url = payload.get("response_url") or ""
    text = (payload.get("text") or "").strip()
    thread_ts = None
    kind = "channel"
    source_ts = None
    limit = settings.summary_default_limit

    for token in text.split():
        if token.startswith("thread:") or token.startswith("ts:"):
            thread_ts = token.split(":", 1)[1].strip()
            kind = "thread"
            source_ts = thread_ts
        elif token.startswith("limit:"):
            try:
                limit = max(1, min(100, int(token.split(":", 1)[1].strip())))
            except ValueError:
                limit = settings.summary_default_limit

    return SummaryJob(
        channel_id=channel_id,
        channel_name=channel_name,
        kind=kind,
        source_ts=source_ts,
        response_url=response_url,
        thread_ts=thread_ts,
        limit=limit,
    )


def _build_summary_job_from_modal_submission(payload: dict[str, Any]) -> SummaryJob:
    submission = parse_modal_submission(payload)
    scope = submission["scope"]
    thread_ts = submission["message_ts"] if scope == "thread" else None
    return SummaryJob(
        channel_id=submission["channel_id"],
        channel_name=submission["channel_name"],
        kind=scope,
        source_ts=submission["message_ts"],
        response_url=None,
        thread_ts=thread_ts,
        limit=submission["limit"],
        requested_by=submission["requested_by"] or None,
        source_excerpt=submission["message_text"],
        summary_title=submission["channel_name"],
    )


async def _collect_conversation(job: SummaryJob) -> SlackConversation:
    if job.kind == "thread" and job.thread_ts:
        messages = await slack.fetch_thread_replies(job.channel_id, job.thread_ts, job.limit)
    else:
        messages = await slack.fetch_channel_history(job.channel_id, job.limit)

    return SlackConversation(
        channel_id=job.channel_id,
        channel_name=job.channel_name,
        kind=job.kind,
        source_ts=job.source_ts,
        messages=messages[: settings.summary_max_messages],
    )


async def _log_summary(
    store: SummaryStore | None,
    *,
    job: SummaryJob,
    conversation: SlackConversation,
    summary_text: str,
    summary_json: dict[str, Any],
    transcript: str,
) -> None:
    if store is None or not store.enabled:
        return

    await store.log_summary(
        SummaryLogEntry(
            source_kind=conversation.kind,
            channel_id=conversation.channel_id,
            channel_name=conversation.channel_name,
            source_ts=job.source_ts,
            thread_ts=job.thread_ts,
            limit=job.limit,
            message_count=len(conversation.messages),
            summary_title=conversation.title,
            summary_text=summary_text,
            summary_json=summary_json,
            source_excerpt=clamp_text(transcript, 4000),
            requested_by=job.requested_by,
        )
    )


async def _generate_and_publish_summary(job: SummaryJob, store: SummaryStore | None) -> None:
    if not job.channel_id:
        raise RuntimeError("Missing Slack channel ID")

    conversation = await _collect_conversation(job)
    transcript = format_conversation_for_llm(conversation.messages, settings.summary_max_chars)
    result = await summarizer.summarize(
        context_title=conversation.title,
        transcript=transcript,
    )
    message = render_slack_summary(
        title=conversation.title,
        summary=result.as_dict(),
        message_count=len(conversation.messages),
        source_kind=conversation.kind,
    )

    await _log_summary(
        store,
        job=job,
        conversation=conversation,
        summary_text=message,
        summary_json=result.as_dict(),
        transcript=transcript,
    )

    payload = {
        "response_type": "in_channel",
        "text": message,
    }
    if job.thread_ts:
        payload["thread_ts"] = job.thread_ts

    if job.response_url:
        await slack.post_via_response_url(job.response_url, payload)
    else:
        await slack.post_message(job.channel_id, message, thread_ts=job.thread_ts)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/summaries/recent")
async def recent_summaries(request: Request, limit: int = 10) -> dict[str, Any]:
    if limit < 1:
        raise HTTPException(status_code=400, detail="limit must be at least 1")
    if limit > 50:
        limit = 50

    store = getattr(request.app.state, "summary_store", None) if request is not None else None
    if store is None or not store.enabled:
        return {"items": []}

    return {"items": await store.list_recent(limit)}


@app.post("/slack/summary")
async def slack_summary(request: Request, background_tasks: BackgroundTasks) -> Response:
    raw_body = await request.body()
    try:
        verify_slack_signature(
            raw_body=raw_body,
            timestamp=request.headers.get("X-Slack-Request-Timestamp", ""),
            signature=request.headers.get("X-Slack-Signature", ""),
            signing_secret=settings.slack_signing_secret,
        )
    except SlackRequestError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    form = parse_form_payload(raw_body)
    store: SummaryStore | None = getattr(request.app.state, "summary_store", None)

    if "payload" in form:
        payload = json.loads(form["payload"])
        payload_type = payload.get("type")

        if payload_type in {"message_action", "message_actions", "shortcut"}:
            if not payload.get("channel") or not payload.get("message"):
                raise HTTPException(status_code=400, detail="Shortcut does not include message context")
            trigger_id = payload.get("trigger_id")
            if not trigger_id:
                raise HTTPException(status_code=400, detail="Missing Slack trigger_id")
            await slack.open_modal(trigger_id, build_summary_modal(channel_shortcut_context(payload)))
            return Response(status_code=200)

        if payload_type == "view_submission":
            view = payload.get("view") or {}
            if view.get("callback_id") != MODAL_CALLBACK_ID:
                return JSONResponse({"response_action": "clear"})

            job = _build_summary_job_from_modal_submission(payload)
            background_tasks.add_task(_generate_and_publish_summary, job, store)
            return JSONResponse({"response_action": "clear"})

        raise HTTPException(status_code=400, detail=f"Unsupported interaction payload type: {payload_type}")

    command = form.get("command", "")
    if command != "/summarize":
        raise HTTPException(status_code=400, detail="Unsupported slash command")

    job = await _build_summary_job_from_command(form)
    background_tasks.add_task(_generate_and_publish_summary, job, store)
    return _reply_acknowledgement("Summarizing the current channel.")


@app.post("/cron/digest")
async def cron_digest(
    request: Request,
    background_tasks: BackgroundTasks,
    x_cron_token: str | None = Header(default=None),
) -> JSONResponse:
    if not settings.cron_secret:
        raise HTTPException(status_code=404, detail="Cron endpoint disabled")
    if x_cron_token != settings.cron_secret:
        raise HTTPException(status_code=401, detail="Invalid cron token")

    data = await request.json()
    channel_id = str(data.get("channel_id") or "").strip()
    if not channel_id:
        raise HTTPException(status_code=400, detail="channel_id is required")
    channel_name = str(data.get("channel_name") or channel_id or "digest")
    kind = str(data.get("kind") or "channel")
    thread_ts = data.get("thread_ts")
    limit = int(data.get("limit") or settings.summary_default_limit)
    source_ts = thread_ts if kind == "thread" else None

    job = SummaryJob(
        channel_id=channel_id,
        channel_name=channel_name,
        kind=kind,
        source_ts=source_ts,
        response_url=None,
        thread_ts=str(thread_ts) if thread_ts else None,
        limit=limit,
    )
    store: SummaryStore | None = getattr(request.app.state, "summary_store", None)
    background_tasks.add_task(_generate_and_publish_summary, job, store)
    return JSONResponse({"status": "scheduled", "channel_id": channel_id, "kind": kind})


@app.exception_handler(SlackRequestError)
async def slack_request_error_handler(_: Request, exc: SlackRequestError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=401)


@app.exception_handler(Exception)
async def generic_error_handler(_: Request, exc: Exception) -> PlainTextResponse:
    if isinstance(exc, HTTPException):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    return PlainTextResponse(f"Internal error: {exc}", status_code=500)
