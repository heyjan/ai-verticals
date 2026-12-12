/**
 * Group scraped company-name variants onto a canonical brand.
 *
 * Job rows were deduped, but the *names* stay fragmented: "Accenture DACH",
 * "Accenture Dienstleistungen GmbH" and "Accenture" are three employers as far
 * as any count is concerned. That splits every "who is hiring" ranking.
 *
 * Mechanical rules are not enough. Whole-token prefix matching gets ~90% right
 * but fails in ways that matter: a junk scrape value ("Technische Universität")
 * acts as a magnet and swallows TU Berlin/Darmstadt/Hamburg, and separately
 * listed firms (Siemens Healthineers) get folded into a parent. So candidates
 * are generated mechanically and adjudicated by the model.
 *
 * Decisions encoded in the prompt (chosen 2026-08-12):
 *   - Brand level: subsidiaries and country arms fold into the parent.
 *   - Independently listed companies stay separate.
 *   - Distinct organisations sharing a first word NEVER group — TU München is
 *     not TU Darmstadt, Deutsche Telekom is not Deutsche Börse, and each
 *     Fraunhofer institute stands alone.
 *   - Same organisation spelled differently DOES group, including encoding
 *     corruption ("Technische Universität M�ünchen").
 *
 * Writes `company_aliases` (variant -> canonical). `jobs.company` is never
 * rewritten: the scraped string is part of the dedup signal and of the source
 * record, and keeping the mapping separate makes this re-runnable.
 */

import { config } from 'dotenv'
import { companyAliases, db, jobs, pg } from '@ai-job-classifier/db'
import { count, desc, eq, sql } from 'drizzle-orm'

import { MODEL, REQUEST_EXTRAS, assertModelAvailable, createClient, isDeterministic } from './deepseek.ts'

config({ path: '.env' })

const client = createClient('group')

const GROUPS_PER_CALL = Number(process.env.GROUP_BATCH ?? 8)
const WORKERS = Number(process.env.GROUP_WORKERS ?? 5)
const MAX_RETRIES = 2
// Groups larger than this are almost always a generic first word ("deutsche",
// "technische") collecting unrelated firms. Still judged, just split so one
// call never has to reason about 30 unrelated names at once.
const MAX_VARIANTS_PER_GROUP = 12

interface Row { company: string; total: number; active: number }
interface Assignment { variant: string; canonical: string; confidence?: number }

const LEGAL_SUFFIX = /\b(gmbh|ag|se|kgaa|kg|ohg|ug|mbh|e\.?\s?v|co|inc|ltd|llc|plc|corp|corporation|nv|bv|sa|sas|spa|oy|ab|as)\b/g

/** Light normalization purely for blocking — the model makes the real call. */
function firstToken(name: string): string {
  const n = name
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    // Delete invisible formatting marks BEFORE punctuation becomes spaces.
    // Scraped HTML carries soft hyphens: "RW­TH Aa­chen" would
    // otherwise normalize to "rw th aa chen" and block under "rw".
    .replace(/[­​‌‍⁠﻿]/g, '')
    .replace(/[^a-z0-9\s]/g, ' ')
    .replace(LEGAL_SUFFIX, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return n.split(' ')[0] ?? ''
}

const SYSTEM_PROMPT = `You group job-board company names that refer to the same employer.

For each GROUP you are given several scraped company strings that share a first word. Decide which of them are the SAME employer and give that employer one canonical name.

GROUP them when they are the same organisation written differently:
- Legal form or spelling variants: "adesso SE" = "Adesso SE" = "adesso"; "SozialBank" = "Sozialbank".
- Encoding corruption or truncation: "Technische Universität M?ünchen" = "Technische Universität München".
- Added descriptors of the same entity: "Technische Universität München (Technical University of Munich)".
- Subsidiaries, country arms and site names fold into the PARENT BRAND:
  "Accenture DACH" and "Accenture Dienstleistungen GmbH" -> "Accenture";
  "IBM Zurich", "IBM iX" -> "IBM"; "Mercedes-Benz Werk Sindelfingen", "Mercedes-Benz AG" -> "Mercedes-Benz";
  "CGI Nederland" -> "CGI".

DO NOT group when they are genuinely different organisations, even though they share a first word:
- Different universities or institutes: "Technische Universität München" vs "Technische Universität Darmstadt" vs "Technische Hochschule Deggendorf" are DIFFERENT. Each Fraunhofer institute ("Fraunhofer IIS", "Fraunhofer IPA", "Fraunhofer IAIS") is its OWN employer — but "Fraunhofer IIS" and "Fraunhofer-Institut für Integrierte Schaltungen IIS" are the same institute.
- Different companies sharing a common German word: "Deutsche Telekom" vs "Deutsche Börse" vs "Deutsche Post" vs "Deutsche Kreditbank".
- Independently listed companies: "Siemens Healthineers" and "Siemens Energy" are NOT "Siemens". "Porsche" is not "Volkswagen".
- A bare generic string that is a broken scrape (e.g. "Technische Universität" alone, "Deutsche") is NOT a parent brand — leave it as its own canonical, never use it to absorb others.

The canonical name must be one of the given strings (pick the cleanest, most recognisable form) — never invent a new name. A group may produce several canonicals. Every input string must appear exactly once in the output.

Return strict JSON:
{"assignments":[{"variant":"<exact input string>","canonical":"<exact input string>","confidence":0.0-1.0}]}`

function chunk<T>(arr: T[], size: number): T[][] {
  const out: T[][] = []
  for (let i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size))
  return out
}

