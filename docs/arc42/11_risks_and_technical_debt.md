---
title: "11. Risks and technical debt"
type: "architecture-concept"
status: "draft"
tags: ["arc42", "risks", "tech-debt", "scraping"]
created: "2026-12-20"
---

# 11. Risks and technical debt

Collected on 2026-12-20 while harvesting code comments, plus checks against the live database the same day.

## 11.1 Risks

| Risk | Where | Mitigation today |
| --- | --- | --- |
| Source markup drifts: LinkedIn apply-CTA classes, Xing empty-state class hashes and testids, Glassdoor challenge titles. | `linkedin_prune.py`, `xing_prune.py`, `xing_cities.py`, `glassdoor_cities.py` | Prune treats every unclear answer as alive. Xing prune relies on HTTP 410/404, with markup only as a backup. |
| Glassdoor depends on a residential proxy, because Cloudflare blocks the server's datacenter IP. | `GLASSDOOR_PROXY_URL` | None besides the proxy. Without it every request gets a 403. |
| Glassdoor fingerprints are coupled to the CloakBrowser binary's Chrome version (146). Upgrading CloakBrowser changes the real TLS handshake. | `glassdoor_cities.py` | Rotate by seed only, never override brand or UA (§8.2). Recheck after each CloakBrowser upgrade. |
| curl_cffi impersonation profiles age. | `IMPERSONATIONS` in `_linkedin_state.py` | Review the list on every curl_cffi upgrade. A name curl_cffi does not know fails at rotation, mid-run, and a test covers that. |
| LinkedIn tightens its 429 JavaScript check. | `_linkedin_browser.py` | Signed-cookie hand-off on the direct route, IP rotation on the proxy route. |
| Xing `sincePeriod` values beyond 24 h are unknown. | `xing_cities.py` | Only `LAST_24_HOURS` and no filter are used. |
| DeepSeek retires model names without notice (2026-07-24 to 26 outage). | `classifier/src/deepseek.ts`, `analytics/` | Explicit pin, `DEEPSEEK_MODEL` override, startup model check ([ADR 0003](../adrs/0003-pin-deepseek-model-and-disable-thinking.md)). |
| Company kinds cover only companies with at least 2 active listings. The long tail counts as employer by default. | `company_kinds` | Permissive LEFT JOIN default (§8.7). |
| Legacy salaries stay visible until a fresh scrape pins their kind. | `job_salaries` | Fresh labels always win on upsert (§8.6). |
| The LinkedIn and Xing daily pipelines share `data/processed/merged-latest.json` and `db_existing.json`. A slow LinkedIn scrape (13.7 h on 2026-08-11) can overlap Xing's merge and import and overwrite its inputs. On 2026-12-19 the runs overlapped (LinkedIn scraped until 22:31 UTC, Xing ran 21:00 to 21:54) without their merge phases colliding. | `scripts/linkedin_daily.sh`, `scripts/xing_daily.sh` | None. Needs a lockfile or run-scoped paths. |

## 11.2 Technical debt

- 40 rows imported on 2026-05-19 carry repeated source tokens (for example `glassdoor+glassdoor+…`, up to 17 times). Current code unions sources as a set (`scrapers/src/scrapers/dedup/fuzzy.py`), so this is old data only. Fix: a one-off UPDATE that rebuilds `source` from its distinct, sorted tokens.
- `BRAND_FINGERPRINTS` in `glassdoor_cities.py` (30 brand and version pairs plus a length assert) is no longer used: identity rotates by fingerprint seed only. Delete it in the vulture step of the migration.
- Comment numbers went stale. `growth.get.ts` said about 40% of rows had a `posted_date` (Xing 0%). On 2026-12-20 the real figures were 97.4% overall, LinkedIn 99.8%, Xing 93%, Glassdoor 0%. `enrich-companies.ts` said 61% of rows were inactive; the real figure was 81%. Measurements now live in §8 with a date.
- The landing page (`dashboard/app/pages/index.vue`) shows placeholder testimonials "until real quotes land".
- `scripts/scrape_status.py` runs on the host's `python3`, outside every uv package (see `docs/ai-starter-migration.md`, step 5).
- Until 2026-12-20 the dedup rebuild ran in production from uncommitted files: the images build from the working tree, and the live model needs the 15-feature extractor that only existed there. Committed with `feat/dedup-ml-model`. Lesson: check `git status` before trusting that `main` is what runs.
- 17 of the 254 rows the backfill absorbed are active again (updated as late as 2026-12-15). A re-scrape that hits an absorbed row's exact (source, source_id) reactivates it through the upsert, so the duplicate is live again. Fix: when the upsert lands on a row that a merge absorbed, fold it into its survivor instead of reactivating it, and re-run `make dedup-backfill`.
- A code comment in `db/src/merge-duplicates.ts` names a `make dedup-backfill-undo` target that does not exist (undo is the manual UPDATE in §8.5).
