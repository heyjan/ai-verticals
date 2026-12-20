---
title: "8. Cross-cutting concepts"
type: "architecture-concept"
status: "draft"
tags: ["arc42", "scraping", "dedup", "llm", "data-model", "auth"]
created: "2026-12-20"
---

# 8. Cross-cutting concepts

This section was harvested on 2026-12-20 from the code comments on `main` (d207f9f), before the comments were removed (see `docs/ai-starter-migration.md`). It records why things are the way they are: external-system behaviour, incidents, measurements, and rules the code cannot express. File paths say where the behaviour lives. Constants are named, not copied, because values drift. Measurements carry their date.

## 8.1 Listings are soft-deleted, never deleted

- A listing that disappears at the source, or is judged non-AI, gets `active = false` and keeps its description and enrichment. Every live query filters `active = true` (`db/src/schema.ts`). See [ADR 0001](../adrs/0001-soft-delete-listings.md).
- A listing that shows up again in a scrape is reactivated by the import.
- On 2026-12-20, 81% of all rows were inactive. Rankings therefore count active listings by default (for example `classifier/src/enrich-companies.ts`, `RANK_ALL_TIME=1` to count all).

## 8.2 Scraping

### Search targeting (`scrapers/src/scrapers/_cities.py`)

- A sweep runs one nation-wide pass first (sentinel `COUNTRYWIDE`: LinkedIn location "Germany", Glassdoor's nation location id), then the curated city list.
- The city list is ordered by priority (metros, then tech hubs). Coordinates are only used to prune redundant cities, so about 1 km precision is enough.
- The redundancy prune drops a city that lies inside a kept city's search radius. Exceptions are distinct labour markets worth their own search: Düsseldorf (otherwise dropped for Köln) and Mainz (otherwise dropped for Frankfurt am Main).
- Radius: LinkedIn's guest-API `distance` parameter is in miles whatever the UI locale. 25 mi (about 40 km) pulls in towns such as Neu-Ulm and Heidenheim around Ulm. Xing offers only 20 or 50 km. 50 is too broad, so 20 is used. The nation-wide pass uses no radius.
- Time window: LinkedIn `f_TPR=r<seconds>` (24 h for the daily cron, 7 days for the initial backfill). Xing `sincePeriod`: only `LAST_24_HOURS` is confirmed to work. The longer tokens return nothing, so their real enum names are unknown and they are omitted.
- Xing caps results at about 570 jobs per keyword, and deeper pages are rarely fresh.

### Keyword effectiveness

- Keywords run in order and stop at the per-city cap (`max_per_city`). A keyword missing from a city's stats never ran there, and `capped=True` marks the one that hit the cap. Read `job_search_hits` with that in mind.
- Every (keyword, city) search that found a posting travels with it through merge and dedup into `job_search_hits`: one row per (job, source, keyword, city), with `times_seen` counting re-finds. Merged postings keep the union of their hits. Purpose: judge which keywords earn their requests.

### LinkedIn (`linkedin_cities.py`, `_linkedin_state.py`, `_linkedin_browser.py`)

Two routes, each with one consistent identity:

- **Direct (server IP).** One IP and one identity for the whole run. A 429 is waited out (`BACKOFFS`), and long pauses between requests (`DELAYS`, halved for job details) protect the single IP. LinkedIn answers a 429 with a JavaScript check: the server sets an unsigned `ccookie`, the page's script signs it (valid 20 minutes) and reloads. curl_cffi runs no JavaScript, so one CloakBrowser stays open and is used only on a 429. It is given the refused page with its unsigned cookie, lets the script run, and hands the signed cookies back to curl_cffi, which does all fetching. Loading the URL afresh is not enough, because LinkedIn often lets the browser in without a check and nothing gets signed. Measured on the server's IP, 2026-12-17: 18% of requests refused with the signed cookie against 44–48% without, and right after a 429, 1 of 17 retries refused instead of 19 of 42. Browser and curl_cffi must share one IP and one identity, so this works on the direct route only.
- **Rotating residential proxy.** A 429 is answered by switching exit IP (fresh session) with a short pause (`PROXY_BACKOFFS`). There are 16 retries because many residential IPs are throttled too: with 4 retries, one unlucky streak crashed the whole run 8 times during the 2026-12-14 resume. Worst case is about 3 minutes for one request. Pauses are short (`PROXY_DELAYS`), since the long direct-route pause only costs time here.
- IP, cookies and browser profile belong together. They stay fixed for one session and are replaced together after a 429 or at `SESSION_SECONDS` / `SESSION_REQUESTS`. A silent reconnect (new exit IP) also drops the cookies.
- Browser profiles (`IMPERSONATIONS`): only curl_cffi's built-in profiles, which were captured from real browsers so TLS, HTTP/2 and headers match. An invented combination is easier to spot than a common one. Keep to the latest versions of each browser and review the list when upgrading curl_cffi. The direct route mirrors its real browser instead. Stats are kept per profile: requests and 429s overall and for the first request of a session, which is the fair comparison because it has no history.
- Checkpoints resume by run id, including a retry after midnight. Checkpoints of other run ids are never resumed and are deleted after `STALE_RUN_DAYS`. Today's run fetches fresh instead of replaying yesterday's unfinished page.
- Progress files (`data/raw/*_progress_*.jsonl`) are append-only with fsync after each event. `scripts/scrape_status.py` skips a partially written last line.

### Glassdoor (`glassdoor_cities.py`)

- A residential proxy (`GLASSDOOR_PROXY_URL`) is mandatory in practice. Cloudflare scores the server's datacenter IP too low to clear the managed challenge regardless of browser stealth, so without the proxy every request gets a 403.
- Identity rotates by `--fingerprint=<seed>` only. The seed deterministically rotates GPU, canvas, WebGL, audio, fonts and screen size (89,000+ identities). Do not override brand, brand version or user agent: the CloakBrowser binary is Chrome 146, and a different UA / Client-Hints version contradicts the real TLS handshake, which Cloudflare detects. History: overriding `user_agent` alone produced a UA / Client-Hints mismatch flagged on every run. A pool of 30 (brand, version) pairs passed as CloakBrowser flags kept them in sync, and seed-only rotation replaced that pool.
- `geoip=True` aligns timezone and locale to the proxy exit IP and sets the WebRTC IP, so WebRTC does not leak the real one.
- With the residential proxy, CloakBrowser clears Cloudflare's managed challenge by itself in about 5–10 s. Just wait. Calling `turnstile.reset()` or clicking the iframe interrupts the auto-resolve, and the challenge never completes. Challenge page titles are matched in lowercase, German and English forms.
- Location lookup: the nation-wide sweep picks the "N" (nation) result for Deutschland, falling back to any nation result. A city prefers locationType "C" in Germany, falling back to the first German city. In Glassdoor's URL grammar, `IC` means inside city and `IN` inside nation.
- Every city gets a fresh browser and identity. A failed page re-warms the session once with a fresh browser and retries. A longer cool-down between cities (about 12 s by default) stays under Glassdoor's per-IP rate threshold.

### Xing (`xing_cities.py`)

- The search page embeds its Apollo cache as `window.crate={...}`. Each result is a `"VisibleJob:<id>.<hash>"` entry whose `salary.__typename` is `SalaryRange` (stated by the employer, "Arbeitgeberangabe") or `SalaryEstimate` (Xing's own estimate). The rendered card shows both identically. The blob is not strict JSON, so the parser splits on the entry keys and decodes only the flat salary object.
- JSON-LD descriptions are HTML-escaped and keep the source's newlines. Unescape, strip tags, collapse whitespace. Xing renders empty template fields as the literal text `null` at the start of the description. Only that leading run is stripped, because a developer posting may legitimately mention `null`.
- Card parsing: the company is the `<p>` after the title (stable testid prefix). The location comes from a multi-location container with the "+ N weitere" overflow removed. The employment type from the detail page beats the marker chip.

## 8.3 Listing liveness (prune)

Files: `scrapers/src/scrapers/linkedin_prune.py`, `scrapers/src/scrapers/xing_prune.py`, `db/src/prune-jobs.ts`.

- Principle: a false "alive" is acceptable, a false "dead" is not. Throttling statuses (`THROTTLE_CODES`: LinkedIn 403/429/999, Xing 403/429) get a backoff and then count as unknown, and the row is kept. Xing starts answering 403 to perfectly live URLs at about 1 request per second. After `MAX_CONSECUTIVE_THROTTLE` throttled answers in a row the sweep is soft-blocked and stops.
- LinkedIn: a live guest card renders an apply call-to-action, and a closed one shows "No longer accepting applications". The generic `top-card-layout__cta` class also styles the sign-in CTA on closed cards, so the check keys off apply-specific markers (`APPLY_MARKERS`: the apply modal trigger for both offsite and Easy Apply, the offsite-apply icon, the primary-CTA styling). That signal split the validation set into 14 live and 26 closed. `RENDER_MARKER` must confirm a real card rendered before a missing CTA counts as closed. The closed banner is rendered client-side, so it is only a backup signal. A 200 with neither card nor CTA (bot wall, interstitial) keeps the job.
- Xing: 410 Gone and 404 are definitive. In HEAD mode, 200 means live. The empty-state substrings are only a backup because the class hashes drift. A live page always embeds a `JobPosting` JSON-LD block.
- Sharding: the daily run checks the slice `id % N` keyed to the calendar day (`toordinal()`), so consecutive days cover consecutive shards and the whole set is swept every N days, plus a full weekly sweep (Makefile). IDs are shuffled so the sweep order is not predictable.
- `prune-jobs.ts` only consumes `dead_ids` (`PRUNE_FILE` points at either pruner's output) and flips only rows that are still active, so its count means newly deactivated listings.

## 8.4 AI relevance filtering

- Stage 1, regex (`scrapers/src/scrapers/clean.py`): keyword groups decide relevance. Specific technology terms keep a job with a generic title ("Software Engineer" plus "PyTorch" is AI/ML-adjacent), while generic marketing ("we use AI to power our product") does not. `clean` repoints `merged-latest.json` to its filtered output.
- Stage 2, LLM (`classifier/src/categorize-jobs.ts`): jobs that land as 'Other' get a top-level category. It runs between import and classify because classify skips 'Other'. Listings judged non-AI are deactivated (`CATEGORIZE_REJECT=0` only writes categories). The step is reversible with one UPDATE.
- The model sees a window of the description, not its head (`descWindow` in `classifier/src/deepseek.ts`). Measured 2026-08-05: of the postings categorize had rejected as non-AI, 91% had no AI/ML signal in the first 600 characters, and for 53% the signal sat beyond them. Large employers open with "About us" copy, so the window skips the intro. A short description still yields its last characters instead of an empty string.

## 8.5 Deduplication

Files: `scrapers/src/scrapers/dedup/`, `merge.py`, `resolve_db.py`, `dedup_backfill.py`, `db/src/merge-duplicates.ts`. The matcher is the fuzzy rule plus an ML model that adds recall (a pair is a duplicate if either says so).

### Blocking

- The batch merge and the cross-DB check (`resolve_db`) share one blocking: normalized company. Company suffixes (GmbH, AG, …) are stripped so "ACME GmbH" and "ACME AG" block together.
- Blocking is an exact lookup, so brand variants land in different buckets and are never compared. LinkedIn posts under the parent brand ("Liebherr Group") and Xing under the operating entity ("Liebherr-IT Services GmbH"), so the same job imported twice. `merge.py` canonicalizes only within one batch, and the two sightings arrive on different nights. `resolve_db` therefore canonicalizes company names across new and existing rows before blocking. Only the blocking key changes; rows keep their scraped company strings.
- Invisible formatting marks (soft hyphens, zero-width spaces and joiners, BOMs) are deleted, not turned into spaces. Otherwise "RW­TH Aa­chen" normalizes to "rw th aa chen", blocks under "rw" and never matches "RWTH Aachen". 56 company names carried them. The importer (`db/src/import/from-json.ts`) strips them too, as the single choke point into the database, because they also break user search.

### Guards (run before any score)

- Country: DACH is three markets. An Austrian or Swiss posting is its own listing even when employer and title are identical, so this guard precedes every other test. Only about 10% of rows name a country in `location`, so the city carries most of the signal. The guard is deliberately conservative: an unknown country never blocks a merge, a location naming several countries counts as unknown, and place names that exist in more than one country (Baden, Höchst, Brugg) are left out.
- Company prefix collapse stops at country words: "SII Group Chile" is a prefix extension of "SII Group Germany" once legal-form and country suffixes are stripped, so any country word in the differing tail blocks it.
- City: compared fuzzily, not for equality ("Ehingen (Donau)" on LinkedIn, "Ehingen an der Donau" on Xing). The city guard must run before the exact-title shortcut. It used to run after it, so two identical titles at one employer in different cities merged without the city being checked. That was latent while blocking used the exact company string, but canonicalized blocking routes far more pairs onto the shortcut.

### Fuzzy rule

- Title normalization drops gender markers ((m/w/d), (w/m/x), "all genders", `*in` / `:in`) and a leading seniority qualifier in parentheses.
- `token_sort` is character-level, so titles that differ by one role-defining word still score in the low 80s ("Software Developer" against "AI Software Engineer" scores 81). Below `MARGINAL_BAND`, the significant-token Jaccard must also clear `JACCARD_MIN`, with glue words dropped first. Above the band the titles are near-identical and the word check is skipped.

### Model

- A title TF-IDF candidate must clear a `token_set` gate, which drops about 95% of within-company pairs before the model runs.
- Four features were added on 2026-08-05, because the previous model collapsed seniority levels and could not express the cross-entity pattern (LinkedIn parent brand against Xing legal entity):
  - `sen_gap`: the model's strongest feature, `clean_sort`, is computed on titles with seniority stripped, so it merged "Junior Machine Learning Engineer" into "Machine Learning Engineer". Level is role-defining, so it gets its own signal, and an unspecified level counts as mid, which makes "Junior X" against "X" a gap.
  - `city_sim`, with a separate "unknown" value for remote and nation-wide rows, so the tree does not confuse unknown with different.
  - `company_sort` and `company_prefix`.
- The model pins the feature list it was trained on. Loading it against code that extracts different features fails at load ("retrain with `make dedup-retrain`"), and dedup falls back to the fuzzy rule (below). Without the pin a mismatch either scores nonsense or crashes: `main`'s 11-feature code before 2026-12-20 raised `ValueError` on every pair it scored with the live 15-feature model.
- Gradient boosting, calibrated (sigmoid / Platt, the safe choice with few positives) so that a threshold found on out-of-fold predictions transfers to the refit model. Uncalibrated, a clear duplicate scored 0.80 against a 0.985 threshold. Feature importances come from a plain fit and are report-only.
- If the model file is missing or cannot be loaded (missing scikit-learn, version skew, corrupt file, feature mismatch), dedup falls back to the fuzzy rule alone and says so in the log (`dedup/__init__.py`).

### Labelling loop and quality

- `make dedup-candidates`, `dedup-judge`, `dedup-retrain`, `dedup-eval`. Each step writes to `data/processed/` and can be re-run, and the judge resumes from the verdicts already on disk.
- Why the loop exists: the 2026-06 model was fit on 520 pairs with 23 positives, resampled from marginal fuzzy bands. On live data it lifted merges by 63.6% but collapsed seniority levels, and its 85.7% cross-validated precision did not transfer. The loop labels the production pair distribution instead.
- Candidates (`dedup/candidates.py`): intra-company pairs plus the cross-company blind spot. Very large blocks are skipped as aggregator noise (job boards posting thousands of ads under one name). Cross-company pairs need a genuinely similar description, and prefix-related company pairs are grouped by first token instead of testing all pairs.
- Judge (`dedup/llm_label.py`, DeepSeek V4-Flash): a deterministic 4xx skips the batch. An empty 200 body (about 1 batch in 3, usually with `finish_reason=length`) is retried and then split, so one awkward pair does not cost the other seven. Verdicts are written atomically, so an interrupted run never truncates the file.
- Training holds out a stratified split, so the rare positive class is represented. Confirmed matches from `dedup_dbtest` are positive pairs with full text on both sides; scores EXACT or ≥ 90 are safe, below 90 review by eye. Benchmarks cap very large blocks so one employer cannot dominate the O(k²) pair count.
- Regression set: `data/processed/dedup_judged.json`, 7,335 pairs judged by the LLM (1,619 duplicates). Rerun `make dedup-eval` after any dedup change. Numbers:

| Matcher | Precision | Recall | Measured |
| --- | --- | --- | --- |
| fuzzy only | 96.6% | 22.5% | 2026-12-20, all pairs |
| fuzzy + model (live, threshold 0.579) | 97.4% | 83.9% | 2026-12-20, all pairs (includes training pairs) |
| fuzzy + model, held-out 25% | 97.4% | 82.2% | 2026-08-11 |

- The judge is reliable on seniority and brand variants and weakest on multi-country entities (`SII Group Germany` against `SII Group Belgium`), which is what the country guard covers.

### Merging two records of one posting

- Salary and its provenance travel as one unit. The employer's figure beats a portal estimate, and either beats an unlabelled, 'unknown' or 'legacy' one; ties keep the longer string.
- Search hits and sources are unioned as sets.
- Prefix-variant company names collapse ("CHECK24 Travel" to "CHECK24"), then the batch is deduplicated again. This matters across sources: Xing and LinkedIn use the short brand, Glassdoor the legal entity name.
- `resolve_db` folds an incoming posting into its matched DB row. Title, company, city, url and category stay the existing row's canonical values; other fields take the more complete value.

### Backfill of existing duplicates

- `resolve_db` only folds incoming rows into existing ones; it never compares existing rows with each other. Duplicates imported before the 2026-08-11 blocking fix need the one-off backfill: `make dedup-backfill` (plan, no writes), then `make dedup-backfill-apply`. Applied in August 2026 (plan of 2026-08-12): 241 clusters, 254 absorbed rows.
- Each cluster is one transaction: the survivor absorbs its duplicates and they go inactive together, or nothing in that cluster changes.
- Undo is manual. The plan file records which survivor took which rows, and the apply step prints `UPDATE jobs SET active=true WHERE id IN (<deactivate_ids from the plan>)`. There is no `dedup-backfill-undo` target, although a code comment names one. The undo does not revert the fields the survivor took over.
- `posted_date` is Drizzle `date()` in string mode: it wants `'YYYY-MM-DD'`, and a `Date` object makes the driver throw.
- A unique-key collision (23505 on `jobs_source_unique`) when writing the unioned source is retried without touching `source`. Real case: legacy rows seeded 2026-05-19 carry repeated values like `glassdoor+glassdoor` that normalize onto a clean sibling's key. The union is cosmetic; folding the duplicate is the point. The same pattern recurs wherever many names collapse onto one (job merges, the backfill, re-keying company descriptions): promote one row per canonical (`DISTINCT ON`) or catch 23505 and retry without the colliding field.

## 8.6 Salary provenance

See [ADR 0004](../adrs/0004-salary-provenance.md).

- `job_salaries` holds one pinned-down salary per job, because the raw `jobs.salary` string cannot tell a published range from a portal's guess. Kinds:
  - `employer`: shown.
  - `estimate`: kept for analysis, never shown.
  - `unknown`: the source gives no provenance, as on LinkedIn cards. Not shown.
  - `legacy`: imported before provenance existed (migration 0009). Shown until a fresh scrape pins the real kind.
- Detection per source: Xing via the Apollo cache (8.2). Glassdoor via `salarySource` (`EMPLOYER_PROVIDED`, or absent for an estimate). LinkedIn's guest card cannot tell, so its figures are `unknown`.
- Upsert: a fresh employer or estimate label always wins, which is what pins a legacy row down. `unknown` only replaces `unknown`, so an unlabelled re-import never hides a legacy or known salary.
- Display rule (`dashboard/server/utils/salary.ts`): only employer and legacy figures are shown. Legacy rows were all stored with period 'year', so an "annual" figure below 1k is really hourly or monthly pay, and the UI skips it, as it skips hourly figures, instead of rendering "0k".

## 8.7 Company identity

See [ADR 0002](../adrs/0002-company-identity-mapping-tables.md).

- `company_aliases` maps a scraped company string to its canonical brand (`source` 'llm', or 'exact' for trivial spelling and case variants). `company_kinds` says what kind of party the canonical name is: employer, staffing, jobboard or platform. Neither rewrites `jobs.company`.
- Grouping rules (chosen 2026-08-12, encoded in the prompt of `classifier/src/group-companies.ts`):
  - group at brand level, with subsidiaries and country arms folding into the parent;
  - keep independently listed companies separate (Siemens Healthineers);
  - never group distinct organisations that share a first word (TU München and TU Darmstadt; Deutsche Telekom and Deutsche Börse; each Fraunhofer institute);
  - do group the same organisation spelled differently, including encoding corruption.
- Candidates come from mechanical blocking and the model adjudicates. Blocks above a size limit are split, since they are almost always a generic first word ("deutsche", "technische"). Invisible formatting marks are deleted before punctuation becomes spaces, because soft hyphens would turn "RW­TH Aa­chen" into "rw th aa chen". The model must pick from the strings it was given, and any other name is dropped.
- Kinds: consultancies count as employers. Staffing agencies recruit for an undisclosed client. Job boards republish ads that exist elsewhere, and platforms post one remote engagement across many cities. A missing row means employer. Rows with `source='manual'` survive every re-run. Only companies with at least 2 active listings are classified.
- SQL (`dashboard/server/utils/companies.ts`): both tables are LEFT JOINed with COALESCE defaults, so an unclassified or ungrouped company still appears as scraped. They are JOINs rather than correlated subqueries because a subquery on `j.company` cannot sit beside `GROUP BY <canonical>`.
- Rankings group by canonical name and count only employers by default (`includeAgencies=1` shows the rest). `top-companies` is deliberately unlimited because the US filter runs in JS afterwards: 10 of about 21 US employers rank outside the top 400.
- `enrich-companies.ts` re-keys descriptions stored under a name that has become a variant. Its `DISTINCT ON` is load-bearing: several variants can map to one canonical, `company` is UNIQUE, and the longest description survives.
- MCP company lookup (`mcp-server/src/jobs_mcp/index.py`): a name that starts with the query as a whole word and clearly dominates wins ("BMW" resolves to "BMW AG" with 261 jobs over a one-job Swiss entity). The other candidates are reported back. The MCP server's in-memory index refreshes on a timer and keeps serving the last good index when a refresh fails.

## 8.8 LLM usage (DeepSeek)

Shared client: `classifier/src/deepseek.ts`. `analytics/` pins its model the same way. See [ADR 0003](../adrs/0003-pin-deepseek-model-and-disable-thinking.md).

- The model is pinned in one place (`DEEPSEEK_MODEL` overrides it without a rebuild), and one `GET /models` at startup turns a retired model into a clear error. If that check can't reach the API, the run proceeds and fails on the real call, which has retries.
- Thinking is off by default (`DEEPSEEK_THINKING=1` turns it on). On V4 models `max_tokens` is a budget shared with reasoning: a request that reasons past it returns HTTP 200 with `finish_reason=length` and an empty body. `enrich-companies.ts`'s 200-token budget only works with thinking off.
- Batch hardening, the same in every script:
  - the request sits inside the `try`, so one bad batch cannot kill the run;
  - a 4xx that is not rate limiting fails identically on every retry, so the batch is skipped and its jobs are picked up next run;
  - an empty 200 body is retried;
  - each batch writes in one transaction;
  - `discover-taxonomy.ts` clears and rewrites both taxonomy tables in one transaction;
  - IDs and names the model invents are dropped.
- `dotenv` is loaded in `deepseek.ts` as well as in each entry point, because ES imports evaluate before the importing module's body runs.
- `classify-jobs.ts` sends batches of about 20 jobs in JSON mode, with candidate sub-segments filtered by category.

## 8.9 Text handling pitfalls

- Never cut a JS string inside a UTF-16 surrogate pair. A lone surrogate becomes an invalid `\udXXX` escape in JSON, and DeepSeek rejects the whole request. This took categorize down for four runs (2026-08-03 to 08-05) over a single listing. Postgres rejects unpaired surrogates on write, so a cut point is the only place one can appear; both ends of a slice are trimmed.
- Scraped HTML carries soft hyphens and other invisible marks (8.7). Some titles carry HTML entities.
- Lowercasing can change a string's length (U+0130), so the MCP technology matcher checks word boundaries on the exact string the automaton scanned (`mcp-server/src/jobs_mcp/matcher.py`). Every alias, and each part of an "A / B" name, resolves to the technology (`techdict.py`).

## 8.10 Database access patterns

- BM25 search (`dashboard/server/api/jobs/index.get.ts`): the query expression must match the indexed expression in migration 0010 exactly. The index is named explicitly, because Drizzle sends prepared statements where pg_textsearch cannot infer it. `<@>` returns negative scores (lower is better, 0 is no match). Substring matches on title and company stay, so partial words ("Accent") still find rows.
- Drizzle's `sql` template expands a JS array as a record `(1,2,…)`, so `${arr}::int[]` fails. Our own integer primary keys are inlined as an array literal with `sql.raw`, which is safe only for values we generated.
- Counts that join through to `jobs` count `jobs.id` under `active = true`, so soft-deleted rows drop out. Outer LEFT JOINs keep zero-count rows (knowledge graph).
- Read-only database roles: `chat_ro` for Data Chat. The MCP role only gets a password where `MCP_RO_PASSWORD` is set (`db/src/configure-chat-role.ts`); without it the role cannot log in.

## 8.11 Authentication and sessions

Dashboard (`dashboard/server/utils/auth.ts`, `dashboard/auth.d.ts`):

- nuxt-auth-utils keeps the whole session encrypted in a cookie of about 4096 bytes, so the session `User` stays small. `NUXT_SESSION_PASSWORD` (at least 32 characters) is required outside dev. Sessions last one week.
- OAuth providers: GitHub, Google, LinkedIn (OpenID Connect) and X (OAuth 2.0 with PKCE). Each provider's app registers `<origin>/auth/<provider>` as its callback URL (`dashboard/server/routes/auth/`). X returns no email, so identity is anchored on the provider account id and `users.email` is nullable. X also omits the avatar unless it is requested via `user.fields`.
- Login matching runs in one transaction, so a half-linked account is never stored. Order: existing (provider, account id) link, then an existing user with the same email (links the new provider), then a new user. The profile snapshot refreshes on every login but never overwrites a known value with a null.
- Passkeys (WebAuthn): the challenge is held in Nitro storage under an opaque `attemptId` and consumed exactly once. The passkey `userName` is treated as an email, so the same account can also log in through OAuth. One authenticator cannot be enrolled twice for one account. The signature counter is bumped on each assertion to detect cloned authenticators.

MCP server (`mcp-server/src/jobs_mcp/oauth.py`):

- The owner token is compared against every stored hash, so timing does not reveal which one matched.
- Authorization codes are single-use.
- Refresh tokens rotate. The retired token is kept to detect replay, and a replay revokes the whole token family.
- The oldest client registrations that never obtained a token are dropped, under a global cap.

## 8.12 Dashboard UI

- Knowledge graph (`dashboard/app/components/graph/KnowledgeGraph.vue`), "The Mechanism": a precision-instrument diagram in 2D SVG.
  - Layout: 13 cohort discs orbit a world ring like the gears of an astronomical clock. Sub-segments are satellites of their cohort, and tools cluster at the centre. Every arc bends through the centre, so the graph reads like a polar plot. Layout is deterministic: categories sorted alphabetically get fixed angular slots.
  - States: idle, hover and focus (a clicked cohort blooms while the rest recedes).
  - Colour: black, white and grey only, with the warm-red accent reserved for the active focal point.
  - SVG has no z-index, so the focused cohort is rendered last.
- Fullscreen (`dashboard/app/pages/dashboard.vue`): the tooltip teleport target lives inside the viewport panel. Teleporting to `body` would put it outside the fullscreen subtree, which the OS hides. Teleport is enabled only after the client mounts, because the target does not exist in the SSR pass.
- City panel (`dashboard/app/components/map/CityStats.vue`): every selection mounts its own request and job cursor. It never reuses another city's data, even while a slower response is still in flight.
- Germany map (`app/components/map/GermanyMap.vue`): a local equirectangular projection corrected for longitude at 51° north, one shared transform for ground and pins, and labels pushed out of neighbouring markers' way. City stats exclude non-geographic values and map metro regions to their parent city (`stats/by-city.get.ts`).
- The experience-level panel hides itself when scrapes ran without detail pages (no `job_level`) and returns once they do.
- Growth tab (`dashboard/server/api/stats/growth.get.ts`) shows two different signals:
  - posting activity: jobs per `posted_date`, gap-filled, about the last 90 days;
  - intake: rows per `first_seen_at` date, shown as a cumulative line. It is lumpy, but it is the honest "our dataset grows" curve.
  - `posted_date` coverage on 2026-12-20: LinkedIn 99.8%, Xing 93%, Glassdoor 0% (Glassdoor only exposes a relative age).
- Overview (`stats/overview.get.ts`): `newToday` is `first_seen_at::date = current_date` (UTC). `updatedToday` is seen again today but not new. `lastScrapeAt` is `max(last_seen_at)`. The recent feed lists jobs with `posted_date` in the last 3 days.

## 8.13 CV editor document model

Files: `dashboard/server/utils/cv-editor.ts`, `cv-builder.ts`, `app/utils/tiptap-slot.ts`.

- Text blocks form a library of TipTap fragments. A template is a TipTap document whose fixed chrome holds `textBlockSlot` placeholders. Slots are atoms: they can be selected, dragged and deleted, but not edited inline, and they may sit inside table cells.
- A CV maps slot names to ordered block placements. `contentOverride` changes one placement ("tweak just for this CV") without forking the block.
- Materialization replaces each slot with its blocks (a 'bullets' slot wraps them in one bullet list) and drops unfilled slots. `content` holds that materialized document, which preview and every exporter read. Export re-materializes, so block edits made after the last save still arrive. Switching templates carries assignments over by slot name.
- Built-in templates live in server code and custom ones in the database; the API merges them, and text ids keep `cv_documents.template_id` valid for both. A custom template's theme is a jsonb patch over the built-in base for its layout.
- Tags are trimmed, deduplicated case-insensitively and capped, and keep their original casing for display.
- The block library filters by search and tag chips, then ranks blocks whose tags overlap the target role's tags first, with ties broken by most recently updated. Editing a block re-saves the assignments that use it, so those CVs are re-materialized.
- A new CV defaults to the newest custom template, since custom templates are the ones with slots. Switching templates adopts the new template's page setup unless the request pins its own.
- The page used to be called the CV Builder, and its old route still redirects. Access sits behind the `NUXT_CV_BUILDER_ADMIN_ONLY` rollout switch. Uploaded files live in private `.data/` storage that is never served statically.

## 8.14 Waitlist and mail

- `POST /api/waitlist` appends one JSON line per signup to `.data/waitlist.jsonl`, which needs no schema migration for a lead list. That record is the source of truth.
- The notification mail is best effort: errors are logged and swallowed. Without an SMTP host (`NUXT_SMTP_*`) sending is skipped, so local dev needs no mail server.

## 8.15 Runtime switches

| Variable | Effect |
| --- | --- |
| `DEEPSEEK_MODEL` | Override the pinned DeepSeek model. |
| `DEEPSEEK_THINKING=1` | Turn V4 thinking on for a run. |
| `CATEGORIZE_REJECT=0` | Categorize writes categories only and deactivates nothing. |
| `RANK_ALL_TIME=1` | Enrichment ranks companies by all listings, not only active ones. |
| `INCLUDE_NON_EMPLOYERS=1` | Enrichment keeps staffing agencies, job boards and platforms. |
| `FORCE=1` | Enrichment re-fetches every description. |
| `GLASSDOOR_PROXY_URL` | Residential proxy for Glassdoor (required in practice). |
| `PRUNE_FILE` | Which pruner output `prune-jobs.ts` applies. |
| `MCP_RO_PASSWORD` | Gives the MCP read-only role a password; unset means it cannot log in. |
| `NUXT_SESSION_PASSWORD` | Session cookie key, at least 32 characters, required outside dev. |
| `NUXT_OAUTH_<PROVIDER>_CLIENT_ID` / `_CLIENT_SECRET` | OAuth credentials, bound at runtime. The keys are declared empty in `nuxt.config.ts` so the env override works in the built server. |
| `NUXT_CV_BUILDER_ADMIN_ONLY=false` | Opens the CV editor to every logged-in user. |
| `NUXT_SMTP_*`, `NUXT_WAITLIST_NOTIFY_TO` | Mail transport and recipient for waitlist notifications. |
