import { existsSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { eq, sql } from 'drizzle-orm'

import { db, pg } from '../client.ts'
import { jobSalaries, jobSearchHits, jobs, SALARY_KINDS, type SalaryKind } from '../schema.ts'

const JSON_PATH = process.env.IMPORT_FILE ?? '/app/data/processed/merged-latest.json'
const BATCH = 500

interface RawJob {
  source?: string
  source_id?: string
  title?: string
  company?: string
  location?: string
  city?: string
  description?: string
  salary?: string
  salary_info?: SalaryInfo | null
  job_level?: string
  posted_ago?: string
  date_posted?: string
  contract_type?: string
  sector?: string
  url?: string
  category?: string
  search_hits?: SearchHit[]
}

// One scraper search that returned the job (see scrapers/linkedin_cities).
interface SearchHit {
  source?: string
  keyword?: string
  city?: string
}

// Structured salary attached by the scrapers (see scrapers/merge.py). Only
// Xing and Glassdoor say whether a figure is the employer's or an estimate.
interface SalaryInfo {
  kind?: string
  origin?: string
  min?: number | null
  max?: number | null
  median?: number | null
  currency?: string | null
  period?: string | null
}

// A directive (from scrapers.resolve_db) to fold a new posting into an
// existing DB row identified by primary key — instead of inserting a
// duplicate. Carries the already-merged enrichment fields.
interface MergeDirective {
  id: number
  source: string
  description?: string
  salary?: string
  salary_info?: SalaryInfo | null
  job_level?: string
  posted_ago?: string
  date_posted?: string
  contract_type?: string
  sector?: string
  location?: string
  // resolve_db emits '' when the merged record carried no hits.
  search_hits?: SearchHit[] | ''
}

// The importer reads either the legacy flat array of jobs, or the resolved
// shape { new, merges } produced by the cross-DB dedup step.
interface Resolved {
  new: RawJob[]
  merges: MergeDirective[]
}

function asResolved(parsed: unknown): Resolved {
  if (Array.isArray(parsed)) return { new: parsed as RawJob[], merges: [] }
  const r = parsed as Partial<Resolved>
  return { new: r.new ?? [], merges: r.merges ?? [] }
}

function chunk<T>(arr: T[], size: number): T[][] {
  const out: T[][] = []
  for (let i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size))
  return out
}

// Extract a YYYY-MM-DD date from the source's date_posted string
// (LinkedIn: "2026-06-01", Xing JSON-LD: "2026-05-28T00:00:00Z"). Returns
// null for empty/relative/garbage values so the date column stays clean.
function toPostedDate(raw: string | undefined): string | null {
  const m = (raw ?? '').match(/^(\d{4}-\d{2}-\d{2})/)
  return m ? m[1] : null
}

// Zero-width formatting marks that scraped HTML carries through: soft hyphens
// (U+00AD) from justified text, zero-width spaces/joiners, word joiner, BOM.
// They are invisible but not inert — every normalizer turns punctuation into
// whitespace, so "RW­TH Aa­chen" became the tokens "rw th aa chen" and blocked
// under "rw", making it un-matchable against "RWTH Aachen". They also break
// user search, since nobody types a soft hyphen.
//
// Stripped here because the importer is the single choke point for rows
// entering the database; doing it downstream leaves every consumer to
// rediscover the problem.
const INVISIBLE = /[­​‌‍⁠﻿]/g
const clean = (s: string | undefined | null): string => (s ?? '').replace(INVISIBLE, '')

const toAmount = (n: unknown): number | null =>
  typeof n === 'number' && Number.isFinite(n) ? Math.round(n) : null

// Build the job_salaries row for one job, or null when it has no salary.
// A salary string without structured info (LinkedIn, or a pre-provenance raw
// file) is recorded as 'unknown', which is not shown.
function salaryRow(jobId: number, source: string, salary: string, info: SalaryInfo | null | undefined) {
  if (!salary && !info) return null
  // A merge where the existing DB row's legacy salary won: nothing new to record.
  if (info?.kind === 'legacy') return null
  const kind: SalaryKind = SALARY_KINDS.includes(info?.kind as SalaryKind) && info?.kind !== 'legacy'
    ? (info!.kind as SalaryKind)
    : 'unknown'
  return {
    jobId,
    kind,
    origin: info?.origin ?? source.split('+')[0],
    minAmount: toAmount(info?.min),
    maxAmount: toAmount(info?.max),
    medianAmount: toAmount(info?.median),
    currency: info?.currency || 'EUR',
    period: info?.period || 'year',
    raw: salary,
  }
}

