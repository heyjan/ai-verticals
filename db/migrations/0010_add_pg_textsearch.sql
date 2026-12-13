-- BM25 ranked full-text search over job listings via pg_textsearch
-- (https://github.com/timescale/pg_textsearch). Requires the custom postgres
-- image (db/postgres/Dockerfile) with shared_preload_libraries=pg_textsearch.
CREATE EXTENSION IF NOT EXISTS pg_textsearch;
--> statement-breakpoint
-- One expression index over the searchable text. Queries must repeat this exact
-- expression and name the index via to_bm25query(q, 'jobs_search_bm25_idx'):
-- drizzle sends prepared statements, where the implicit form isn't resolved.
-- 'english' stemming: most AI job titles are English ("engineers" ~ "engineer").
CREATE INDEX IF NOT EXISTS "jobs_search_bm25_idx" ON "jobs"
	USING bm25 (("title" || ' ' || "company" || ' ' || "description"))
	WITH (text_config = 'english');
