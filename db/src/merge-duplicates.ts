import { existsSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { and, eq, inArray, sql } from 'drizzle-orm'

import { db, pg } from './client.ts'
import { jobs } from './schema.ts'

// Applies the plan from scrapers.dedup_backfill: the one-off catch-up for
// duplicates imported before the 2026-08-11 blocking fix, which resolve_db
// cannot reach (it only folds *incoming* rows into existing ones).
//
// Reversible by construction, following prune-jobs.ts: absorbed rows are
// deactivated, never deleted, and the plan file records which survivor took
// which rows — so `make dedup-backfill-undo` can put them back.
//
// Each cluster is one transaction: a survivor either absorbs its duplicates
// and they go inactive together, or nothing about that cluster changes.
const PLAN_FILE = process.env.MERGE_PLAN_FILE ?? '/app/data/processed/dedup_backfill_plan.json'
const DRY_RUN = process.env.MERGE_APPLY !== '1'

interface Plan {
  survivor_id: number
  survivor_title: string
  survivor_company: string
  deactivate_ids: number[]
  updates: Record<string, string>
}

// Plan keys are the snake_case column names the scrapers side speaks;
// map them onto the drizzle columns. `source` is always present (the union).
const COLUMN: Record<string, keyof typeof jobs.$inferInsert> = {
  source: 'source',
  description: 'description',
  salary: 'salary',
  job_level: 'jobLevel',
  posted_ago: 'postedAgo',
  date_posted: 'postedDate',
  contract_type: 'contractType',
  sector: 'sector',
  location: 'location',
  url: 'url',
}

async function main(): Promise<void> {
  if (!existsSync(PLAN_FILE)) throw new Error(`[merge] File not found: ${PLAN_FILE}`)
  const plans = JSON.parse(await readFile(PLAN_FILE, 'utf-8')) as Plan[]

  const totalFold = plans.reduce((n, p) => n + p.deactivate_ids.length, 0)
  console.log(`[merge] ${plans.length} cluster(s), ${totalFold} row(s) to fold — ${DRY_RUN ? 'DRY RUN' : 'APPLYING'}`)
  if (DRY_RUN) {
    console.log('[merge] set MERGE_APPLY=1 to write. Nothing changed.')
    return
  }

  let merged = 0
  let deactivated = 0
  let sourceSkipped = 0

  const applyCluster = async (p: Plan, withSource: boolean): Promise<number> =>
    db.transaction(async (tx) => {
      const set: Record<string, unknown> = { updatedAt: new Date() }
      for (const [key, value] of Object.entries(p.updates ?? {})) {
        const col = COLUMN[key]
        // `posted_date` is drizzle's `date()` in string mode (schema.ts:36) —
        // it wants 'YYYY-MM-DD', and handing it a Date makes the driver throw.
        // An empty string would be rejected by postgres outright, so skip it.
        if (!col || value === '') continue
        if (col === 'source' && !withSource) continue
        set[col] = col === 'postedDate' ? String(value).slice(0, 10) : value
      }
      await tx.update(jobs).set(set).where(eq(jobs.id, p.survivor_id))

      const gone = await tx
        .update(jobs)
        .set({ active: false, updatedAt: new Date() })
        .where(and(inArray(jobs.id, p.deactivate_ids), eq(jobs.active, true)))
        .returning({ id: jobs.id })
      return gone.length
    })

  for (const p of plans) {
    if (!p.deactivate_ids?.length) continue
    try {
      deactivated += await applyCluster(p, true)
    } catch (err) {
      // 23505 on jobs_source_unique: writing the unioned `source` would collide
      // with another row sharing this source_id. Real case — legacy rows seeded
      // 2026-05-19 carry repeated values like "glassdoor+glassdoor", which
      // normalize onto a clean sibling's key. The union is cosmetic; folding the
      // duplicate is the point, so retry without touching `source`.
      if ((err as { cause?: { code?: string } })?.cause?.code !== '23505') throw err
      deactivated += await applyCluster(p, false)
      sourceSkipped++
    }
    merged++
  }
  console.log(`[merge] done. clusters=${merged} rows_deactivated=${deactivated} source_union_skipped=${sourceSkipped}`)
  console.log(`[merge] undo: UPDATE jobs SET active=true WHERE id IN (<deactivate_ids from ${PLAN_FILE}>)`)
}

main()
  .catch((err) => {
    console.error('[merge] failed:', err)
    process.exitCode = 1
  })
  .finally(async () => {
    await pg.end({ timeout: 5 })
  })