// Upsert salary rows. A fresh employer/estimate label always wins — that is
// what pins a 'legacy' row down to its real kind. An 'unknown' only replaces
// another 'unknown', so an unlabelled re-import never hides a legacy salary or
// overwrites a known one.
async function upsertSalaries(rows: NonNullable<ReturnType<typeof salaryRow>>[]): Promise<number> {
  let n = 0
  for (const batch of chunk(rows, BATCH)) {
    const res = await db
      .insert(jobSalaries)
      .values(batch)
      .onConflictDoUpdate({
        target: jobSalaries.jobId,
        set: {
          kind: sql`excluded.kind`,
          origin: sql`excluded.origin`,
          minAmount: sql`excluded.min_amount`,
          maxAmount: sql`excluded.max_amount`,
          medianAmount: sql`excluded.median_amount`,
          currency: sql`excluded.currency`,
          period: sql`excluded.period`,
          raw: sql`excluded.raw`,
        },
        setWhere: sql`excluded.kind IN ('employer', 'estimate') OR ${jobSalaries.kind} = 'unknown'`,
      })
      .returning({ jobId: jobSalaries.jobId })
    n += res.length
  }
  return n
}

function searchHitRows(jobId: number, hits: SearchHit[] | '' | undefined) {
  if (!Array.isArray(hits)) return []
  return hits
    .filter((h) => h.source && h.keyword && h.city)
    .map((h) => ({ jobId, source: h.source!, keyword: h.keyword!, city: h.city! }))
}

// One row per (job, source, keyword, city). A hit seen again in a later run
// bumps times_seen and last_seen_at. Deduped first: Postgres refuses to update
// the same row twice in one INSERT ... ON CONFLICT (a new row and a merge can
// both land on one job).
async function upsertSearchHits(rows: ReturnType<typeof searchHitRows>): Promise<number> {
  const unique = [...new Map(rows.map((r) => [`${r.jobId}\u0000${r.source}\u0000${r.keyword}\u0000${r.city}`, r])).values()]
  let n = 0
  for (const batch of chunk(unique, BATCH)) {
    const res = await db
      .insert(jobSearchHits)
      .values(batch)
      .onConflictDoUpdate({
        target: [jobSearchHits.jobId, jobSearchHits.source, jobSearchHits.keyword, jobSearchHits.city],
        set: {
          timesSeen: sql`${jobSearchHits.timesSeen} + 1`,
          lastSeenAt: sql`now()`,
        },
      })
      .returning({ jobId: jobSearchHits.jobId })
    n += res.length
  }
  return n
}

