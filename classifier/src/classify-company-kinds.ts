/**
 * Decide what kind of party each company is: a real employer, a staffing
 * agency, a job board, or a gig platform.
 *
 * "Top employers hiring AI talent" is wrong when the top of the list is
 * recruiters and boards republishing other people's ads. Instaffo (32 active
 * across 49 cities) reposts employers' listings; DataAnnotation (54 active
 * across 27 cities) is one remote crowdwork engagement fanned out over the map.
 *
 * Keyword detection was tried and does not work: consultancies talk about
 * "unser Kunde" constantly because consultants work for clients, so Deloitte
 * (65 hits), adesso (59) and Accenture (52) all outrank Instaffo (17) on that
 * signal while being genuine employers. Hence the model.
 *
 * Writes `company_kinds`, keyed on the CANONICAL name from company_aliases.
 * Rows with source='manual' are never overwritten, so a human correction
 * survives every re-run.
 */

import { config } from 'dotenv'
import { companyKinds, db, pg } from '@ai-job-classifier/db'
import { sql } from 'drizzle-orm'

import { MODEL, REQUEST_EXTRAS, assertModelAvailable, createClient, isDeterministic } from './deepseek.ts'

config({ path: '.env' })

const client = createClient('kinds')

const MIN_ACTIVE = Number(process.env.KINDS_MIN_ACTIVE ?? 2)
const BATCH = Number(process.env.KINDS_BATCH ?? 25)
const WORKERS = Number(process.env.KINDS_WORKERS ?? 5)
const MAX_RETRIES = 2
const KINDS = new Set(['employer', 'staffing', 'jobboard', 'platform'])

interface Candidate extends Record<string, unknown> {
  company: string
  active: number
  cities: number
  titles: number
  sample_titles: string
}
interface Verdict { company: string; kind: string; reason?: string; confidence?: number }

const SYSTEM_PROMPT = `You classify who is behind a job listing on a German AI job board.

For each company return exactly one kind:

"employer"  — hires people for its own organisation. This INCLUDES consultancies and IT service firms (Accenture, Deloitte, Capgemini, adesso, IBM, msg systems, Exxeta, CGI, Sopra Steria, EY, PwC, BCG): they employ the person even though the work is delivered at a client. Also includes universities, research institutes, hospitals, public bodies and startups.

"staffing"  — a recruitment/personnel agency that fills roles at an UNDISCLOSED client company. The person would be employed by the client or leased out. Typical German names: Personalberatung, Personaldienstleistung, Zeitarbeit, "… Consulting" firms that only recruit, executive search. Examples: APRIORI, Stolzberger, Hays, Michael Page, Optimus Search, Brunel.

"jobboard"  — a job board, marketplace or aggregator that REPUBLISHES adverts belonging to other employers. The listing exists elsewhere under the real employer's name. Examples: Instaffo, Jobster, Jobgether, "Jobs via eFinancialCareers", Jobriver, MindMatch, StepStone, Indeed.

"platform"  — a gig / crowdwork / freelance marketplace where people sign up to do piecework, typically one remote engagement advertised across many cities. Example: DataAnnotation.

Decide from the company NAME plus the signals given (how many cities and distinct titles it posts, and sample titles). A firm posting a handful of specific senior roles in one or two cities is almost always an employer. A firm posting near-identical titles across 20+ cities is usually not.

When genuinely unsure, answer "employer" with confidence <= 0.5 — wrongly hiding a real employer is worse than leaving an agency in.

Return strict JSON:
{"verdicts":[{"company":"<exact input string>","kind":"employer|staffing|jobboard|platform","reason":"<max 12 words>","confidence":0.0-1.0}]}`

function chunk<T>(arr: T[], size: number): T[][] {
  const out: T[][] = []
  for (let i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size))
  return out
}

async function judge(batch: Candidate[]): Promise<Verdict[]> {
  const text = batch
    .map((c) => `- ${JSON.stringify(c.company)} | ${c.active} active listings, ${c.cities} cities, ${c.titles} distinct titles | e.g. ${c.sample_titles}`)
    .join('\n')

  for (let attempt = 1; ; attempt++) {
    try {
      const res = await client.chat.completions.create({
        model: MODEL,
        ...REQUEST_EXTRAS,
        response_format: { type: 'json_object' },
        messages: [
          { role: 'system', content: SYSTEM_PROMPT },
          { role: 'user', content: `Companies:\n${text}` },
        ],
        temperature: 0,
        max_tokens: 4000,
      })
      const content = (res.choices[0]?.message?.content ?? '').trim()
      if (!content) throw new Error(`empty content (finish_reason=${res.choices[0]?.finish_reason})`)
      const parsed = JSON.parse(content) as { verdicts?: Verdict[] }
      if (!Array.isArray(parsed.verdicts)) throw new Error('verdicts missing')
      return parsed.verdicts
    } catch (err) {
      if (isDeterministic(err) || attempt > MAX_RETRIES) {
        if (batch.length > 1) {
          const mid = Math.floor(batch.length / 2)
          return [...(await judge(batch.slice(0, mid))), ...(await judge(batch.slice(mid)))]
        }
        console.error(`[kinds] skipping "${batch[0]?.company}" after ${attempt} attempt(s):`, err)
        return []
      }
      console.warn(`[kinds] batch failed (attempt ${attempt}); retrying...`)
    }
  }
}

