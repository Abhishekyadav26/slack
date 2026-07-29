from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import asyncpg


@dataclass(frozen=True)
class SummaryLogEntry:
    source_kind: str
    channel_id: str
    channel_name: str
    source_ts: str | None
    thread_ts: str | None
    limit: int
    message_count: int
    summary_title: str
    summary_text: str
    summary_json: dict[str, Any]
    source_excerpt: str
    requested_by: str | None = None


class SummaryStore:
    def __init__(self, database_url: str, table_name: str) -> None:
        self.database_url = database_url.strip()
        self.table_name = table_name.strip() or "summary_logs"
        self._pool: asyncpg.Pool | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.database_url)

    async def start(self) -> None:
        if not self.enabled:
            return
        self._pool = await asyncpg.create_pool(self.database_url, min_size=1, max_size=5)
        await self._ensure_schema()

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def _ensure_schema(self) -> None:
        if self._pool is None:
            return

        await self._pool.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self.table_name} (
                id BIGSERIAL PRIMARY KEY,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                source_kind TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                channel_name TEXT NOT NULL,
                source_ts TEXT,
                thread_ts TEXT,
                message_limit INTEGER NOT NULL,
                message_count INTEGER NOT NULL,
                summary_title TEXT NOT NULL,
                summary_text TEXT NOT NULL,
                summary_json JSONB NOT NULL,
                source_excerpt TEXT NOT NULL,
                requested_by TEXT
            )
            """
        )
        await self._pool.execute(
            f"CREATE INDEX IF NOT EXISTS {self.table_name}_created_at_idx ON {self.table_name} (created_at DESC)"
        )

    async def log_summary(self, entry: SummaryLogEntry) -> None:
        if self._pool is None:
            return

        await self._pool.execute(
            f"""
            INSERT INTO {self.table_name} (
                source_kind,
                channel_id,
                channel_name,
                source_ts,
                thread_ts,
                message_limit,
                message_count,
                summary_title,
                summary_text,
                summary_json,
                source_excerpt,
                requested_by
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, $11, $12)
            """,
            entry.source_kind,
            entry.channel_id,
            entry.channel_name,
            entry.source_ts,
            entry.thread_ts,
            entry.limit,
            entry.message_count,
            entry.summary_title,
            entry.summary_text,
            json.dumps(entry.summary_json),
            entry.source_excerpt,
            entry.requested_by,
        )

    async def list_recent(self, limit: int = 10) -> list[dict[str, Any]]:
        if self._pool is None:
            return []

        rows = await self._pool.fetch(
            f"""
            SELECT
                id,
                created_at,
                source_kind,
                channel_id,
                channel_name,
                source_ts,
                thread_ts,
                message_limit,
                message_count,
                summary_title,
                summary_text,
                summary_json,
                source_excerpt,
                requested_by
            FROM {self.table_name}
            ORDER BY created_at DESC
            LIMIT $1
            """,
            limit,
        )
        return [dict(row) for row in rows]
