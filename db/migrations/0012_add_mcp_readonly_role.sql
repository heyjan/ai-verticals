-- Read-only login role for the MCP server (mcp-server/). Separate from chat_ro so each consumer can
-- be rotated or revoked on its own. Sees job data and company enrichment only: no dashboard auth
-- tables (users, oauth_accounts, webauthn_credentials) and no CV builder tables.
-- Idempotent, so it can be applied by hand before the seed image is rebuilt.
DO $$
BEGIN
	IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mcp_ro') THEN
		CREATE ROLE mcp_ro LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
	END IF;
END
$$;
--> statement-breakpoint
ALTER ROLE mcp_ro CONNECTION LIMIT 8;
--> statement-breakpoint
ALTER ROLE mcp_ro SET default_transaction_read_only = true;
--> statement-breakpoint
ALTER ROLE mcp_ro SET statement_timeout = '60s';
--> statement-breakpoint
ALTER ROLE mcp_ro SET idle_in_transaction_session_timeout = '30s';
--> statement-breakpoint
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM mcp_ro;
--> statement-breakpoint
GRANT USAGE ON SCHEMA public TO mcp_ro;
--> statement-breakpoint
GRANT SELECT ON TABLE
	jobs,
	subcategories,
	tools,
	job_subcategories,
	job_tools,
	job_salaries,
	job_search_hits,
	company_descriptions,
	company_aliases,
	company_kinds
TO mcp_ro;
