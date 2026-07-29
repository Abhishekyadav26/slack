from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import parse_qs

import httpx
from slack_sdk.errors import SlackApiError
from slack_sdk.web.async_client import AsyncWebClient

from .config import settings


class SlackRequestError(ValueError):
    pass


MODAL_CALLBACK_ID = "summarize_message_modal"


def verify_slack_signature(*, raw_body: bytes, timestamp: str, signature: str, signing_secret: str) -> None:
    if not signing_secret:
        raise SlackRequestError("SLACK_SIGNING_SECRET is not configured")
    if not timestamp or not signature:
        raise SlackRequestError("Missing Slack signature headers")

    try:
        request_ts = int(timestamp)
    except ValueError as exc:
        raise SlackRequestError("Invalid Slack request timestamp") from exc

    if abs(int(time.time()) - request_ts) > 60 * 5:
        raise SlackRequestError("Slack request timestamp is too old")

    base_string = f"v0:{timestamp}:{raw_body.decode('utf-8')}"
    digest = hmac.new(
        signing_secret.encode("utf-8"),
        base_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    expected = f"v0={digest}"
    if not hmac.compare_digest(expected, signature):
        raise SlackRequestError("Slack signature mismatch")


def parse_form_payload(raw_body: bytes) -> dict[str, str]:
    parsed = parse_qs(raw_body.decode("utf-8"), keep_blank_values=True)
    return {key: values[0] if values else "" for key, values in parsed.items()}


def clamp_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def normalize_message_text(message: dict[str, Any]) -> str:
    text = str(message.get("text") or "").strip()
    if text:
        return text
    subtype = message.get("subtype")
    if subtype:
        return f"[{subtype}]"
    return "[no text]"


def message_line(message: dict[str, Any]) -> str:
    user = message.get("user") or message.get("bot_id") or "unknown"
    ts = message.get("ts", "")
    text = normalize_message_text(message).replace("\n", " ").strip()
    return f"- {ts} {user}: {text}"


@dataclass
class SlackConversation:
    channel_id: str
    channel_name: str
    kind: str
    source_ts: str | None
    messages: list[dict[str, Any]]

    @property
    def title(self) -> str:
        if self.kind == "thread" and self.source_ts:
            return f"thread in {self.channel_name or self.channel_id}"
        return self.channel_name or self.channel_id


@dataclass(frozen=True)
class SlackModalContext:
    channel_id: str
    channel_name: str
    message_ts: str
    message_text: str
    user_id: str


class SlackService:
    def __init__(self, bot_token: str):
        self.client = AsyncWebClient(token=bot_token) if bot_token else None

    async def fetch_channel_history(self, channel_id: str, limit: int) -> list[dict[str, Any]]:
        if not self.client:
            raise RuntimeError("SLACK_BOT_TOKEN is not configured")
        response = await self.client.conversations_history(channel=channel_id, limit=limit)
        return list(response.get("messages", []))

    async def fetch_thread_replies(self, channel_id: str, thread_ts: str, limit: int) -> list[dict[str, Any]]:
        if not self.client:
            raise RuntimeError("SLACK_BOT_TOKEN is not configured")
        response = await self.client.conversations_replies(channel=channel_id, ts=thread_ts, limit=limit)
        return list(response.get("messages", []))

    async def post_message(
        self,
        channel_id: str,
        text: str,
        *,
        thread_ts: str | None = None,
    ) -> None:
        if not self.client:
            raise RuntimeError("SLACK_BOT_TOKEN is not configured")
        await self.client.chat_postMessage(channel=channel_id, text=text, thread_ts=thread_ts)

    async def post_via_response_url(self, response_url: str, payload: dict[str, Any]) -> None:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(response_url, json=payload)
            response.raise_for_status()

    async def open_modal(self, trigger_id: str, view: dict[str, Any]) -> None:
        if not self.client:
            raise RuntimeError("SLACK_BOT_TOKEN is not configured")
        await self.client.views_open(trigger_id=trigger_id, view=view)


def build_summary_modal(context: SlackModalContext) -> dict[str, Any]:
    excerpt = clamp_text(context.message_text.strip() or "[no text]", 240)
    return {
        "type": "modal",
        "callback_id": MODAL_CALLBACK_ID,
        "private_metadata": json.dumps(
            {
                "channel_id": context.channel_id,
                "channel_name": context.channel_name,
                "message_ts": context.message_ts,
                "message_text": context.message_text,
                "user_id": context.user_id,
            }
        ),
        "title": {"type": "plain_text", "text": "Summarize"},
        "submit": {"type": "plain_text", "text": "Summarize"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Channel:* <#{context.channel_id}>\n"
                        f"*Source message:* `{context.message_ts}`\n"
                        f"*Preview:* {excerpt}"
                    ),
                },
            },
            {
                "type": "input",
                "block_id": "summary_scope_block",
                "label": {"type": "plain_text", "text": "What should I summarize?"},
                "element": {
                    "type": "static_select",
                    "action_id": "summary_scope_select",
                    "initial_option": {
                        "text": {"type": "plain_text", "text": "Thread"},
                        "value": "thread",
                    },
                    "options": [
                        {
                            "text": {"type": "plain_text", "text": "Thread"},
                            "value": "thread",
                        },
                        {
                            "text": {"type": "plain_text", "text": "Entire channel"},
                            "value": "channel",
                        },
                    ],
                },
            },
            {
                "type": "input",
                "block_id": "message_limit_block",
                "label": {"type": "plain_text", "text": "How many messages should I inspect?"},
                "element": {
                    "type": "static_select",
                    "action_id": "message_limit_select",
                    "initial_option": {
                        "text": {"type": "plain_text", "text": "25"},
                        "value": "25",
                    },
                    "options": [
                        {"text": {"type": "plain_text", "text": "10"}, "value": "10"},
                        {"text": {"type": "plain_text", "text": "25"}, "value": "25"},
                        {"text": {"type": "plain_text", "text": "50"}, "value": "50"},
                    ],
                },
            },
        ],
    }


