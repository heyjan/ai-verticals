CREATE TABLE "company_aliases" (
	"id" serial PRIMARY KEY NOT NULL,
	"variant" text NOT NULL,
	"canonical" text NOT NULL,
	"source" text DEFAULT 'llm' NOT NULL,
	"confidence" text,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "company_aliases_variant_unique" UNIQUE("variant")
);
--> statement-breakpoint
CREATE INDEX "company_aliases_canonical_idx" ON "company_aliases" USING btree ("canonical");
