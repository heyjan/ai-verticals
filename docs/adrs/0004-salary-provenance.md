---
title: "ADR 0004: Show salaries by provenance"
type: "adr"
status: "active"
tags: ["adr", "salary", "data-model"]
created: "2026-12-20"
---

# ADR 0004: Show salaries by provenance

- Status: accepted. Recorded on 2026-12-20 from code comments; introduced with migration 0009.
- Where: `job_salaries` (`db/src/schema.ts`), `scrapers/src/scrapers/merge.py`, `scrapers/src/scrapers/xing_cities.py`, `db/src/import/from-json.ts`, `dashboard/server/utils/salary.ts`.

## Context

`jobs.salary` is the raw scraped string. Xing and Glassdoor fill the same slot with either the employer's published range or their own estimate, and the rendered cards look identical. LinkedIn's guest card does not say which it is. Showing the raw string presents portal guesses as offers.

## Decision

- One structured row per job in `job_salaries` with a `kind`: employer, estimate, unknown or legacy. It also records an `origin` (xing, glassdoor, linkedin or legacy) and amounts in whole currency units per `period`.
- Only employer and legacy figures are shown (`SHOWN_SALARY_KINDS`). Estimates are kept for analysis, and unknown figures are never shown.
- On upsert a fresh employer or estimate label always wins, and `unknown` only replaces `unknown`.

## Alternatives considered

- Show the raw string (the behaviour before migration 0009): rejected, for the reason above.

## Consequences

- Every salary display reads `job_salaries`, never `jobs.salary`.
- Rows imported before provenance existed stay `legacy`, and are shown, until a fresh scrape pins their kind.
- During merges, salary and provenance travel together, and the employer's figure beats an estimate (§8.5).
