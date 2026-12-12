CREATE TABLE "job_salaries" (
	"job_id" integer PRIMARY KEY NOT NULL,
	"kind" text NOT NULL,
	"origin" text NOT NULL,
	"min_amount" integer,
	"max_amount" integer,
	"median_amount" integer,
	"currency" text DEFAULT 'EUR' NOT NULL,
	"period" text DEFAULT 'year' NOT NULL,
	"raw" text DEFAULT '' NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "job_salaries_job_id_jobs_id_fk" FOREIGN KEY ("job_id") REFERENCES "jobs"("id") ON DELETE cascade,
	CONSTRAINT "job_salaries_kind_check" CHECK ("kind" IN ('employer', 'estimate', 'unknown', 'legacy'))
);
--> statement-breakpoint
CREATE INDEX "job_salaries_kind_idx" ON "job_salaries" USING btree ("kind");
--> statement-breakpoint
CREATE TRIGGER job_salaries_set_updated_at
	BEFORE UPDATE ON job_salaries
	FOR EACH ROW
	WHEN (OLD.* IS DISTINCT FROM NEW.*)
	EXECUTE FUNCTION set_updated_at();
--> statement-breakpoint
-- Backfill: every salary already on a job becomes a 'legacy' row. Before this
-- table existed nobody recorded whether a salary was employer-stated or a
-- portal estimate, so legacy rows stay visible (product decision) until a
-- fresh scrape pins down their real kind.
--
-- Two raw formats exist:
--   Glassdoor  "52000.0-71000.0 EUR (annual|monthly|hourly)"
--   Xing       "60.000 €–80.000 €" or a single "60.000 €" (German thousands
--              dots; some rows carry mojibake bytes around the € sign, which
--              the digits-only strip ignores).
INSERT INTO "job_salaries" ("job_id", "kind", "origin", "min_amount", "max_amount", "currency", "period", "raw")
SELECT
	j.id,
	'legacy',
	'legacy',
	CASE WHEN g.m IS NOT NULL THEN round(g.m[1]::numeric)::int
	     ELSE nullif(regexp_replace(split_part(j.salary, '–', 1), '\D', '', 'g'), '')::int END,
	CASE WHEN g.m IS NOT NULL THEN round(g.m[2]::numeric)::int
	     ELSE nullif(regexp_replace(coalesce(nullif(split_part(j.salary, '–', 2), ''), j.salary), '\D', '', 'g'), '')::int END,
	coalesce(g.m[3], 'EUR'),
	CASE g.m[4] WHEN 'annual' THEN 'year' WHEN 'monthly' THEN 'month' WHEN 'hourly' THEN 'hour' ELSE 'year' END,
	j.salary
FROM "jobs" j
LEFT JOIN LATERAL (
	SELECT regexp_match(j.salary, '^([\d.]+)-([\d.]+) ([A-Z]{3}) \((\w+)\)$') AS m
) g ON true
WHERE j.salary <> '';
