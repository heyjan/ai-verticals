---
title: "9. Architecture decisions"
type: "architecture-concept"
status: "active"
tags: ["arc42", "adr"]
created: "2026-12-20"
---

# 9. Architecture decisions

One line per accepted ADR. The reasoning lives in the ADR.

- [ADR 0001](../adrs/0001-soft-delete-listings.md): listings are soft-deleted (`active = false`), never deleted.
- [ADR 0002](../adrs/0002-company-identity-mapping-tables.md): company identity is kept in mapping tables (`company_aliases`, `company_kinds`) decided by an LLM, and `jobs.company` is never rewritten.
- [ADR 0003](../adrs/0003-pin-deepseek-model-and-disable-thinking.md): DeepSeek model pinned in one place, with thinking off by default.
- [ADR 0004](../adrs/0004-salary-provenance.md): salaries are shown by provenance (`job_salaries`), not from the raw scraped string.