async function main(): Promise<void> {
  if (!existsSync(JSON_PATH)) {
    throw new Error(`[import] File not found: ${JSON_PATH}`)
  }
  console.log(`[import] Reading ${JSON_PATH}`)
  const { new: rawNew, merges } = asResolved(JSON.parse(await readFile(JSON_PATH, 'utf-8')))

  const rows = rawNew
    .filter((r) => r.source && r.source_id && r.title && r.company)
    .map((r) => ({
      source: r.source!,
      sourceId: r.source_id!,
      title: clean(r.title),
      company: clean(r.company),
      location: clean(r.location),
      city: clean(r.city),
      description: r.description ?? '',
      salary: r.salary ?? '',
      jobLevel: r.job_level ?? '',
      postedAgo: r.posted_ago ?? '',
      postedDate: toPostedDate(r.date_posted),
      contractType: r.contract_type ?? '',
      sector: r.sector ?? '',
      url: r.url ?? '',
      category: r.category ?? 'Other',
    }))

  console.log(`[import] Upserting ${rows.length} jobs`)

  let inserted = 0
  let updated = 0
  const jobIdByKey = new Map<string, number>()

  for (const batch of chunk(rows, BATCH)) {
    const result = await db
      .insert(jobs)
      .values(batch)
      .onConflictDoUpdate({
        target: [jobs.source, jobs.sourceId],
        set: {
          title: sql`excluded.title`,
          company: sql`excluded.company`,
          location: sql`excluded.location`,
          city: sql`excluded.city`,
          description: sql`excluded.description`,
          salary: sql`excluded.salary`,
          jobLevel: sql`excluded.job_level`,
          postedAgo: sql`excluded.posted_ago`,
          // Keep a known posting date if a later re-import (e.g. a
          // Glassdoor dup with no absolute date) carries null.
          postedDate: sql`COALESCE(excluded.posted_date, jobs.posted_date)`,
          contractType: sql`excluded.contract_type`,
          sector: sql`excluded.sector`,
          url: sql`excluded.url`,
          // Preserve any non-default category already in the DB. The
          // merged JSON has no category field (defaults to 'Other'), so
          // letting `excluded.category` win would clobber labels that
          // came from the original seed or from a prior classify run.
          category: sql`CASE WHEN excluded.category = 'Other' THEN jobs.category ELSE excluded.category END`,
          // Re-appearing in a scrape means the listing is live again, so
          // reactivate anything a prior prune had soft-deleted.
          active: true,
          lastSeenAt: sql`now()`,
        },
      })
      .returning({
        id: jobs.id,
        source: jobs.source,
        sourceId: jobs.sourceId,
        createdAt: jobs.createdAt,
        lastSeenAt: jobs.lastSeenAt,
      })

    // A row is "new" if its createdAt equals lastSeenAt (within this run).
    for (const r of result) {
      if (r.createdAt.getTime() === r.lastSeenAt.getTime()) inserted++
      else updated++
      jobIdByKey.set(`${r.source}\u0000${r.sourceId}`, r.id)
    }
  }

  // Fold cross-DB duplicates into their matched existing rows: union the
  // source and fill the more-complete fields (already computed by
  // resolve_db), refresh last_seen_at. These would otherwise have been
  // inserted as duplicate rows by the exact-key upsert above.
  let folded = 0
  for (const m of merges) {
    await db
      .update(jobs)
      .set({
        // Relabelling the source can collide with jobs_source_unique when
        // another row already holds (m.source, this source_id) — e.g. Xing
        // reusing a listing id for a retitled job, leaving an old
        // 'linkedin+xing' row next to a new 'xing' one. Keep the current
        // source then; the enrichment below still applies. Without this one
        // collision aborted the whole import.
        source: sql`CASE WHEN EXISTS (
          SELECT 1 FROM ${jobs} AS other
          WHERE other.source = ${m.source}
            AND other.source_id = ${jobs.sourceId}
            AND other.id <> ${jobs.id}
        ) THEN ${jobs.source} ELSE ${m.source} END`,
        description: sql`CASE WHEN ${m.description ?? ''} = '' THEN ${jobs.description} ELSE ${m.description ?? ''} END`,
        salary: sql`CASE WHEN ${m.salary ?? ''} = '' THEN ${jobs.salary} ELSE ${m.salary ?? ''} END`,
        jobLevel: sql`CASE WHEN ${m.job_level ?? ''} = '' THEN ${jobs.jobLevel} ELSE ${m.job_level ?? ''} END`,
        postedAgo: sql`CASE WHEN ${m.posted_ago ?? ''} = '' THEN ${jobs.postedAgo} ELSE ${m.posted_ago ?? ''} END`,
        postedDate: sql`COALESCE(${toPostedDate(m.date_posted)}, ${jobs.postedDate})`,
        contractType: sql`CASE WHEN ${m.contract_type ?? ''} = '' THEN ${jobs.contractType} ELSE ${m.contract_type ?? ''} END`,
        sector: sql`CASE WHEN ${m.sector ?? ''} = '' THEN ${jobs.sector} ELSE ${m.sector ?? ''} END`,
        location: sql`CASE WHEN ${m.location ?? ''} = '' THEN ${jobs.location} ELSE ${m.location ?? ''} END`,
        active: true,
        lastSeenAt: sql`now()`,
      })
      .where(eq(jobs.id, m.id))
    folded++
  }

  const salaryRows = [
    ...rawNew
      .filter((r) => r.source && r.source_id && r.title && r.company)
      .map((r) => {
        const id = jobIdByKey.get(`${r.source}\u0000${r.source_id}`)
        return id === undefined ? null : salaryRow(id, r.source!, r.salary ?? '', r.salary_info)
      }),
    ...merges.map((m) => salaryRow(m.id, m.source, m.salary ?? '', m.salary_info || null)),
  ].filter((r): r is NonNullable<typeof r> => r !== null)
  // The same job can appear twice (a new row plus a merge into it); keep the last.
  const salaryByJob = new Map(salaryRows.map((r) => [r.jobId, r]))
  const salaries = await upsertSalaries([...salaryByJob.values()])

  const hitRows = [
    ...rawNew.flatMap((r) => {
      const id = jobIdByKey.get(`${r.source}\u0000${r.source_id}`)
      return id === undefined ? [] : searchHitRows(id, r.search_hits)
    }),
    ...merges.flatMap((m) => searchHitRows(m.id, m.search_hits)),
  ]
  const hits = await upsertSearchHits(hitRows)

  console.log(`[import] done. inserted=${inserted} updated=${updated} folded=${folded} salaries=${salaries} search_hits=${hits}`)
}

main()
  .catch((err) => {
    console.error('[import] failed:', err)
    process.exitCode = 1
  })
  .finally(async () => {
    await pg.end({ timeout: 5 })
  })
