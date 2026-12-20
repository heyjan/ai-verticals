---
title: "ADR 0002: Company identity in LLM-decided mapping tables"
type: "adr"
status: "active"
tags: ["adr", "companies", "llm", "data-model"]
created: "2026-12-20"
---

# ADR 0002: Company identity in LLM-decided mapping tables

- Status: accepted. Recorded on 2026-12-20 from code comments; grouping rules chosen 2026-08-12.
- Where: `company_aliases` and `company_kinds` (`db/src/schema.ts`), `classifier/src/group-companies.ts`, `classifier/src/classify-company-kinds.ts`, `dashboard/server/utils/companies.ts`.

## Context

Job rows were deduplicated, but company names stayed fragmented. "Accenture DACH", "Accenture Dienstleistungen GmbH" and "Accenture" counted as three employers (29 + 26 + 12 listings), which split every "who is hiring" ranking. Separately, a "top employers" list was led by Instaffo, a job board reposting other employers' ads (32 active listings across 49 cities), and DataAnnotation, a gig platform posting one remote engagement across 27 cities (54 active). Both answer the wrong question.

## Decision

- Two mapping tables keyed on the canonical name: `company_aliases` (variant to canonical brand) and `company_kinds` (employer, staffing, jobboard, platform). `jobs.company` is never rewritten.
- Candidates are generated mechanically and adjudicated by the LLM, with the rules from §8.7 in the prompt: brand level; independently listed companies stay separate; organisations sharing a first word never group; spelling and encoding variants do group.
- `source='manual'` rows are authoritative and survive every re-run. A missing kind means employer.

## Alternatives considered

- Whole-token prefix rules: about 90% right, but they fail where it matters. A junk scrape value ("Technische Universität") acts as a magnet and swallows TU Berlin, Darmstadt and Hamburg. Separately listed firms (Siemens Healthineers) fold into a parent.
- Keyword detection of staffing agencies: does not work. Consultancies say "unser Kunde" constantly, so Deloitte (65 hits), adesso (59) and Accenture (52) outrank Instaffo (17) on that signal while being genuine employers.
- Rewriting `jobs.company`: rejected. The scraped string is part of the dedup signal and of the source record, and a mapping can be re-run or corrected without touching job rows.

## Consequences

- Every company count must join the identity tables (`companies.ts` provides the JOINs) to rank canonical employers.
- Only companies with at least 2 active listings are classified; the long tail appears as scraped and counts as employer.
- Company descriptions are re-keyed onto canonical names after each grouping run.