def parse_modal_submission(payload: dict[str, Any]) -> dict[str, Any]:
    view = payload.get("view") or {}
    metadata_raw = view.get("private_metadata") or "{}"
    metadata = json.loads(metadata_raw)
    values = view.get("state", {}).get("values", {})

    scope_block = values.get("summary_scope_block", {}).get("summary_scope_select", {})
    limit_block = values.get("message_limit_block", {}).get("message_limit_select", {})

    scope = scope_block.get("selected_option", {}).get("value", "thread")
    limit_raw = limit_block.get("selected_option", {}).get("value", "25")
    try:
        limit = int(limit_raw)
    except ValueError:
        limit = 25

    return {
        "channel_id": str(metadata.get("channel_id") or ""),
        "channel_name": str(metadata.get("channel_name") or metadata.get("channel_id") or "unknown"),
        "message_ts": str(metadata.get("message_ts") or ""),
        "message_text": str(metadata.get("message_text") or ""),
        "requested_by": str(payload.get("user", {}).get("id") or metadata.get("user_id") or ""),
        "scope": scope,
        "limit": limit,
    }


def format_conversation_for_llm(messages: Iterable[dict[str, Any]], max_chars: int) -> str:
    lines: list[str] = []
    total = 0
    for message in messages:
        line = message_line(message)
        prospective = total + len(line) + 1
        if prospective > max_chars:
            lines.append("- [truncated]")
            break
        lines.append(line)
        total = prospective
    return "\n".join(lines)


def render_slack_summary(
    *,
    title: str,
    summary: dict[str, Any],
    message_count: int,
    source_kind: str,
) -> str:
    def bullets(items: list[str] | None) -> str:
        if not items:
            return "• None"
        return "\n".join(f"• {item}" for item in items)

    tldr = str(summary.get("tldr") or "").strip() or "No concise summary returned."
    decisions = summary.get("key_decisions") or []
    open_questions = summary.get("open_questions") or []
    action_items = summary.get("action_items") or []
    risks = summary.get("risks") or []

    parts = [
        f"*{title}*",
        f"Source: {source_kind} | Messages analyzed: {message_count}",
        "",
        f"*TL;DR*\n{tldr}",
        "",
        f"*Key decisions*\n{bullets(decisions)}",
        "",
        f"*Open questions*\n{bullets(open_questions)}",
        "",
        f"*Action items*\n{bullets(action_items)}",
        "",
        f"*Risks / blockers*\n{bullets(risks)}",
    ]
    return clamp_text("\n".join(parts), 3800)


def channel_shortcut_context(payload: dict[str, Any]) -> SlackModalContext:
    channel = payload.get("channel") or {}
    message = payload.get("message") or {}
    return SlackModalContext(
        channel_id=str(channel.get("id") or ""),
        channel_name=str(channel.get("name") or channel.get("id") or "unknown"),
        message_ts=str(message.get("ts") or payload.get("message_ts") or ""),
        message_text=str(message.get("text") or ""),
        user_id=str(payload.get("user", {}).get("id") or ""),
    )
