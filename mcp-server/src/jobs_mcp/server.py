"""MCP server over the ai-verticals job database: jobs, companies, and their AI / tech stacks."""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
import asyncpg
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .db import Database
from .index import JobRec, TechIndex
from .matcher import TechMatcher
from .oauth import (
    DEFAULT_REDIRECT_ALLOWLIST,
    SCOPE,
    JobsOAuthProvider,
    LoginLimiter,
    OwnerTokens,
    Store,
)
from .techdict import CATEGORIES, TECHS, resolve

log = logging.getLogger("jobs_mcp")

AI_CATEGORIES = (
    "ai_technique", "llm_provider", "ai_platform", "llm_framework", "llmops", "vector_search",
    "model_serving", "ml_framework", "mlops", "ai_assistant",
)
JOB_CATEGORIES = (
    "Engineering/Development", "Data Science/ML", "Consulting", "Research", "Robotics/Hardware",
    "Training/Annotation", "Data Engineering", "Product/Design", "Sales/Marketing", "HR/People",
    "Finance/Legal", "Operations/Logistics", "Management", "Other",
)
INTERMEDIARY_KINDS = {"staffing", "jobboard", "platform"}
REMOTE_SQL = """(j.location ILIKE '%remote%' OR j.location ILIKE '%homeoffice%' OR j.location ILIKE '%home office%'
    OR j.title ILIKE '%remote%' OR j.city ILIKE 'remote')"""
BM25_EXPR = "(j.title || ' ' || j.company || ' ' || j.description)"
MAX_SQL_ROWS = 500
MAX_CELL_CHARS = 4000

INSTRUCTIONS = """\
AI/ML job listings scraped daily from LinkedIn, Xing and Glassdoor across Germany (~39k rows, of
which ~8k are live; the rest are taken-down listings kept with active=false — still useful as
evidence of what a company has used).

Main purpose: find the AI and tech stacks of companies. Technologies are detected by scanning each
job's title+description against a curated dictionary of ~220 technologies in 21 categories (LLM
providers, agent frameworks, vector DBs, clouds, data platforms, languages, ...). A mention in a job
ad means the company hires for / works with it — not proof of production use.

Typical flow: search_companies or company_tech_stack("<name>") for one company;
find_companies_by_tech(["LangGraph", "Azure OpenAI"]) to go the other way; tech_landscape for
market-wide adoption; search_jobs/get_job to read the underlying ads (get_job shows evidence
snippets). Company names are grouped to their brand (company_aliases). Use run_sql only for
questions the other tools cannot answer.
"""

TOOL = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


class State:
    db: Database
    index: TechIndex
    matcher: TechMatcher


STATE = State()


# --- helpers -------------------------------------------------------------------------------------
def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, str) and len(value) > MAX_CELL_CHARS:
        return value[:MAX_CELL_CHARS] + f"… [{len(value) - MAX_CELL_CHARS} more chars]"
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _tech_names(idxs: frozenset[int] | set[int], limit: int | None = None) -> list[str]:
    names = sorted(TECHS[i].name for i in idxs)
    return names[:limit] if limit else names


