---
title: "Migrating ai-verticals to the ai-starter conventions"
type: "guide"
status: "active"
tags: ["migration", "tooling", "ai-starter", "pre-commit"]
created: "2026-12-20"
---

# Migrating ai-verticals to the ai-starter conventions

ai-verticals adopted the [ai-starter](https://github.com/heyjan/ai-starter) conventions (root `AGENTS.md`). The existing code does not meet them yet. This guide lists the work, one reviewable step at a time.

## How progress is tracked

`scripts/pre-commit/conformance.json` names, per check, the packages the pre-commit hook (and CI) enforces it for. A package that is not listed is reported as "not enforced yet" and skipped.

Rules for every step:

1. One step per branch and PR, cut from `main`.
2. The PR that makes a package pass a check also adds the package to that check's list. CI then holds the line.
3. Never remove a package from a list to get a commit through.
4. Done means every list contains every package (and `pnpm-audit-prod` is `true`). Then delete `conformance.json` and the gating code, so that every check runs everywhere as in ai-starter.

Packages: `scripts/pre-commit` (root tooling), `db`, `classifier`, `dashboard`, `scrapers`, `analytics`, `mcp-server`.

## Baseline (2026-12-20, `main` at d207f9f)

Measured with the starter configs before any fixes. Numbers will drift. Rerun the check for the package you are working on.

| Check | db | classifier | dashboard | scrapers | analytics | mcp-server |
| --- | --- | --- | --- | --- | --- | --- |
| no-comments (comments / files) | 138 / 4 | 87 / 8 | 306 / 44 | 335 / 23 | 3 / 1 | 46 / 6 |
| line-cap (files over 900) | 0 | 0 | 5 | 0 | 0 | 0 |
| oxlint (without type-aware rules) | 37 | 117 | 450 | n/a | n/a | n/a |
| typecheck | not measured | not measured | not measured | n/a | n/a | n/a |
| knip | 1 file (entry point) | 4 files + 1 export (entry points) | needs `nuxt prepare` first | n/a | n/a | n/a |
| ruff check | n/a | n/a | n/a | 210 | 10 | 31 |
| ruff format (files) | n/a | n/a | n/a | 25 | 1 | 8 |
| ty | n/a | n/a | n/a | 54 | 9 | 14 |
| vulture | n/a | n/a | n/a | ~2 | ~2 | ~25 |

Already enforced: `scripts/pre-commit` for all checks; line-cap for every package except `dashboard`. Repo-wide checks that pass and are always on: branch guard, docs frontmatter, forbidden lockfiles and linter configs, `uv lock --check`.

`pnpm audit --prod --audit-level=high`: 21 high advisories, all in `tar` < 8.0.2 via `dashboard > nuxt > nitropack > @vercel/nft > @mapbox/node-pre-gyp`.

## Step 1: clear the audit (`fix/tar-advisories`)

- `@mapbox/node-pre-gyp@2.0.3` (latest) still depends on `tar@^7.4.0`, so there is no upstream fix. Try the override `"@mapbox/node-pre-gyp>tar": "^8.0.5"` in `pnpm-workspace.yaml`.
- Verify `pnpm --dir dashboard exec nuxt build` and the dashboard Docker image (`@vercel/nft` traces with it at build time).
- Set `"pnpm-audit-prod": true`.

## Step 2: harvest, then strip comments (one package per PR)

Harvest status: done on 2026-12-20 for everything on `main` (all packages). The knowledge is in `docs/arc42/06_runtime_view.md`, `08_crosscutting_concepts.md`, `11_risks_and_technical_debt.md` and ADRs 0001 to 0004. The raw per-package reports are in `docs_private/comment-harvest/` (local only). Still to harvest: the uncommitted dedup rebuild in `scrapers/src/scrapers/dedup/`. Per package, sub-steps 1 and 2 below are therefore only a final check that nothing new has appeared since.

Many comments hold knowledge the code cannot carry. Examples: why CloakBrowser identities must rotate by seed only (Cloudflare UA and Client Hints mismatch), why `turnstile.reset()` breaks the challenge, why the Glassdoor proxy is mandatory. Move that knowledge first, then delete.

1. `node scripts/pre-commit/strip-comments.mjs --report docs_private/comments-<package>.md <package>` writes every comment that would go, with file and line.
2. Move what is worth keeping into `docs/`: constraints and conventions into Arc42 §8, risks into §11, decisions into an ADR. Use `.agents/skills/product-capability/SKILL.md` where intent is unclear. Do not invent answers.
3. `node scripts/pre-commit/strip-comments.mjs --write <package>`. The script compares syntax trees before and after (oxc for JS/TS, the Vue compiler for templates, Python `ast`) and leaves any file it cannot prove unchanged.
4. Verify: package tests, `tsc`, `nuxt build` as relevant. A trial run over the whole repo (922 comments in 87 files) passed tsc for `db` and `classifier`, the analytics/mcp-server/scrapers test suites, and `nuxt build`.
5. Add the package to `no-comments`.

Suggested order: `analytics`, `mcp-server`, `db`, `classifier`, `dashboard`, then `scrapers` after the dedup rebuild has landed (it touches `scrapers/src/scrapers/dedup/`).

Not touched by the script, review by hand:

- Directive comments (`# noqa`, `# type: ignore`, `eslint-disable`, `@ts-expect-error`, …) are kept and listed by the dry run. Today there are 8, all `# type: ignore`: 5 in `analytics/tests/`, 3 in `mcp-server/src/jobs_mcp/server.py`. They go away in the type-checking step by fixing the types. Shebangs (22 in `scrapers/`) are allowed and stay.
- Docstrings (the script never removes them). Keep the ones frameworks read at runtime: MCP tool descriptions (`@server.tool` in `mcp-server/`), the Pydantic AI `sql` tool in `analytics/`, and FastAPI route and Pydantic model docstrings, which become OpenAPI descriptions. Convert the rest into names, tests, or docs.
- CSS, shell, Makefile, Dockerfile, and YAML comments are out of scope.

## Step 3: Python packages (one PR per package)

Per package, inside its directory:

1. `uv add --dev ruff ty vulture`. For `analytics/` and `mcp-server/`, move the existing `[project.optional-dependencies] dev` into the same `[dependency-groups] dev`. Docker builds run `uv sync --frozen --no-dev` and keep excluding it.
2. `uv run ruff format` in its own commit (pure reformatting keeps review small), then `uv run ruff check --fix`, then fix the rest by hand.
3. `uv run ty check --error-on-warning`. Fix the types; no ignore comments.
4. `uv run vulture --min-confidence 60 $(git ls-files '*.py')`. Framework entry points go in `[tool.vulture]` in `pyproject.toml`.
5. Add the package to `ruff`, `ruff-format`, `ty`, and `vulture`.

## Step 4: Node packages (`db`, `classifier`, then `dashboard`)

1. oxlint: `pnpm exec oxlint --fix <package>` fixes `curly` (341 of 604). Most of the rest is `no-explicit-any` (100) and `no-console` (85, mostly CLI progress output: write to `process.stdout` instead). Add the package to `oxlint`.
2. typecheck: make `tsconfig.json` extend `../tsconfig.base.json` (dashboard: `"extends": ["./.nuxt/tsconfig.json", "../tsconfig.base.json"]`), then fix the new errors (`noUncheckedIndexedAccess`, `noUnusedLocals`, …). Dashboard: add `vue-tsc`, and run `nuxt prepare` before the checks in the hook and CI. Add the package to `typecheck`.
3. knip: declare the Makefile's `tsx` entry points per workspace in `knip.json` (`classifier/src/*.ts`, `db/src/prune-jobs.ts`, `db/src/merge-duplicates.ts`, the seed and import entry points). Dashboard needs `.nuxt/` for auto-imports. Then delete what is really unused. Add the package to `knip`.
4. dashboard line cap: split `app/pages/template-editor.vue` (1472), `server/utils/cv-builder.ts` (1198), `app/pages/index.vue` (1124), `app/pages/cv-editor.vue` (1027), `app/components/graph/KnowledgeGraph.vue` (1018). Add `dashboard` to `line-cap`.

## Step 5: repo hygiene

- Dockerfiles (`analytics/`, `mcp-server/`, `scrapers/`) bootstrap uv with pip. Replace that with `COPY --from=ghcr.io/astral-sh/uv:<version>@sha256:<digest> /uv /uvx /bin/`.
- `scripts/scrape_status.py` runs on the host's `python3`, outside every uv package, so no Python check covers it. Move it into `scrapers/` and call it with `uv run`.
- Docs-as-code: interview with `.agents/skills/product-capability/SKILL.md` to write the PRD, `docs/arc42/` (start with `index.md`, §5 building blocks from the AGENTS.md layout table, §7 deployment on Hetzner behind Traefik) and ADRs for decisions already taken (Postgres as the runtime DB, DeepSeek batch classification, git-hooks instead of Husky).
- Evals: the classifier and Data Chat call LLMs, so add a golden dataset of 20 to 50 curated examples to CI (`docs/AGENTS.md`, "CI and evals").

## Step 6: finish

When every check lists every package, delete `scripts/pre-commit/conformance.json`, `partitionPackages`, and the "not enforced yet" paths. Set this guide's `status` to `deprecated`.
