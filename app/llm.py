from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from openai import AsyncOpenAI

from .config import settings


@dataclass
class SummaryResult:
    tldr: str
    key_decisions: list[str]
    open_questions: list[str]
    action_items: list[str]
    risks: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "tldr": self.tldr,
            "key_decisions": self.key_decisions,
            "open_questions": self.open_questions,
            "action_items": self.action_items,
            "risks": self.risks,
        }


class Summarizer:
    def __init__(self, api_key: str, model: str):
        self.model = model
        self.client = AsyncOpenAI(api_key=api_key) if api_key else None

    async def summarize(self, *, context_title: str, transcript: str) -> SummaryResult:
        if self.client:
            return await self._summarize_with_llm(context_title=context_title, transcript=transcript)
        return self._fallback_summary(transcript)

    async def _summarize_with_llm(self, *, context_title: str, transcript: str) -> SummaryResult:
        prompt = (
            "Summarize the Slack conversation below.\n"
            "Return valid JSON with exactly these keys:\n"
            "tldr (string), key_decisions (array of strings), open_questions (array of strings), "
            "action_items (array of strings), risks (array of strings).\n"
            "Keep the output concise and practical.\n\n"
            f"Conversation title: {context_title}\n\n"
            f"Transcript:\n{transcript}"
        )

        response = await self.client.chat.completions.create(
            model=self.model,
            temperature=0.2,
            messages=[
                {"role": "system", "content": "You are a precise Slack summarizer."},
                {"role": "user", "content": prompt},
            ],
        )

        content = (response.choices[0].message.content or "").strip()
        parsed = self._parse_summary_json(content)
        if parsed is not None:
            return parsed
        return SummaryResult(
            tldr=content or "The model returned an empty summary.",
            key_decisions=[],
            open_questions=[],
            action_items=[],
            risks=[],
        )

    def _parse_summary_json(self, content: str) -> SummaryResult | None:
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        return SummaryResult(
            tldr=str(data.get("tldr") or "").strip(),
            key_decisions=self._coerce_list(data.get("key_decisions")),
            open_questions=self._coerce_list(data.get("open_questions")),
            action_items=self._coerce_list(data.get("action_items")),
            risks=self._coerce_list(data.get("risks")),
        )

    @staticmethod
    def _coerce_list(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        return []

    def _fallback_summary(self, transcript: str) -> SummaryResult:
        lines = [line.strip() for line in transcript.splitlines() if line.strip()]
        notable = lines[:5]
        if not notable:
            return SummaryResult(
                tldr="No readable messages were found in the selected Slack context.",
                key_decisions=[],
                open_questions=[],
                action_items=[],
                risks=[],
            )
        return SummaryResult(
            tldr=f"Summarized {len(lines)} message lines without an LLM fallback.",
            key_decisions=notable[:2],
            open_questions=[],
            action_items=notable[2:4],
            risks=[],
        )


summarizer = Summarizer(api_key=settings.openai_api_key, model=settings.openai_model)

