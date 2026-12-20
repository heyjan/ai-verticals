# ai-verticals MCP server

Read-only MCP server over the job database, live at **`https://mcp.ai-verticals.dev/mcp`**
(Streamable HTTP, stateless, JSON responses). Its main use is finding the AI and tech stack of the
companies we scraped.

## Tools

| Tool | What it answers |
|---|---|
| `dataset_overview` | Size, freshness, sources, categories, detection coverage. |
| `company_tech_stack` | One company's AI stack and tech stack from all its ads: each technology with job count, share and example jobs. |
| `find_companies_by_tech` | Which companies mention LangGraph + Azure OpenAI (`all`/`any`, same job, city, job category). |
| `tech_landscape` | Adoption across the market: jobs and companies per technology or category (e.g. which LLM provider). |
| `search_companies` | Companies by name, technology or city, with counts and their top AI tech. |
| `search_jobs` | Listings by BM25 query, company, technologies, city, category, remote, recency. |
| `get_job` | Full ad, detected technologies with evidence snippets, salary, company context. |
| `list_technologies` | The detection dictionary, with the search terms behind each entry. |
| `run_sql` | Escape hatch: one read-only SELECT (role `mcp_ro`), 20 s timeout, capped rows. |

**How detection works.** A curated dictionary of about 220 technologies in 21 categories
(`src/jobs_mcp/techdict.py`) is matched against every job's title and description. Matching is
literal, uses Aho-Corasick and requires word boundaries. The server holds the results in memory:
39k jobs take about 12 s to scan at startup. After that, every 10 minutes it re-scans only rows
whose `updated_at` changed. Names that aren't in the dictionary fall back to a literal regex search
in Postgres.

## Auth

Both ways use the **owner token**: 256 bits, prefixed `avj_`. The server stores only its SHA-256,
in `MCP_OWNER_TOKEN_SHA256` in the root `.env`. The plaintext is kept outside the repo at
`~/.config/ai-verticals-mcp/owner-token` (mode 0600).

- **OAuth 2.1** (claude.ai connectors, Claude Code, any client that supports MCP auth): the server
  is its own authorization server, with dynamic client registration, PKCE, 1 h access tokens and
  rotating 30-day refresh tokens. At the authorize step a page asks for the owner token once.
- **Bearer**: send `Authorization: Bearer <owner token>` directly (scripts, clients without OAuth).

Hardening: redirect URIs are limited to the claude.ai/claude.com callbacks and loopback (add more
with `MCP_REDIRECT_ALLOWLIST`). Codes and tokens are stored hashed in SQLite (volume
`mcp-state`). If a rotated refresh token is presented again, its whole token family is revoked.
Login failures are rate limited per IP and globally. The DB role sees job and company tables only,
never the users, OAuth or CV tables. The container is read-only, runs as non-root and drops all
capabilities.

## Connect

claude.ai: Settings → Connectors → *Add custom connector* → URL `https://mcp.ai-verticals.dev/mcp`
→ Connect → paste the owner token on the page that opens.

Claude Code:

```bash
# OAuth (a browser opens on first use; run /mcp in Claude Code to authenticate)
claude mcp add --transport http ai-verticals https://mcp.ai-verticals.dev/mcp
# or the owner token as a static header
claude mcp add --transport http ai-verticals https://mcp.ai-verticals.dev/mcp \
  --header "Authorization: Bearer $(cat ~/.config/ai-verticals-mcp/owner-token)"
```

## Operate

```bash
make mcp-up          # build + (re)start (compose profile "mcp", not part of `make up`)
make mcp-logs
make mcp-token       # new owner token + hash → put the hash in .env (comma-separate to keep the old one), mcp-up
make mcp-revoke-all  # invalidate every OAuth token the server issued (clients must re-authorize)
```

Rotating the owner token does not end existing OAuth sessions. Run `make mcp-revoke-all` as well.

The DB role comes from migration `0012_add_mcp_readonly_role.sql`. The seed/migrate step sets its
password from `MCP_RO_PASSWORD` when that variable is present.

## Develop

```bash
docker run --rm -v "$PWD":/w -w /w python:3.14-slim sh -c \
  'pip install -q uv==0.13.5 && uv sync --frozen --extra dev && .venv/bin/pytest -q'
```
