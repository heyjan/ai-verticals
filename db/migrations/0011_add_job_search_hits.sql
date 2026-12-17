-- Which scraper searches (keyword x city) found each job. Filled by the
-- importer from the scrape's `search_hits`; one row per (job, source, keyword,
-- city), refreshed on every run that finds it again. Used to judge which
-- search keywords bring in jobs nothing else finds, and which only add noise.
CREATE TABLE IF NOT EXISTS "job_search_hits" (
	"job_id" integer NOT NULL,
	"source" text NOT NULL,
	"keyword" text NOT NULL,
	"city" text NOT NULL,
	"times_seen" integer DEFAULT 1 NOT NULL,
	"first_seen_at" timestamp with time zone DEFAULT now() NOT NULL,
	"last_seen_at" timestamp with time zone DEFAULT now() NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "job_search_hits_pk" PRIMARY KEY ("job_id", "source", "keyword", "city"),
	CONSTRAINT "job_search_hits_job_id_jobs_id_fk" FOREIGN KEY ("job_id") REFERENCES "jobs"("id") ON DELETE cascade
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS "job_search_hits_keyword_idx" ON "job_search_hits" USING btree ("source", "keyword");
--> statement-breakpoint
CREATE TRIGGER job_search_hits_set_updated_at
	BEFORE UPDATE ON job_search_hits
	FOR EACH ROW
	WHEN (OLD.* IS DISTINCT FROM NEW.*)
	EXECUTE FUNCTION set_updated_at();