def _group_techs(idxs: frozenset[int] | set[int]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = defaultdict(list)
    for i in sorted(idxs, key=lambda i: TECHS[i].name):
        grouped[TECHS[i].category].append(TECHS[i].name)
    return {cat: grouped[cat] for cat in CATEGORIES if cat in grouped}


def _literal_pattern(term: str) -> str:
    """Boundary-anchored literal regex valid in both Python and Postgres ARE (no \\b: it is backspace in ARE)."""
    return r"(?<![A-Za-z0-9])" + re.escape(term.strip()) + r"(?![A-Za-z0-9])"


async def _resolve_techs(names: list[str], active_only: bool) -> tuple[list[tuple[str, Any]], list[str]]:
    """Each requested name -> ('dict', tech index) or ('literal', set of job ids from a Postgres scan)."""
    resolved: list[tuple[str, Any]] = []
    labels: list[str] = []
    for name in names:
        idx = resolve(name)
        if idx is not None:
            resolved.append(("dict", idx))
            labels.append(TECHS[idx].name)
            continue
        if len(name.strip()) < 2:
            raise ToolError(f"technology name too short: {name!r}")
        rows = await STATE.db.fetch(
            f"SELECT id FROM jobs j WHERE {'j.active AND ' if active_only else ''}"
            "(j.title || ' ' || j.description) ~* $1",
            _literal_pattern(name),
            timeout_ms=30_000,
        )
        resolved.append(("literal", {r["id"] for r in rows}))
        labels.append(f"{name.strip()} (literal text search, not in dictionary)")
    return resolved, labels


def _has(job: JobRec, spec: tuple[str, Any]) -> bool:
    kind, value = spec
    return value in job.techs if kind == "dict" else job.id in value


async def _ready() -> TechIndex:
    await STATE.index.wait_ready()
    return STATE.index


def _scope(index: TechIndex, include_inactive: bool, city: str | None = None, job_category: str | None = None,
           employers_only: bool = False) -> list[JobRec]:
    city_n = city.casefold().strip() if city else None
    out = []
    for job in index.jobs.values():
        if not include_inactive and not job.active:
            continue
        if city_n and job.city.casefold() != city_n:
            continue
        if job_category and job.category != job_category:
            continue
        if employers_only and index.kind(index.canonical(job.company)) in INTERMEDIARY_KINDS:
            continue
        out.append(job)
    return out


def _job_brief(job: JobRec) -> dict[str, Any]:
    return {"id": job.id, "title": html.unescape(job.title), "active": job.active,
            "first_seen": job.first_seen.date().isoformat()}


# --- tools ---------------------------------------------------------------------------------------
mcp: MCPServer  # assigned in build_app()


def register_tools(server: MCPServer) -> None:
    @server.tool(annotations=TOOL, structured_output=False)
    async def dataset_overview() -> dict[str, Any]:
        """Size, freshness and coverage of the dataset; job categories, top cities and the technology
        categories the stack detection knows. Call this first to orient yourself."""
        db = STATE.db
        totals = (await db.fetch(
            """SELECT count(*) FILTER (WHERE active) AS active, count(*) AS total,
                      max(first_seen_at) AS newest_import, max(last_seen_at) AS last_seen,
                      count(*) FILTER (WHERE first_seen_at > now() - interval '7 days') AS new_7d
               FROM jobs"""))[0]
        sources = await db.fetch(
            """SELECT s AS source, count(*) AS active_jobs FROM jobs, unnest(string_to_array(source, '+')) s
               WHERE active GROUP BY 1 ORDER BY 2 DESC""")
        categories = await db.fetch(
            "SELECT category, count(*) AS active_jobs FROM jobs WHERE active GROUP BY 1 ORDER BY 2 DESC")
        cities = await db.fetch(
            "SELECT city, count(*) AS active_jobs FROM jobs WHERE active GROUP BY 1 ORDER BY 2 DESC LIMIT 20")
        index = STATE.index
        active = [j for j in index.jobs.values() if j.active]
        with_tech = sum(1 for j in active if j.techs)
        return _jsonable({
            "jobs": dict(totals),
            "active_jobs_by_source": [dict(r) for r in sources],
            "active_jobs_by_category": [dict(r) for r in categories],
            "top_cities_active": [dict(r) for r in cities],
            "companies": {"active": len({index.canonical(j.company) for j in active}),
                          "all_time": len(index.company_counts(active_only=False))},
            "tech_detection": {
                "index_ready": index.ready.is_set(),
                "indexed_jobs": len(index.jobs),
                "active_jobs_with_any_tech": with_tech,
                "active_coverage_pct": round(100 * with_tech / len(active), 1) if active else None,
                "last_refresh": datetime.fromtimestamp(index.last_refresh, timezone.utc) if index.last_refresh else None,
                "categories": CATEGORIES,
                "dictionary_size": len(TECHS),
            },
            "notes": [
                "city 'Deutschland' = nationwide on-site posts, not remote; remote is detected from location/title.",
                "Same posting can appear once per source; counts are listings, not unique positions.",
                "Inactive listings were taken down at the source but keep their description.",
            ],
        })

    @server.tool(annotations=TOOL, structured_output=False)
    async def list_technologies(
        category: Annotated[str | None, Field(description="Technology category key (see dataset_overview); "
                                                         "omit for all names grouped by category")] = None,
    ) -> dict[str, Any]:
        """The technology dictionary used for stack detection. With a category, also lists the search
        terms behind each technology so you can judge precision."""
        if category:
            if category not in CATEGORIES:
                raise ToolError(f"unknown category {category!r}; valid: {', '.join(CATEGORIES)}")
            return {"category": category, "label": CATEGORIES[category], "technologies": [
                {"name": t.name, "terms": list(t.terms), "case_sensitive_terms": list(t.cs)}
                for t in TECHS if t.category == category]}
        grouped: dict[str, list[str]] = defaultdict(list)
        for t in TECHS:
            grouped[t.category].append(t.name)
        return {"categories": {k: {"label": v, "technologies": grouped[k]} for k, v in CATEGORIES.items()},
                "note": "Names not in the dictionary still work in search tools as a literal text search."}

    @server.tool(annotations=TOOL, structured_output=False)
    async def search_jobs(
        query: Annotated[str | None, Field(description="Ranked full-text search (BM25, English stemming) "
                                                      "over title+company+description")] = None,
        company: Annotated[str | None, Field(description="Company or brand name (aliases resolved)")] = None,
        technologies: Annotated[list[str] | None, Field(description="Jobs must mention ALL of these "
                                                                   "technologies, e.g. ['LangGraph', 'AWS']")] = None,
        city: Annotated[str | None, Field(description="Normalized city, e.g. 'München', 'Berlin', 'Ulm'")] = None,
        category: Annotated[Literal[JOB_CATEGORIES] | None, Field(description="Job category")] = None,  # type: ignore[valid-type]
        remote_only: bool = False,
        posted_within_days: Annotated[int | None, Field(ge=1, le=3650, description="First seen within N days")] = None,
        include_inactive: Annotated[bool, Field(description="Include taken-down listings")] = False,
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
        offset: Annotated[int, Field(ge=0, le=10_000)] = 0,
    ) -> dict[str, Any]:
        """Find job listings. Returns id, title, company, city, dates, URL and detected technologies.
        Ordered by relevance when `query` is given, else newest first. Use get_job for the full ad."""
        index = await _ready()
        where, args = [], []

        def arg(value: Any) -> str:
            args.append(value)
            return f"${len(args)}"

        if not include_inactive:
            where.append("j.active")
        if company:
            canonical, candidates = index.resolve_company(company)
            if canonical is None and not candidates:
                return {"jobs": [], "note": f"no company matches {company!r}"}
            names = [canonical] if canonical else [c for c, _ in candidates]
            variants = {v for v, c in index.aliases.items() if c in names} | set(names)
            where.append(f"j.company = ANY({arg(sorted(variants))}::text[])")
        if technologies:
            specs, _ = await _resolve_techs(technologies, active_only=not include_inactive)
            ids = [j.id for j in index.jobs.values() if all(_has(j, s) for s in specs)]
            where.append(f"j.id = ANY({arg(ids)}::int[])")
        if city:
            where.append(f"lower(j.city) = lower({arg(city)})")
        if category:
            where.append(f"j.category = {arg(category)}")
        if remote_only:
            where.append(REMOTE_SQL)
        if posted_within_days:
            where.append(f"j.first_seen_at > now() - {arg(timedelta(days=posted_within_days))}::interval")
        if query:
            score = f"{BM25_EXPR} <@> to_bm25query({arg(query)}, 'jobs_search_bm25_idx')"
            where.append(f"{score} < 0")
            order = score
        else:
            order = "j.first_seen_at DESC, j.id DESC"
        sql = f"""SELECT j.id, j.title, j.company, j.city, j.location, j.category, j.source, j.posted_date,
                         j.first_seen_at, j.active, j.url
                  FROM jobs j {'WHERE ' + ' AND '.join(where) if where else ''}
                  ORDER BY {order} LIMIT {limit + 1} OFFSET {offset}"""
        rows = await STATE.db.fetch(sql, *args)
        jobs = []
        for r in rows[:limit]:
            rec = index.jobs.get(r["id"])
            canonical = index.canonical(r["company"])
            jobs.append({
                "id": r["id"], "title": html.unescape(r["title"]),
                "company": canonical, **({"company_as_posted": r["company"]} if canonical != r["company"] else {}),
                "city": r["city"], "location": r["location"], "category": r["category"], "source": r["source"],
                "posted_date": r["posted_date"], "first_seen": r["first_seen_at"].date(), "active": r["active"],
                "url": r["url"], "technologies": _tech_names(rec.techs, 25) if rec else [],
            })
        return _jsonable({"jobs": jobs, "returned": len(jobs), "has_more": len(rows) > limit, "offset": offset})

    @server.tool(annotations=TOOL, structured_output=False)
    async def get_job(
        job_id: int,
        max_description_chars: Annotated[int, Field(ge=200, le=50_000)] = 8000,
        evidence_for: Annotated[list[str] | None, Field(description="Technologies to show text snippets for "
                                                                   "(default: all detected AI-related ones)")] = None,
    ) -> dict[str, Any]:
        """Full job listing: description, detected technologies grouped by category with evidence
        snippets, classifier labels, salary (employer-stated only) and company context."""
        index = await _ready()
        rows = await STATE.db.fetch("SELECT * FROM jobs WHERE id = $1", job_id)
        if not rows:
            raise ToolError(f"job {job_id} not found")
        job = dict(rows[0])
        text = f"{job['title']}\n{job['description']}"
        techs = STATE.matcher.detect(text)
        tools = await STATE.db.fetch(
            "SELECT t.name FROM job_tools jt JOIN tools t ON t.id = jt.tool_id WHERE jt.job_id = $1 ORDER BY 1", job_id)
        subs = await STATE.db.fetch(
            """SELECT s.category, s.name FROM job_subcategories js JOIN subcategories s ON s.id = js.subcategory_id
               WHERE js.job_id = $1 ORDER BY 1, 2""", job_id)
        salary = await STATE.db.fetch(
            """SELECT min_amount, max_amount, median_amount, currency, period, origin FROM job_salaries
               WHERE job_id = $1 AND kind IN ('employer', 'legacy')""", job_id)
        canonical = index.canonical(job["company"])
        desc_rows = await STATE.db.fetch(
            "SELECT description FROM company_descriptions WHERE company = $1 OR company = $2 LIMIT 1",
            job["company"], canonical)
        if evidence_for:
            evidence_idx = [i for i in (resolve(n) for n in evidence_for) if i is not None and i in techs]
        else:
            evidence_idx = [i for i in techs if TECHS[i].category in AI_CATEGORIES]
        description = job.pop("description") or ""
        for key in ("created_at", "updated_at", "source_id"):
            job.pop(key, None)
        return _jsonable({
            **job,
            "title": html.unescape(job["title"]),
            "company": canonical,
            "company_as_posted": job["company"],
            "company_kind": index.kind(canonical),
            "company_description": desc_rows[0]["description"] if desc_rows else None,
            "description": description[:max_description_chars]
            + (f"… [{len(description) - max_description_chars} more chars]" if len(description) > max_description_chars else ""),
            "technologies": _group_techs(techs),
            "evidence": {TECHS[i].name: STATE.matcher.evidence(text, i, limit=2) for i in sorted(evidence_idx)[:20]},
            "classifier_tools": [r["name"] for r in tools],
            "classifier_subcategories": [f"{r['category']} / {r['name']}" for r in subs],
            "salary": dict(salary[0]) if salary else None,
        })

    @server.tool(annotations=TOOL, structured_output=False)
    async def search_companies(
        name: Annotated[str | None, Field(description="Substring of the company/brand name")] = None,
        technologies: Annotated[list[str] | None, Field(description="Only companies with at least one job "
                                                                   "mentioning each of these")] = None,
        city: str | None = None,
        min_jobs: Annotated[int, Field(ge=1)] = 1,
        kind: Annotated[Literal["employer", "staffing", "jobboard", "platform"] | None,
                        Field(description="Party type; default: any")] = None,
        include_inactive: Annotated[bool, Field(description="Count taken-down listings too")] = False,
        limit: Annotated[int, Field(ge=1, le=200)] = 30,
    ) -> dict[str, Any]:
        """List companies (grouped by brand) with job counts, top job categories, cities and the
        number of distinct technologies their ads mention. Sorted by job count."""
        index = await _ready()
        specs = (await _resolve_techs(technologies, not include_inactive))[0] if technologies else []
        name_n = name.casefold() if name else None
        by_company: dict[str, list[JobRec]] = defaultdict(list)
        for job in _scope(index, include_inactive, city):
            by_company[index.canonical(job.company)].append(job)
        out = []
        for company, jobs in by_company.items():
            if name_n and name_n not in company.casefold() and not any(name_n in j.company.casefold() for j in jobs):
                continue
            if kind and index.kind(company) != kind:
                continue
            if len(jobs) < min_jobs:
                continue
            if specs and not all(any(_has(j, s) for j in jobs) for s in specs):
                continue
            techs = Counter(t for j in jobs for t in j.techs)
            out.append({
                "company": company, "kind": index.kind(company), "jobs": len(jobs),
                "active_jobs": sum(j.active for j in jobs),
                "top_categories": [c for c, _ in Counter(j.category for j in jobs).most_common(3)],
                "top_cities": [c for c, _ in Counter(j.city for j in jobs).most_common(3)],
                "distinct_technologies": len(techs),
                "top_ai_tech": [TECHS[t].name for t, _ in techs.most_common()
                                if TECHS[t].category in AI_CATEGORIES][:6],
                "latest_job": max(j.first_seen for j in jobs).date(),
            })
        out.sort(key=lambda c: (-c["jobs"], c["company"]))
        return _jsonable({"companies": out[:limit], "matched": len(out)})

    @server.tool(annotations=TOOL, structured_output=False)
    async def company_tech_stack(
        company: Annotated[str, Field(description="Company or brand name, e.g. 'BMW', 'SAP', 'Siemens'")],
        include_inactive: Annotated[bool, Field(description="Use taken-down listings as evidence too "
                                                           "(recommended: more history)")] = True,
        min_jobs: Annotated[int, Field(ge=1, description="Hide technologies mentioned in fewer jobs")] = 1,
        examples_per_tech: Annotated[int, Field(ge=0, le=10)] = 3,
    ) -> dict[str, Any]:
        """The AI and tech stack of one company, inferred from all its job ads: every detected
        technology with the number and share of jobs mentioning it and example job ids, split into
        `ai_stack` and `tech_stack` and grouped by category. Plus classifier labels, job categories,
        cities, company aliases and recent titles. Ambiguous names return candidates instead."""
        index = await _ready()
        canonical, candidates = index.resolve_company(company)
        if canonical is None:
            return {"error": f"no unique company for {company!r}; call again with one of the candidates",
                    "candidates": [{"company": c, "jobs_all_time": n} for c, n in candidates]}
        jobs = index.jobs_of(canonical, active_only=not include_inactive)
        if not jobs:
            return {"company": canonical, "jobs": 0, "note": "no listings in scope; try include_inactive=true"}
        jobs.sort(key=lambda j: j.first_seen, reverse=True)
        per_tech: dict[int, list[JobRec]] = defaultdict(list)
        for job in jobs:
            for t in job.techs:
                per_tech[t].append(job)

        def section(categories: tuple[str, ...] | None) -> dict[str, list[dict[str, Any]]]:
            grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for t, tj in sorted(per_tech.items(), key=lambda kv: (-len(kv[1]), TECHS[kv[0]].name)):
                cat = TECHS[t].category
                if (categories is None and cat in AI_CATEGORIES) or (categories and cat not in categories):
                    continue
                if len(tj) < min_jobs:
                    continue
                grouped[cat].append({
                    "tech": TECHS[t].name, "jobs": len(tj), "share_pct": round(100 * len(tj) / len(jobs), 1),
                    "active_jobs": sum(j.active for j in tj),
                    **({"examples": [_job_brief(j) for j in tj[:examples_per_tech]]} if examples_per_tech else {}),
                })
            return {cat: grouped[cat] for cat in CATEGORIES if cat in grouped}

        ids = [j.id for j in jobs]
        labels = await STATE.db.fetch(
            """SELECT t.name, count(*) AS jobs FROM job_tools jt JOIN tools t ON t.id = jt.tool_id
               WHERE jt.job_id = ANY($1::int[]) GROUP BY 1 ORDER BY 2 DESC, 1""", ids)
        labelled = (await STATE.db.fetch(
            "SELECT count(DISTINCT job_id) AS n FROM job_tools WHERE job_id = ANY($1::int[])", ids))[0]["n"]
        desc = await STATE.db.fetch(
            "SELECT description FROM company_descriptions WHERE company = $1 LIMIT 1", canonical)
        variants = sorted({j.company for j in jobs} | {v for v, c in index.aliases.items() if c == canonical})
        return _jsonable({
            "company": canonical,
            **({"other_name_matches": [{"company": c, "jobs_all_time": n} for c, n in candidates]}
               if candidates else {}),
            "kind": index.kind(canonical),
            "description": desc[0]["description"] if desc else None,
            "names_as_posted": variants[:30],
            "jobs_in_scope": len(jobs),
            "active_jobs": sum(j.active for j in jobs),
            "jobs_with_detected_tech": sum(1 for j in jobs if j.techs),
            "first_seen": jobs[-1].first_seen.date(),
            "latest_seen": jobs[0].first_seen.date(),
            "job_categories": dict(Counter(j.category for j in jobs).most_common()),
            "top_cities": dict(Counter(j.city for j in jobs).most_common(8)),
            "ai_stack": section(AI_CATEGORIES),
            "tech_stack": section(None),
            "classifier_tools": {"labelled_jobs": labelled, "labels": {r["name"]: r["jobs"] for r in labels}},
            "recent_titles": [_job_brief(j) for j in jobs[:15]],
            "method": "Dictionary match over title+description of each job ad; share_pct = jobs mentioning / "
                      "jobs_in_scope. classifier_tools are older LLM labels from a 1000-char window, "
                      "partial coverage.",
        })

    @server.tool(annotations=TOOL, structured_output=False)
    async def find_companies_by_tech(
        technologies: Annotated[list[str], Field(min_length=1, max_length=10,
                                                 description="e.g. ['LangChain', 'pgvector'] — dictionary names "
                                                             "or aliases; other strings are searched literally")],
        match: Annotated[Literal["all", "any"], Field(description="'all': company mentions every technology "
                                                                 "(across its jobs); 'any': at least one")] = "all",
        same_job: Annotated[bool, Field(description="With match='all', require all technologies in one job")] = False,
        include_inactive: bool = False,
        city: str | None = None,
        job_category: Annotated[Literal[JOB_CATEGORIES] | None, Field()] = None,  # type: ignore[valid-type]
        employers_only: Annotated[bool, Field(description="Exclude staffing agencies, job boards, gig "
                                                         "platforms")] = True,
        min_matching_jobs: Annotated[int, Field(ge=1)] = 1,
        limit: Annotated[int, Field(ge=1, le=200)] = 30,
    ) -> dict[str, Any]:
        """Companies whose job ads mention the given technologies, ranked by number of matching
        jobs, with per-technology counts and example jobs."""
        index = await _ready()
        specs, labels = await _resolve_techs(technologies, not include_inactive)
        by_company: dict[str, list[JobRec]] = defaultdict(list)
        for job in _scope(index, include_inactive, city, job_category, employers_only):
            by_company[index.canonical(job.company)].append(job)
        out = []
        for company, jobs in by_company.items():
            hits = {label: [j for j in jobs if _has(j, s)] for label, s in zip(labels, specs)}
            if match == "all":
                if same_job:
                    matching = [j for j in jobs if all(_has(j, s) for s in specs)]
                    if not matching:
                        continue
                elif not all(hits.values()):
                    continue
                else:
                    matching = [j for j in jobs if any(_has(j, s) for s in specs)]
            else:
                matching = [j for j in jobs if any(_has(j, s) for s in specs)]
                if not matching:
                    continue
            if len(matching) < min_matching_jobs:
                continue
            matching.sort(key=lambda j: (not j.active, -j.first_seen.timestamp()))
            out.append({
                "company": company, "kind": index.kind(company),
                "matching_jobs": len(matching), "jobs_in_scope": len(jobs),
                "per_technology": {label: len(h) for label, h in hits.items()},
                "examples": [_job_brief(j) for j in matching[:3]],
            })
        out.sort(key=lambda c: (-c["matching_jobs"], c["company"]))
        return _jsonable({"technologies": labels, "match": match, "companies_matched": len(out),
                          "companies": out[:limit]})

    @server.tool(annotations=TOOL, structured_output=False)
    async def tech_landscape(
        tech_category: Annotated[str | None, Field(description="Technology category key, e.g. 'llm_provider', "
                                                              "'llm_framework', 'vector_search', 'cloud'")] = None,
        technologies: Annotated[list[str] | None, Field(description="Compare specific technologies instead")] = None,
        job_category: Annotated[Literal[JOB_CATEGORIES] | None, Field()] = None,  # type: ignore[valid-type]
        city: str | None = None,
        include_inactive: bool = False,
        employers_only: bool = True,
        limit: Annotated[int, Field(ge=1, le=250)] = 40,
    ) -> dict[str, Any]:
        """Market-wide adoption: for each technology, how many jobs and distinct companies mention it,
        with the top companies. Answers 'which LLM provider is most common', 'which vector DB do
        Munich employers ask for', etc."""
        index = await _ready()
        if tech_category and tech_category not in CATEGORIES:
            raise ToolError(f"unknown tech_category {tech_category!r}; valid: {', '.join(CATEGORIES)}")
        jobs = _scope(index, include_inactive, city, job_category, employers_only)
        if technologies:
            specs, labels = await _resolve_techs(technologies, not include_inactive)
        else:
            idxs = [i for i, t in enumerate(TECHS) if not tech_category or t.category == tech_category]
            specs, labels = [("dict", i) for i in idxs], [TECHS[i].name for i in idxs]
        rows = []
        for label, spec in zip(labels, specs):
            matched = [j for j in jobs if _has(j, spec)]
            if not matched:
                continue
            companies = Counter(index.canonical(j.company) for j in matched)
            rows.append({
                "tech": label,
                "category": TECHS[spec[1]].category if spec[0] == "dict" else None,
                "jobs": len(matched), "companies": len(companies),
                "share_of_jobs_pct": round(100 * len(matched) / len(jobs), 2) if jobs else 0,
                "top_companies": [f"{c} ({n})" for c, n in companies.most_common(5)],
            })
        rows.sort(key=lambda r: (-r["jobs"], r["tech"]))
        return _jsonable({"jobs_in_scope": len(jobs), "technologies": rows[:limit]})

    @server.tool(annotations=TOOL, structured_output=False)
    async def run_sql(
        query: Annotated[str, Field(description="One read-only SELECT statement (Postgres 17)")],
        max_rows: Annotated[int, Field(ge=1, le=MAX_SQL_ROWS)] = 200,
    ) -> dict[str, Any]:
        """Escape hatch: one read-only SQL statement, 20 s timeout, rows capped, long text cells truncated.

        Tables (Postgres):
        - jobs(id, source ['linkedin'|'xing'|'glassdoor' or '+'-joined], source_id, title, company, location,
          city, description, salary, job_level, posted_ago, posted_date date NULL, contract_type, sector, url,
          category, active bool, first_seen_at, last_seen_at, created_at, updated_at). Filter `active` for live
          listings. Empty strings, not NULL, for missing text.
        - company_aliases(variant -> canonical brand), company_kinds(company=canonical, kind in
          employer|staffing|jobboard|platform; absent = employer), company_descriptions(company, description).
        - tools(id, name, keywords) + job_tools(job_id, tool_id): older LLM tool labels, partial coverage.
        - subcategories(id, category, name) + job_subcategories(job_id, subcategory_id).
        - job_salaries(job_id, kind employer|estimate|unknown|legacy, origin, min_amount, max_amount,
          median_amount, currency, period). Only kinds employer/legacy are trustworthy.
        - job_search_hits(job_id, source, keyword, city, times_seen): which scraper search found the job.
        BM25 search: (title||' '||company||' '||description) <@> to_bm25query('text','jobs_search_bm25_idx')
        returns negative scores, lower = better. Detected technologies live in the server's memory, not SQL.
        """
        try:
            rows, truncated = await STATE.db.fetch_limited(query.strip().rstrip(";"), max_rows)
        except (asyncpg.PostgresError, asyncpg.InterfaceError) as error:
            raise ToolError(f"SQL error: {error}") from error
        return _jsonable({"rows": [dict(r) for r in rows], "row_count": len(rows), "truncated": truncated})


# --- login page ----------------------------------------------------------------------------------
LOGIN_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">
<title>Authorize · ai-verticals MCP</title><style>
body{{font:15px/1.5 system-ui,sans-serif;background:#0b0d12;color:#e6e8ee;display:grid;place-items:center;min-height:100vh;margin:0}}
main{{background:#151922;border:1px solid #262c3a;border-radius:12px;padding:28px;max-width:420px;width:calc(100% - 32px)}}
h1{{font-size:18px;margin:0 0 12px}} dl{{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;margin:16px 0;font-size:13px}}
dt{{color:#8b93a7}} dd{{margin:0;word-break:break-all}} input{{width:100%;box-sizing:border-box;padding:10px;border-radius:8px;
border:1px solid #333b4d;background:#0b0d12;color:inherit;font:inherit}} .row{{display:flex;gap:8px;margin-top:14px}}
button{{flex:1;padding:10px;border-radius:8px;border:0;font:inherit;cursor:pointer}} .ok{{background:#4f7cff;color:#fff}}
.no{{background:#262c3a;color:#e6e8ee}} .err{{color:#ff7a7a;font-size:13px}}</style></head><body><main>
<h1>Authorize access to the ai-verticals job data</h1>
<p>An MCP client is asking for read-only access. Approve only if you started this connection.</p>
<dl><dt>Client</dt><dd>{client}</dd><dt>Returns to</dt><dd>{redirect}</dd><dt>Access</dt><dd>{scope} (read-only)</dd></dl>
{error}<form method="post" action="/oauth/login" autocomplete="off">
<input type="hidden" name="request" value="{request}">
<label for="t">Owner token</label><input id="t" name="token" type="password" autofocus>
<div class="row"><button class="no" name="action" value="deny">Deny</button>
<button class="ok" name="action" value="approve">Approve</button></div></form></main></body></html>"""


def _security_headers(redirect_origin: str | None = None) -> dict[str, str]:
    form_action = "'self'" + (f" {redirect_origin}" if redirect_origin else "")
    return {
        "Content-Security-Policy": f"default-src 'none'; style-src 'unsafe-inline'; form-action {form_action}; "
                                   "frame-ancestors 'none'; base-uri 'none'",
        "X-Frame-Options": "DENY",
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }


def _origin(uri: str) -> str:
    p = urlparse(uri)
    return f"{p.scheme}://{p.netloc}"


def register_login_routes(server: MCPServer, provider: JobsOAuthProvider, limiter: LoginLimiter) -> None:
    def page(pending, error: str = "", status: int = 200) -> HTMLResponse:
        redirect = str(pending.params.redirect_uri)
        body = LOGIN_HTML.format(
            client=html.escape(pending.client.client_name or pending.client.client_id),
            redirect=html.escape(_origin(redirect)), scope=html.escape(SCOPE),
            request=html.escape(pending.request_id),
            error=f'<p class="err">{html.escape(error)}</p>' if error else "",
        )
        return HTMLResponse(body, status_code=status, headers=_security_headers(_origin(redirect)))

    def gone() -> HTMLResponse:
        return HTMLResponse("<p>This authorization request expired or was already used. Start the connection "
                            "again from your MCP client.</p>", status_code=400, headers=_security_headers())

    @server.custom_route("/oauth/login", methods=["GET"], include_in_schema=False)
    async def login_form(request: Request) -> Response:
        pending = await provider.load_pending(request.query_params.get("request", ""))
        return page(pending) if pending else gone()

    @server.custom_route("/oauth/login", methods=["POST"], include_in_schema=False)
    async def login_submit(request: Request) -> Response:
        form = await request.form()
        pending = await provider.load_pending(str(form.get("request", "")))
        if pending is None:
            return gone()
        redirect_headers = _security_headers(_origin(str(pending.params.redirect_uri)))
        if form.get("action") != "approve":
            return RedirectResponse(provider.finish_pending(pending, approved=False), 302, headers=redirect_headers)
        ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")
        if limiter.blocked(ip):
            return page(pending, "Too many failed attempts. Try again in 15 minutes.", 429)
        if not provider.owner.check(str(form.get("token", ""))):
            limiter.fail(ip)
            log.warning("owner token rejected on /oauth/login from %s", ip)
            await asyncio.sleep(1)
            return page(pending, "Wrong token.", 401)
        log.info("authorization approved for client %s", pending.client.client_id)
        return RedirectResponse(provider.finish_pending(pending, approved=True), 302, headers=redirect_headers)

    @server.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(request: Request) -> Response:
        index = STATE.index
        return JSONResponse({"ok": True, "index_ready": index.ready.is_set(), "index_error": bool(index.last_error)})


# --- app -----------------------------------------------------------------------------------------
def _env_list(name: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]


def build_app():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    public_url = os.environ.get("MCP_PUBLIC_URL", "https://mcp.ai-verticals.dev").rstrip("/")
    public_host = urlparse(public_url).netloc
    state_dir = Path(os.environ.get("MCP_STATE_DIR", "/data"))

    owner = OwnerTokens(_env_list("MCP_OWNER_TOKEN_SHA256"))
    provider = JobsOAuthProvider(
        Store(state_dir / "oauth.sqlite3"), owner, public_url,
        redirect_allowlist=DEFAULT_REDIRECT_ALLOWLIST + tuple(_env_list("MCP_REDIRECT_ALLOWLIST")),
    )
    server = MCPServer(
        name="ai-verticals-jobs",
        title="ai-verticals jobs",
        instructions=INSTRUCTIONS,
        website_url="https://ai-verticals.dev",
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=public_url,
            resource_server_url=f"{public_url}/mcp",
            required_scopes=[SCOPE],
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]),
            revocation_options=RevocationOptions(enabled=True),
            validate_token_resource=False,
        ),
    )
    register_tools(server)
    register_login_routes(server, provider, LoginLimiter())

    STATE.db = Database(os.environ["MCP_DATABASE_URL"])
    STATE.matcher = TechMatcher()
    STATE.index = TechIndex(STATE.db, STATE.matcher, int(os.environ.get("MCP_INDEX_REFRESH_SECONDS", "600")))

    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        host="0.0.0.0",
        max_request_body_size=256 * 1024,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[public_host, "localhost:*", "127.0.0.1:*"],
            allowed_origins=["https://claude.ai", "https://claude.com", *_env_list("MCP_ALLOWED_ORIGINS")],
        ),
    )

    inner_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app_):
        await STATE.db.start()
        task = asyncio.create_task(STATE.index.run_forever())
        try:
            async with inner_lifespan(app_) as value:
                yield value
        finally:
            task.cancel()
            await STATE.db.stop()

    app.router.lifespan_context = lifespan
    return app
