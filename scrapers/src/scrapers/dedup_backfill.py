#!/usr/bin/env python3
"""Merge duplicate rows already sitting in the database.

`resolve_db.py` folds an *incoming* batch into existing rows — it never
compares existing rows against each other. So every duplicate imported before
the 2026-08-11 blocking fix is still there: 265 pairs at the time of writing,
178 of them cross-entity ("Liebherr Group" vs "Liebherr-Werk Ehingen GmbH",
"Sonova Group" vs "Sonova Gruppe"). This is the one-off catch-up.

It only writes a plan. `db/src/merge-duplicates.ts` applies it, so the write
path stays in one place alongside prune-jobs.ts and from-json.ts.

The merge is reversible by construction: losing rows are deactivated
(active=false), never deleted, and the plan records exactly which row absorbed
which so it can be undone from the file alone.

Survivor choice, in order: most sources already merged, then longest
description, then lowest id — so the row that already carries the most
evidence wins and ids stay stable.

Usage (scrapers image, data mounted):
    python -m scrapers.dedup_backfill \
        --jobs data/processed/active_jobs.json \
        --out  data/processed/dedup_backfill_plan.json
"""

import argparse
import itertools
import json
from collections import defaultdict
from pathlib import Path

from .dedup import DEFAULT_MODEL_PATH, build_match_fn
from .dedup.fuzzy import canonicalize_company_names
from .dedup.text import normalize_company

MAX_BLOCK = 200
# Fields the survivor absorbs from the rows it swallows, using the
# "prefer the more complete value" rule from merge_duplicate().
ENRICH_FIELDS = ("description", "salary", "job_level", "posted_ago",
                 "date_posted", "contract_type", "sector", "location", "url")


def _sources(job: dict) -> set[str]:
    return {s for s in (job.get("source") or "").split("+") if s}


def _rank(job: dict) -> tuple:
    """Sort key for survivor selection — best row first."""
    return (-len(_sources(job)), -len(job.get("description") or ""), job.get("id", 0))


def build_clusters(jobs: list[dict], match_fn) -> list[list[dict]]:
    """Transitive closure of matching pairs within canonicalized company blocks."""
    canon, _ = canonicalize_company_names(jobs)
    blocks: dict[str, list[dict]] = defaultdict(list)
    for orig, c in zip(jobs, canon):
        blocks[normalize_company(c["company"])].append(orig)

    parent: dict[int, int] = {}

    def find(x: int) -> int:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[rx] = ry

    for block in blocks.values():
        if not (2 <= len(block) <= MAX_BLOCK):
            continue
        for a, b in itertools.combinations(block, 2):
            if match_fn(a, b):
                union(a["id"], b["id"])

    by_id = {j["id"]: j for j in jobs}
    groups: dict[int, list[dict]] = defaultdict(list)
    for jid in parent:
        groups[find(jid)].append(by_id[jid])
    return [g for g in groups.values() if len(g) > 1]


def plan_for(cluster: list[dict]) -> dict:
    ordered = sorted(cluster, key=_rank)
    survivor, losers = ordered[0], ordered[1:]

    sources = set(_sources(survivor))
    for l in losers:
        sources |= _sources(l)

    updates: dict[str, str] = {"source": "+".join(sorted(sources))}
    for field in ENRICH_FIELDS:
        best = survivor.get(field) or ""
        for l in losers:
            cand = l.get(field) or ""
            if len(cand) > len(best):
                best = cand
        if best and best != (survivor.get(field) or ""):
            updates[field] = best

    return {
        "survivor_id": survivor["id"],
        "survivor_title": survivor.get("title", ""),
        "survivor_company": survivor.get("company", ""),
        "city": survivor.get("city", ""),
        "deactivate_ids": [l["id"] for l in losers],
        "absorbed": [{"id": l["id"], "company": l.get("company", ""), "source": l.get("source", "")}
                     for l in losers],
        "updates": updates,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Plan a merge of duplicates already in the DB")
    ap.add_argument("--jobs", required=True, help="JSON array of ACTIVE jobs")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default=DEFAULT_MODEL_PATH)
    ap.add_argument("--show", type=int, default=15)
    args = ap.parse_args()

    jobs = [j for j in json.loads(Path(args.jobs).read_text(encoding="utf-8"))
            if (j.get("title") or "").strip() and (j.get("company") or "").strip()]
    match_fn, desc = build_match_fn(args.model)
    print(f"matcher: {desc}\nactive rows: {len(jobs):,}")

    clusters = build_clusters(jobs, match_fn)
    plans = [plan_for(c) for c in clusters]
    total_deact = sum(len(p["deactivate_ids"]) for p in plans)
    cross = sum(1 for p, c in zip(plans, clusters)
                if len({normalize_company(j["company"]) for j in c}) > 1)

    print(f"clusters to merge : {len(plans):,}")
    print(f"rows deactivated  : {total_deact:,}  (active=false, reversible)")
    print(f"cross-entity      : {cross:,}\n")

    for p in plans[: args.show]:
        print(f"  keep [{p['survivor_id']}] {p['survivor_title'][:52]}")
        print(f"       {p['survivor_company'][:40]:<40} {p['city'][:18]} -> source={p['updates']['source']}")
        for a in p["absorbed"]:
            print(f"    fold [{a['id']}] {a['company'][:40]:<40} ({a['source']})")
        print()

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(plans, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"plan -> {args.out}  (apply with `make dedup-backfill-apply`)")


if __name__ == "__main__":
    main()
