---
title: "ADR 0003: Pin the DeepSeek model and keep thinking off"
type: "adr"
status: "active"
tags: ["adr", "llm", "deepseek", "cost"]
created: "2026-12-20"
---

# ADR 0003: Pin the DeepSeek model and keep thinking off

- Status: accepted. Recorded on 2026-12-20 from code comments; the pin dates from 2026-08-05.
- Where: `classifier/src/deepseek.ts` (`MODEL`, `REQUEST_EXTRAS`, startup check), `analytics/src/analytics/main.py`.

## Context

- DeepSeek retired the `deepseek-chat` and `deepseek-reasoner` aliases with the V4 release (cutoff 2026-07-24 15:59 UTC). Enforcement was switched on for about 48 hours and took the daily categorize step down from 2026-07-24 to 26 with `400 The supported API model names are deepseek-v4-pro or deepseek-v4-flash`.
- The alias later soft-routed to `deepseek-v4-flash` again, but past its retirement date it can be withdrawn at any time. While it routes, answers come from a different model than the one requested, with no record of which.
- V4 models think by default, and `max_tokens` is shared with reasoning. A batch that reasons past the limit returns HTTP 200 with `finish_reason=length` and an empty body. That "empty response" broke categorize, classify and the dedup judge in three separate ways.
- The retired alias routed to V4-Flash without thinking, so pinning `deepseek-v4-flash` silently switched these jobs into thinking mode.
- Measured on a trivial prompt: 95 reasoning tokens plus 6 content tokens with thinking, against 5 tokens in total without. That is about 20x the billed output for rule-following classification.

## Decision

- Pin the model explicitly, in one place per service. `DEEPSEEK_MODEL` overrides it without touching source or rebuilding the image.
- Send thinking disabled by default. `DEEPSEEK_THINKING=1` turns it on for a run that is worth the cost.
- Check at startup with one `GET /models` that the pinned model is served, so the next retirement fails loudly before any batch starts. A network failure there does not block the run.

## Alternatives considered

- Keep using the alias: rejected, for silent model swaps and unannounced withdrawal.
- Keep the V4 default (thinking on): rejected, for about 20x billed output on rule-following classification, and the empty-body failures above.

## Consequences

- A model retirement means changing one constant or setting one variable.
- Token budgets (for example 200 tokens in `enrich-companies.ts`) are sized for non-thinking output and break if thinking is switched on without raising them.
