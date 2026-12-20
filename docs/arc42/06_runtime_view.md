---
title: "6. Runtime view"
type: "architecture-concept"
status: "draft"
tags: ["arc42", "pipeline", "import", "cron"]
created: "2026-12-20"
---

# 6. Runtime view

Harvested on 2026-12-20 from code comments and Makefile target descriptions on `main` (d207f9f). The concepts behind each step are in [§8](08_crosscutting_concepts.md).

## 6.1 Daily pipelines

Each pipeline runs detached (`BG=1`, tmux) so it survives SSH disconnects:

| Target | Steps |
| --- | --- |
| `make linkedin-daily` | scrape the past 24 h, merge, cross-DB dedup, import. `VIA=proxy` (default) or `VIA=local`. |
| `make xing-daily` | incremental scrape (radius 20 km), merge, clean, import, categorize. |
| `make daily` | the full cycle, with LinkedIn and Glassdoor in parallel. |
| `make linkedin-prune`, `make xing-prune` | check one seventh of the listings per day (`id % 7`), plus a full sweep weekly. |

Order matters:

1. **Scrape** writes raw JSON and an append-only progress JSONL to `data/raw/`.
2. **Merge** (`scrapers/src/scrapers/merge.py`) unifies the sources, deduplicates the batch and collapses prefix-variant company names. It updates the stable `data/processed/merged-latest.json` pointer so later steps never need the timestamp. Where the filesystem has no symlinks, the pointer is a copy.
3. **Clean** (`clean.py`) applies the regex relevance filter and repoints `merged-latest.json` to its filtered output.
4. **Cross-DB dedup** (`resolve_db.py`) splits the batch into `new` rows and `merges` into existing rows.
5. **Import** (`db/src/import/from-json.ts`), see 6.2.
6. **Categorize** gives jobs that arrived as 'Other' a category and deactivates non-AI ones. It must run before classify, which skips 'Other'.
7. **Classify** assigns sub-segments and tools in LLM batches.

A failing categorize step is only logged as a warning by the daily scripts (`make categorize || log WARNING`). That is why the classifier checks at startup that its pinned model is still served: a retired model fails loudly there instead of stranding a half-done batch.

## 6.2 Import semantics (`db/src/import/from-json.ts`)

- Input is either the legacy flat array of jobs or the `{ new, merges }` shape from `resolve_db`.
- New rows are upserted with `ON CONFLICT (source, source_id) DO UPDATE`:
  - a known `posted_date` is kept when a later re-import (for example a Glassdoor duplicate with no absolute date) carries null;
  - a non-default category already in the DB is preserved, because the merged JSON has no category and would reset it to 'Other', wiping labels from the seed or a prior classify run;
  - re-appearing in a scrape reactivates a soft-deleted row;
  - a row counts as new in this run when its `created_at` equals `last_seen_at`.
- Merges fold a duplicate into its matched row: the sources are unioned, the more complete fields filled in (already computed by `resolve_db`), and `last_seen_at` refreshed.
- Relabelling the source can collide with `jobs_source_unique` when another row already holds (new source, same `source_id`). Example: Xing reuses a listing id for a retitled job, leaving an old `linkedin+xing` row next to a new `xing` one. The import then keeps the current source and still applies the enrichment. Before this rule, one such collision aborted the whole import.
- Salaries are upserted by the provenance rules in §8.6. A merge where the existing row's legacy salary won records nothing new.
- Search hits: one row per (job, source, keyword, city). A re-find bumps `times_seen` and `last_seen_at`. Hits are deduplicated first, because Postgres refuses to update the same row twice in one `INSERT … ON CONFLICT`, and a new row and a merge can land on the same job.
- Posting dates: a `YYYY-MM-DD` date is extracted from LinkedIn's value ("2026-06-01") or Xing's JSON-LD ("2026-05-28T00:00:00Z"). Relative or garbage values become null.

## 6.3 Classifier runs

- `discover-taxonomy.ts` samples descriptions per category, asks the model for sub-segments and tools, and replaces both tables in one transaction, so a partial run cannot leave the taxonomy half stale.
- `classify-jobs.ts` writes per batch in one transaction, so a mid-run failure leaves existing classifications intact.
- `group-companies.ts`, then `classify-company-kinds.ts`, maintain company identity (§8.7). `enrich-companies.ts` fetches short German descriptions for the top 50 companies by active listings plus the top 50 US-headquartered ones (the dashboard's US filter needs those). It only fetches companies that newly entered the top set, unless run with `FORCE=1`.
- `sample-other-quality.ts` is a one-off audit: 100 random 'Other' jobs are judged by the model, to tell whether the bucket is missed AI jobs or noise that leaked through `clean.py`.