async function judge(groups: Row[][]): Promise<Assignment[]> {
  const text = groups
    .map((g, i) =>
      `GROUP ${i + 1}:\n` + g.map((r) => `  - ${JSON.stringify(r.company)} (${r.active} active / ${r.total} listings)`).join('\n'),
    )
    .join('\n\n')

  for (let attempt = 1; ; attempt++) {
    try {
      const res = await client.chat.completions.create({
        model: MODEL,
        ...REQUEST_EXTRAS,
        response_format: { type: 'json_object' },
        messages: [
          { role: 'system', content: SYSTEM_PROMPT },
          { role: 'user', content: text },
        ],
        temperature: 0,
        max_tokens: 4000,
      })
      const content = (res.choices[0]?.message?.content ?? '').trim()
      if (!content) throw new Error(`empty content (finish_reason=${res.choices[0]?.finish_reason})`)
      const parsed = JSON.parse(content) as { assignments?: Assignment[] }
      if (!Array.isArray(parsed.assignments)) throw new Error('assignments missing')
      return parsed.assignments
    } catch (err) {
      if (isDeterministic(err) || attempt > MAX_RETRIES) {
        if (groups.length > 1) {
          const mid = Math.floor(groups.length / 2)
          return [...(await judge(groups.slice(0, mid))), ...(await judge(groups.slice(mid)))]
        }
        console.error(`[group] skipping group after ${attempt} attempt(s):`, err)
        return []
      }
      console.warn(`[group] batch failed (attempt ${attempt}); retrying...`)
    }
  }
}

async function main(): Promise<void> {
  await assertModelAvailable(client, 'group')

  const rows = await db
    .select({
      company: jobs.company,
      total: count(),
      active: sql<number>`count(*) filter (where ${jobs.active})`.mapWith(Number),
    })
    .from(jobs)
    .groupBy(jobs.company)
    .orderBy(desc(count()))

  const blocks = new Map<string, Row[]>()
  for (const r of rows) {
    const key = firstToken(r.company)
    if (!key) continue
    const list = blocks.get(key) ?? []
    list.push({ company: r.company, total: Number(r.total), active: r.active })
    blocks.set(key, list)
  }

  // Only ambiguous blocks need an opinion; a lone spelling is already canonical.
  const candidates: Row[][] = []
  for (const list of blocks.values()) {
    if (list.length < 2) continue
    const sorted = [...list].sort((a, b) => b.active - a.active || b.total - a.total)
    candidates.push(...chunk(sorted, MAX_VARIANTS_PER_GROUP))
  }
  const variantCount = candidates.reduce((n, g) => n + g.length, 0)
  console.log(`[group] ${rows.length} company strings | ${candidates.length} ambiguous groups covering ${variantCount} variants`)

  const batches = chunk(candidates, GROUPS_PER_CALL)
  const valid = new Set(rows.map((r) => r.company))
  const assignments: Assignment[] = []
  let done = 0

  const queue = [...batches]
  await Promise.all(
    Array.from({ length: Math.min(WORKERS, queue.length) }, async () => {
      while (queue.length) {
        const batch = queue.shift()
        if (!batch) break
        const got = await judge(batch)
        for (const a of got) {
          // The model must pick from the strings it was given; anything else is
          // an invented name and gets dropped rather than written to the DB.
          if (a?.variant && a?.canonical && valid.has(a.variant) && valid.has(a.canonical)) {
            assignments.push(a)
          }
        }
        done += batch.length
        console.log(`[group] ${done}/${candidates.length} groups judged`)
      }
    }),
  )

  // Only variants that actually move are worth storing.
  const changed = assignments.filter((a) => a.variant !== a.canonical)
  const deduped = new Map(changed.map((a) => [a.variant, a] as const))
  console.log(`\n[group] ${assignments.length} assignments, ${deduped.size} variants map to a different canonical`)

  if (!deduped.size) {
    console.log('[group] nothing to write.')
    return
  }

  const values = [...deduped.values()].map((a) => ({
    variant: a.variant,
    canonical: a.canonical,
    source: 'llm',
    confidence: a.confidence != null ? String(a.confidence) : null,
  }))
  for (const batch of chunk(values, 200)) {
    await db
      .insert(companyAliases)
      .values(batch)
      .onConflictDoUpdate({
        target: companyAliases.variant,
        set: {
          canonical: sql`excluded.canonical`,
          confidence: sql`excluded.confidence`,
          updatedAt: new Date(),
        },
      })
  }
  console.log(`[group] wrote ${values.length} alias rows.`)

  const top = await db.execute<{ canonical: string; active: number; variants: number }>(sql`
    SELECT COALESCE(a.canonical, j.company) AS canonical,
           count(*) FILTER (WHERE j.active)  AS active,
           count(DISTINCT j.company)         AS variants
    FROM jobs j LEFT JOIN company_aliases a ON a.variant = j.company
    GROUP BY 1 ORDER BY 2 DESC LIMIT 15`)
  console.log('\nTop employers after grouping:')
  for (const r of top) {
    console.log(`  ${String(r.active).padStart(4)} active  ${r.canonical}${Number(r.variants) > 1 ? `  (${r.variants} name variants)` : ''}`)
  }
}

main()
  .catch((err) => {
    console.error('[group] failed:', err)
    process.exitCode = 1
  })
  .finally(async () => {
    await pg.end({ timeout: 5 })
  })
