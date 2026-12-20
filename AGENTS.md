# AGENTS.md

Instructions for AI agents working in this repository. The conventions come from [ai-starter](https://github.com/heyjan/ai-starter); existing code is being migrated to them step by step (see "Migration status").

## Git workflow

- Always create a new branch for changes. Never commit directly to `main`. The pre-commit hook blocks commits on `main` and `master`.
- After a branch is merged, delete it.
- When a run loops, stalls, or fails repeatedly, follow `.agents/skills/agent-introspection-debugging/SKILL.md` instead of retrying blindly.

## Tooling (mandatory)

- Node: use `pnpm` only. Never use npm, yarn, or bun, and never commit their lockfiles. Commit the root `pnpm-lock.yaml`.
- Dependency age: `minimumReleaseAge` in `pnpm-workspace.yaml` (3 days) blocks freshly published versions. pnpm does not read this from `.npmrc`. Keep `minimumReleaseAge` in `renovate.json` in step. Exceptions go in `minimumReleaseAgeExclude` as exact versions and are removed once they mature.
- JavaScript/TypeScript linting: use `oxlint` only (root dev dependency, run `pnpm exec oxlint <package>`). Do not add ESLint or Biome. Rules live in the root `.oxlintrc.json`.
- TypeScript type checking: every package's `tsconfig.json` must extend `../tsconfig.base.json` (strict; `dashboard/` extends both `./.nuxt/tsconfig.json` and `../tsconfig.base.json`). Run `pnpm exec oxlint --type-aware --type-check <package>`. For `.vue` files also run `vue-tsc --noEmit` in `dashboard/`.
- Python: use `uv` only (`uv add`, `uv add --dev`, `uv run`, `uv sync`), inside the package directory (`scrapers/`, `analytics/`, `mcp-server/`). Never use pip, poetry, pdm, pipenv, or `requirements.txt`. Commit each package's `uv.lock`.
- Python linting and formatting: use `ruff` only (`uv add --dev ruff`, run `uv run ruff check` and `uv run ruff format`). Do not add black, flake8, isort, or pylint. Rules live in the root `ruff.toml`, including required type annotations (`ANN`).
- Python type checking: use `ty` only (`uv add --dev ty`, run `uv run ty check --error-on-warning`). Do not add mypy or pyright.
- Dead code: `knip` for JS/TS (root dev dependency, config in `knip.json` with one entry per workspace) and `vulture` for Python (`uv add --dev vulture`, min confidence 60). Delete unused files, exports, dependencies, functions, and classes instead of suppressing them. The only allowed exceptions: tools that hook scripts call go in `knip.json` `ignoreDependencies` / `ignoreBinaries`; entry points (scripts the Makefile runs, framework entry points) go in that workspace's `entry` in `knip.json` or in `[tool.vulture]` in the package's `pyproject.toml`. No vulture whitelist files.
- Do not disable lint rules, add ignore comments, or loosen configs to make a check pass. Fix the code.
- Source files are capped at 900 counted lines (blank lines and comments excluded). Include `.vue`. Exclude `tests/`. Split the file; never disable `max-lines`.
- The pre-commit hook (`git-hooks/pre-commit`) enforces all of the above. Install the tools with `mise install` (see `mise.toml`) and enable the hook once per clone with `git config core.hooksPath git-hooks`. Never bypass it with `--no-verify`. Husky is gone; do not re-add it.

## Migration status

- `scripts/pre-commit/conformance.json` lists, per check, the packages where the hook already enforces it. Checks for packages not listed are reported as "not enforced yet" and skipped.
- New and changed code must follow every rule above anyway. The list only records what has been verified.
- A migration step adds a package to a list in the same PR that makes it pass. Never remove a package from a list to get a commit through.
- The plan, baseline, and order of steps live in `docs/ai-starter-migration.md`.

## Security

- Never leave credentials, API keys, or secrets in source files.
- Never commit or push `.env` files.
- Never read `.env` files.
- For auth, input, secrets, APIs, and sensitive features, follow `.agents/skills/security-audit/SKILL.md`.

## Comments

- Do not add comments in source code (including JSDoc and inline narration).
- Names, structure, and tests must make intent obvious. Knowledge that code cannot carry (why, external constraints, incidents) goes into `docs/` (Arc42 or an ADR), not into a comment.
- Allowed: shebang lines and required license or legal headers.
- Docstrings that a framework reads at runtime stay: MCP tool descriptions in `mcp-server/`, Pydantic AI tool descriptions in `analytics/`, and FastAPI route and Pydantic model docstrings (they become OpenAPI descriptions). `strip-comments.mjs` never touches docstrings.
- Remove existing comments with `node scripts/pre-commit/strip-comments.mjs [--report <file.md>] [--write] <path>` (dry run without `--write`). It refuses any file whose syntax tree would change.
- For naming, readability, immutability, and code-quality review, follow `.agents/skills/coding-standards/SKILL.md`.
- For REST contracts (resources, status codes, pagination, versioning), follow `.agents/skills/api-design/SKILL.md`.

## Documentation Rules (Docs-as-Code)

- For PRD, Arc42, and ADRs, follow `docs/AGENTS.md`.
- To turn a feature or PRD discussion into those files, interview with `.agents/skills/product-capability/SKILL.md`. Do not invent answers.
- `docs/` is committed. Private notes go in `docs_private/`, which is git-ignored; never move them into `docs/`.
- ALWAYS add YAML Frontmatter to any Markdown file created or updated in `docs/`. The pre-commit hook rejects staged `docs/**/*.md` files with missing fields or values outside the lists below.
- Required fields for Frontmatter:

```yaml
---
title: "Clear Title"
type: "architecture-concept | adr | prd | guide"
status: "draft | active | deprecated"
tags: ["tag1", "tag2"]
created: "YYYY-MM-DD"
---
```

## Repo layout

This is a pnpm-workspace monorepo plus three uv-managed Python packages and a Postgres image:

| Path           | What                                                                                            |
|----------------|--------------------------------------------------------------------------------------------------|
| `db/`          | Drizzle schema + Postgres client (`@ai-job-classifier/db`). Owns migrations + the bootstrap seed.|
| `dashboard/`   | Nuxt 4 + Tailwind 4 + Three.js UI. Imports schema/client from `@ai-job-classifier/db`.           |
| `classifier/`  | TS pipeline service: DeepSeek-backed `discover-taxonomy`, `enrich-companies`, and batched `classify-jobs`. |
| `analytics/`   | Python 3.14 FastAPI + Pydantic AI service for authenticated, read-only Data Chat.                 |
| `mcp-server/`  | Python MCP server (read-only, OAuth 2.1 + owner token) at mcp.ai-verticals.dev: jobs, companies, AI/tech stacks. See its README. |
| `scrapers/`    | Python (uv) LinkedIn + Glassdoor scrapers, merge, clean.                                         |
| `data/seed/`   | `jobs.db` — committed SQLite snapshot, the source of truth for bootstrapping a fresh Postgres.   |
| `data/raw/`    | Local scraper outputs (gitignored).                                                              |
| `data/processed/` | Local merge/clean outputs + `merged-latest.json` symlink consumed by `make import`.           |

## Tech stack

- **Database**: Postgres 17 (Drizzle ORM, `postgres` driver). The legacy sql.js / SQLite layer is gone — Postgres is the runtime DB; `data/seed/jobs.db` exists only as a bootstrap artifact.
- **Frontend**: Best practices for **Nuxt 4**, **Tailwind 4**, and **Three.js**. Always use the latest stable versions of all dependencies that have passed the 3-day release-age gate.
- **AI**:
  - DeepSeek (`openai` SDK against `https://api.deepseek.com`) for the batched taxonomy/classifier/enrichment scripts.
  - Pydantic AI analytics service owns the interactive Data Chat agent and its read-only SQL tool. Per-job agent loops are not how we classify in bulk.

## Audit columns

Every mutable table has `created_at` + `updated_at` (DEFAULT now(), `updated_at` maintained by a trigger that fires only when content actually changes). The `jobs` table additionally has `first_seen_at` and `last_seen_at` so we can answer "new jobs today" and "jobs that disappeared from the latest scrape" without bookkeeping.

`(source, source_id)` is a UNIQUE index on `jobs`; daily upserts use `ON CONFLICT (source, source_id) DO UPDATE` with `last_seen_at = now()` to make re-scrapes idempotent.

## Running things

- `make up` — start postgres + seed + analytics + dashboard.
- `make daily` — full daily cycle: scrape → merge → clean → import → classify.
- Per-step targets exist for everything (`make scrape-linkedin ARGS="--pages 10"`, `make discover`, `make psql`, etc.).
