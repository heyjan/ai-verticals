"""Read-only Postgres access. The role (mcp_ro) is read-only at the role level as well; this adds
a read-only transaction and a statement timeout to every query."""

from __future__ import annotations

from typing import Any

import asyncpg


class Database:
    def __init__(self, dsn: str, statement_timeout_ms: int = 20_000) -> None:
        self._dsn = dsn
        self._timeout_ms = statement_timeout_ms
        self._pool: asyncpg.Pool | None = None

    async def start(self) -> None:
        self._pool = await asyncpg.create_pool(
            self._dsn,
            min_size=1,
            max_size=4,
            command_timeout=self._timeout_ms / 1000 + 10,
            server_settings={"application_name": "jobs-mcp"},
        )

    async def stop(self) -> None:
        if self._pool is not None:
            await self._pool.close()

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("database not started")
        return self._pool

    async def fetch(self, sql: str, *args: Any, timeout_ms: int | None = None) -> list[asyncpg.Record]:
        async with self.pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                await conn.execute(f"SET LOCAL statement_timeout = {int(timeout_ms or self._timeout_ms)}")
                return await conn.fetch(sql, *args)

    async def fetch_limited(self, sql: str, max_rows: int) -> tuple[list[asyncpg.Record], bool]:
        """Run untrusted SQL: one statement, read-only, at most ``max_rows`` rows pulled from a cursor."""
        async with self.pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                await conn.execute(f"SET LOCAL statement_timeout = {int(self._timeout_ms)}")
                cursor = await conn.cursor(sql)
                rows = await cursor.fetch(max_rows + 1)
        return rows[:max_rows], len(rows) > max_rows
