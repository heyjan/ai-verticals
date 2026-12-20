---
title: "ADR 0001: Soft-delete listings instead of deleting them"
type: "adr"
status: "active"
tags: ["adr", "data-model", "pipeline"]
created: "2026-12-20"
---

# ADR 0001: Soft-delete listings instead of deleting them

- Status: accepted. Recorded on 2026-12-20 from code comments; the decision was already implemented.
- Where: `jobs.active` (`db/src/schema.ts`), `db/src/prune-jobs.ts`, `classifier/src/categorize-jobs.ts`, `db/src/import/from-json.ts`.

## Context

Listings leave the live dataset for two reasons: the source took them down (prune), or the LLM judged them not AI-related (categorize). Categorize used to hard-DELETE its rejects, cascading to `job_subcategories` and `job_tools`. It was the only destructive removal path in the pipeline, and it made 5,448 rejections impossible to audit afterwards. Deleted rows also lose the description and enrichment that cost scraping and LLM calls to obtain.

## Decision

Nothing removes a listing row. Both paths set `active = false`. Live queries filter `active = true`. An import that sees the listing again sets it back to active.

## Alternatives considered

- Hard delete (categorize's earlier behaviour): rejected, for the auditability and data loss above.

## Consequences

- Every query must remember `active = true` (dashboard, MCP, analytics, rankings).
- The table keeps growing (81% inactive on 2026-12-20). Rankings count active rows by default.
- Rejections can be reviewed and reversed with one UPDATE. The categorize backlog query filters on `active`, so rejected rows are not judged again.
