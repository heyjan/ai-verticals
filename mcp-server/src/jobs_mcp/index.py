"""In-memory technology index over every job row.

Regex-scanning descriptions in Postgres costs ~3.5 s per technology across the whole table, so
the server scans each description once, keeps only the detected technology ids (not the text),
and re-scans only rows whose ``updated_at`` changed since the last refresh.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime

from .db import Database
from .matcher import TechMatcher

log = logging.getLogger(__name__)

_FETCH_BATCH = 1000


@dataclass(slots=True)
class JobRec:
    id: int
    source: str
    company: str
    title: str
    city: str
    category: str
    active: bool
    first_seen: datetime
    posted_date: date | None
    updated_at: datetime
    techs: frozenset[int]


def _norm(value: str) -> str:
    return " ".join(value.casefold().split())


class TechIndex:
    def __init__(self, db: Database, matcher: TechMatcher, refresh_seconds: int = 600) -> None:
        self._db = db
        self._matcher = matcher
        self._refresh_seconds = refresh_seconds
        self.jobs: dict[int, JobRec] = {}
        self.aliases: dict[str, str] = {}
        self.kinds: dict[str, str] = {}
        self.ready = asyncio.Event()
        self.last_refresh: float | None = None
        self.last_error: str | None = None
        self._lock = asyncio.Lock()

    # --- refresh -------------------------------------------------------------------------------
    async def run_forever(self) -> None:
        while True:
            try:
                await self.refresh()
                self.last_error = None
            except asyncio.CancelledError:
                raise
            except Exception as error:  # keep serving the last good index
                self.last_error = repr(error)
                log.exception("index refresh failed")
            await asyncio.sleep(self._refresh_seconds)

    async def refresh(self) -> None:
        async with self._lock:
            started = time.monotonic()
            rows = await self._db.fetch("SELECT id, updated_at FROM jobs", timeout_ms=60_000)
            current = {r["id"]: r["updated_at"] for r in rows}
            for job_id in [j for j in self.jobs if j not in current]:
                del self.jobs[job_id]
            stale = [i for i, ts in current.items() if i not in self.jobs or self.jobs[i].updated_at != ts]
            for start in range(0, len(stale), _FETCH_BATCH):
                batch = await self._db.fetch(
                    """SELECT id, source, company, title, city, category, active, first_seen_at,
                              posted_date, updated_at, title || E'\n' || description AS text
                       FROM jobs WHERE id = ANY($1::int[])""",
                    stale[start : start + _FETCH_BATCH],
                    timeout_ms=60_000,
                )
                recs = await asyncio.to_thread(self._detect_batch, batch)
                for rec in recs:
                    self.jobs[rec.id] = rec
            alias_rows = await self._db.fetch("SELECT variant, canonical FROM company_aliases")
            kind_rows = await self._db.fetch("SELECT company, kind FROM company_kinds")
            self.aliases = {r["variant"]: r["canonical"] for r in alias_rows}
            self.kinds = {r["company"]: r["kind"] for r in kind_rows}
            self.last_refresh = time.time()
            self.ready.set()
            log.info("index refresh: %d jobs, %d rescanned in %.1fs", len(self.jobs), len(stale),
                     time.monotonic() - started)

    def _detect_batch(self, rows: list) -> list[JobRec]:
        return [
            JobRec(
                id=r["id"],
                source=r["source"],
                company=r["company"],
                title=r["title"],
                city=r["city"],
                category=r["category"],
                active=r["active"],
                first_seen=r["first_seen_at"],
                posted_date=r["posted_date"],
                updated_at=r["updated_at"],
                techs=self._matcher.detect(r["text"]),
            )
            for r in rows
        ]

    async def wait_ready(self, timeout: float = 120) -> None:
        await asyncio.wait_for(self.ready.wait(), timeout)

    # --- companies -----------------------------------------------------------------------------
    def canonical(self, company: str) -> str:
        return self.aliases.get(company, company)

    def kind(self, canonical: str) -> str:
        return self.kinds.get(canonical, "employer")

    def company_counts(self, active_only: bool) -> Counter[str]:
        return Counter(self.canonical(j.company) for j in self.jobs.values() if j.active or not active_only)

    def resolve_company(self, query: str) -> tuple[str | None, list[tuple[str, int]]]:
        """(canonical, others): canonical is None when ambiguous, others are candidates by job count."""
        wanted = _norm(query)
        counts = self.company_counts(active_only=False)
        for variant, canonical in self.aliases.items():
            if _norm(variant) == wanted:
                return canonical, []
        exact = [c for c in counts if _norm(c) == wanted]
        if exact:
            return max(exact, key=lambda c: counts[c]), []
        partial = sorted(((c, n) for c, n in counts.items() if wanted in _norm(c)), key=lambda x: -x[1])
        if len(partial) == 1:
            return partial[0][0], []
        # "BMW" -> "BMW AG" (261 jobs) over "BMW Finanzdienstleistungen (Schweiz) AG" (1 job): a name that
        # starts with the query as a whole word and clearly dominates wins; the rest are reported back.
        if len(partial) > 1:
            (top, top_n), (_, next_n) = partial[0], partial[1]
            name = _norm(top)
            if name.startswith(wanted) and (len(name) == len(wanted) or not name[len(wanted)].isalnum()) \
                    and top_n >= 3 * next_n:
                return top, partial[1:11]
        return None, partial[:25]

    def jobs_of(self, canonical: str, active_only: bool) -> list[JobRec]:
        return [
            j for j in self.jobs.values()
            if self.canonical(j.company) == canonical and (j.active or not active_only)
        ]
