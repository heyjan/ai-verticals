CREATE TABLE "company_kinds" (
	"id" serial PRIMARY KEY NOT NULL,
	"company" text NOT NULL,
	"kind" text NOT NULL,
	"reason" text,
	"confidence" text,
	"source" text DEFAULT 'llm' NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "company_kinds_company_unique" UNIQUE("company")
);
--> statement-breakpoint
CREATE INDEX "company_kinds_kind_idx" ON "company_kinds" USING btree ("kind");