async function main(): Promise<void> {
  await assertModelAvailable(client, 'kinds')

  const rows = await db.execute<Candidate>(sql`
    SELECT COALESCE(a.canonical, j.company)                        AS company,
           count(*) FILTER (WHERE j.active)::int                    AS active,
           count(DISTINCT j.city) FILTER (WHERE j.active)::int      AS cities,
           count(DISTINCT j.title) FILTER (WHERE j.active)::int     AS titles,
           string_agg(DISTINCT left(j.title, 46), ' / ' ORDER BY left(j.title, 46)) FILTER (WHERE j.active) AS sample_titles
    FROM jobs j LEFT JOIN company_aliases a ON a.variant = j.company
    WHERE j.company <> ''
    GROUP BY 1
    HAVING count(*) FILTER (WHERE j.active) >= ${MIN_ACTIVE}
    ORDER BY 2 DESC`)

  // Manual decisions are authoritative and must survive a re-run.
  const pinned = await db
    .select({ company: companyKinds.company })
    .from(companyKinds)
    .where(sql`${companyKinds.source} = 'manual'`)
  const pinnedSet = new Set(pinned.map((p) => p.company))

  const todo = rows
    .map((r) => ({ ...r, sample_titles: (r.sample_titles ?? '').slice(0, 220) }))
    .filter((r) => !pinnedSet.has(r.company))
  console.log(`[kinds] ${rows.length} companies with >=${MIN_ACTIVE} active (${pinnedSet.size} manually pinned, skipped)`)

  const batches = chunk(todo, BATCH)
  const valid = new Set(todo.map((r) => r.company))
  const verdicts: Verdict[] = []
  let done = 0

  const queue = [...batches]
  await Promise.all(
    Array.from({ length: Math.min(WORKERS, queue.length) }, async () => {
      while (queue.length) {
        const b = queue.shift()
        if (!b) break
        for (const v of await judge(b)) {
          if (v?.company && valid.has(v.company) && KINDS.has(v.kind)) verdicts.push(v)
        }
        done += b.length
        console.log(`[kinds] ${done}/${todo.length} classified`)
      }
    }),
  )

  const deduped = new Map(verdicts.map((v) => [v.company, v] as const))
  const values = [...deduped.values()].map((v) => ({
    company: v.company,
    kind: v.kind,
    reason: v.reason ?? null,
    confidence: v.confidence != null ? String(v.confidence) : null,
    source: 'llm',
  }))

  for (const b of chunk(values, 200)) {
    await db
      .insert(companyKinds)
      .values(b)
      .onConflictDoUpdate({
        target: companyKinds.company,
        // Never clobber a human decision.
        setWhere: sql`${companyKinds.source} <> 'manual'`,
        set: {
          kind: sql`excluded.kind`,
          reason: sql`excluded.reason`,
          confidence: sql`excluded.confidence`,
          updatedAt: new Date(),
        },
      })
  }

  const summary = await db.execute<{ kind: string; companies: number; active: number }>(sql`
    SELECT k.kind, count(*)::int AS companies,
           coalesce(sum(x.active),0)::int AS active
    FROM company_kinds k
    LEFT JOIN (
      SELECT COALESCE(a.canonical, j.company) AS company, count(*) FILTER (WHERE j.active)::int AS active
      FROM jobs j LEFT JOIN company_aliases a ON a.variant = j.company GROUP BY 1
    ) x ON x.company = k.company
    GROUP BY 1 ORDER BY 3 DESC`)
  console.log(`\n[kinds] wrote ${values.length} rows.`)
  for (const s of summary) console.log(`  ${s.kind.padEnd(9)} ${String(s.companies).padStart(4)} companies  ${String(s.active).padStart(5)} active listings`)

  const excluded = await db.execute<{ company: string; kind: string; active: number; reason: string }>(sql`
    SELECT k.company, k.kind, k.reason, count(*) FILTER (WHERE j.active)::int AS active
    FROM company_kinds k
    JOIN jobs j ON COALESCE((SELECT canonical FROM company_aliases WHERE variant = j.company), j.company) = k.company
    WHERE k.kind <> 'employer'
    GROUP BY 1,2,3 ORDER BY 4 DESC LIMIT 20`)
  console.log('\nNon-employers by active listings:')
  for (const e of excluded) console.log(`  ${String(e.active).padStart(4)}  ${e.kind.padEnd(9)} ${e.company.slice(0, 42).padEnd(42)} ${e.reason ?? ''}`)
}

main()
  .catch((err) => {
    console.error('[kinds] failed:', err)
    process.exitCode = 1
  })
  .finally(async () => {
    await pg.end({ timeout: 5 })
  })
