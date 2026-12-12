/**
 * Assign top-level category to jobs landing as 'Other' via DeepSeek, and
 * drop genuinely-non-AI listings that leaked through the regex pre-filter
 * in `scrapers/clean.py`.
 *
 * Runs between `import` and `classify` in the daily pipeline so the
 * subcategory pass in classify-jobs.ts (which skips category='Other')
 * actually sees the new jobs.
 *
 * Listings judged non-AI are deactivated (active=false), not deleted — set
 * CATEGORIZE_REJECT=0 to skip that and only write categories.
 */

import { config } from 'dotenv'
import { db, jobs, pg } from '@ai-job-classifier/db'
import { eq, inArray, sql } from 'drizzle-orm'

import { MODEL, REQUEST_EXTRAS, assertModelAvailable, createClient, descWindow, isDeterministic } from './deepseek.ts'

config({ path: '.env' })

const client = createClient('categorize')

export const CATEGORIES = [
  'Training/Annotation',
  'Robotics/Hardware',
  'Research',
  'Data Science/ML',
  'Data Engineering',
  'Product/Design',
  'Consulting',
  'Sales/Marketing',
  'HR/People',
  'Finance/Legal',
  'Operations/Logistics',
  'Management',
  'Engineering/Development',
  'Other',
] as const

const CATEGORY_SET = new Set<string>(CATEGORIES)

const BATCH_SIZE = Number(process.env.CATEGORIZE_BATCH_SIZE ?? 20)
// Skip the "About us" intro, then take the body. See descWindow() — a
// head-anchored 600-char slice showed the model marketing copy instead of the
// role, which is what drove the wrongful non-AI rejections.
const DESC_SKIP = Number(process.env.CATEGORIZE_DESC_SKIP ?? 500)
const DESC_CHAR_LIMIT = Number(process.env.CATEGORIZE_DESC_LIMIT ?? 1000)
const MAX_BATCH_RETRIES = 2
// If false, we keep every row active and only update category. If true, rows
// judged is_ai_relevant=false are deactivated (active=false) and so drop out
// of the backlog query above. Reversible with a single UPDATE.
const ENABLE_REJECT = (process.env.CATEGORIZE_REJECT ?? '1') !== '0'

interface JobRow {
  id: number
  title: string
  description: string
  company: string
}

interface Label {
  job_id: number
  is_ai_relevant: boolean
  category: string
}

interface BatchResponse {
  labels: Label[]
}

function chunk<T>(arr: T[], size: number): T[][] {
  const out: T[][] = []
  for (let i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size))
  return out
}

const SYSTEM_PROMPT =
  'You are a labor-market analyst classifying job listings scraped from LinkedIn/Glassdoor/Xing ' +
  'in Germany using AI-related search queries (AI, LLM, NLP, AI Agent, MLOps, OpenAI, RAG, ' +
  'Künstliche Intelligenz).\n\n' +
  'TITLES ARE DECISIVE. If the title contains any of: AI, KI, Künstliche Intelligenz, ML, ' +
  'machine learning, LLM, NLP, AI agent, MLOps, OpenAI, RAG, generative AI, computer vision, ' +
  'data scientist, deep learning, prompt engineer — mark is_ai_relevant=true. This includes ' +
  'AI-adjacent roles: "AI Sales", "AI Strategy Manager", "AI Consultant", "AI Support Specialist", ' +
  '"AI Product Manager", "KI-Trainee", "Open AI position", etc. In German, "KI" in a job title ' +
  'ALWAYS means Künstliche Intelligenz; never interpret it as a region code or other abbreviation.\n\n' +
  'Only set is_ai_relevant=false when BOTH the title lacks any AI/ML keyword AND the description ' +
  'contains no substantive AI/ML signal. Concrete false cases: claims adjusters / Bauingenieure / ' +
  'Schadenregulierer whose title mentions a region that happens to abbreviate to KI; survey ' +
  'participants ("Survey Participant"); training programs ABOUT AI for end-users ("Werde Fachkraft ' +
  'für KI-Integration"); generic SAP/Salesforce/creative-marketing roles at companies that ' +
  'happen to use AI; Bachelorand/Werkstudent positions with no AI scope in title or body.\n\n' +
  'For each listing return:\n' +
  '  1. is_ai_relevant: boolean (per rules above)\n' +
  `  2. category: ONE of ${CATEGORIES.map((c) => `"${c}"`).join(', ')}. ` +
  'Pick by ROLE, not company. Sales roles selling AI products → "Sales/Marketing". ' +
  'Strategy/consulting roles in AI → "Consulting" or "Management" depending on seniority. ' +
  'Engineering roles building AI → "Engineering/Development" or "Data Science/ML". ' +
  'Use "Other" only when no category fits. If is_ai_relevant is false, set category to "Other".\n\n' +
  'Return strict JSON: { "labels": [ { "job_id": number, "is_ai_relevant": boolean, "category": string } ] }'

async function categorizeBatch(batch: JobRow[]): Promise<Label[]> {
  const jobsText = batch
    .map((j) => {
      const desc = descWindow(j.description, DESC_SKIP, DESC_CHAR_LIMIT).replace(/\s+/g, ' ').trim()
      return `[job_id=${j.id}] ${j.title} @ ${j.company}\n${desc}`
    })
    .join('\n\n')

  let attempt = 0
  while (true) {
    attempt++
    try {
      const res = await client.chat.completions.create({
        model: MODEL,
        ...REQUEST_EXTRAS,
        response_format: { type: 'json_object' },
        messages: [
          { role: 'system', content: SYSTEM_PROMPT },
          { role: 'user', content: `Jobs:\n${jobsText}` },
        ],
        temperature: 0.1,
        max_tokens: 3000,
      })

      const content = res.choices[0]?.message?.content ?? '{}'
      const parsed = JSON.parse(content) as BatchResponse
      if (!Array.isArray(parsed.labels)) throw new Error('labels missing')
      return parsed.labels
    } catch (err) {
      // The request itself must be inside the try: a rejected *request* used to
      // escape this loop and kill the process, so one unusable listing cost the
      // whole backlog. A 4xx other than rate-limiting is deterministic, so
      // retrying it just burns calls — skip the batch and keep going. Skipped
      // jobs stay 'Other' and are picked up by the next run.
      if (isDeterministic(err) || attempt > MAX_BATCH_RETRIES) {
        const ids = batch.map((j) => j.id).join(', ')
        console.error(`[categorize] Skipping batch after ${attempt} attempt(s) — job ids [${ids}]:`, err)
        return []
      }
      console.warn(`[categorize] Batch failed (attempt ${attempt}); retrying...`)
    }
  }
}

async function main(): Promise<void> {
  await assertModelAvailable(client, 'categorize')

  const rows = (await db.execute(
    // `active` matters now that rejection deactivates instead of deleting:
    // without it, every rejected row would be re-judged on every future run.
    sql`SELECT id, title, description, company FROM jobs WHERE category = 'Other' AND active ORDER BY id`,
  )) as unknown as JobRow[]

  if (!rows.length) {
    console.log('[categorize] No jobs with category=Other. Nothing to do.')
    return
  }
  console.log(`[categorize] Processing ${rows.length} jobs (batch size ${BATCH_SIZE}, reject=${ENABLE_REJECT})`)

  const batches = chunk(rows, BATCH_SIZE)
  let totalCategorized = 0
  let totalRejected = 0
  let totalSkipped = 0
  const categoryCounts = new Map<string, number>()
  // Keep title/company so we can log a sample for spot-checking the non-AI
  // filter after the fact. (Deactivated rows are still queryable in the DB —
  // this log is a convenience, no longer the only record.)
  const rejectedRows: JobRow[] = []

  for (let i = 0; i < batches.length; i++) {
    const batch = batches[i]
    process.stdout.write(`[categorize] Batch ${i + 1}/${batches.length} (${batch.length} jobs)... `)
    const labels = await categorizeBatch(batch)

    const byId = new Map(labels.map((l) => [l.job_id, l] as const))
    const updatesByCategory = new Map<string, number[]>()
    const toReject: number[] = []

    for (const job of batch) {
      const lbl = byId.get(job.id)
      if (!lbl) {
        totalSkipped++
        continue
      }
      if (ENABLE_REJECT && !lbl.is_ai_relevant) {
        toReject.push(job.id)
        rejectedRows.push(job)
        continue
      }
      const cat = CATEGORY_SET.has(lbl.category) ? lbl.category : 'Other'
      const list = updatesByCategory.get(cat) ?? []
      list.push(job.id)
      updatesByCategory.set(cat, list)
    }

    await db.transaction(async (tx) => {
      for (const [cat, ids] of updatesByCategory) {
        if (!ids.length) continue
        await tx.update(jobs).set({ category: cat, updatedAt: new Date() }).where(inArray(jobs.id, ids))
        totalCategorized += ids.length
        categoryCounts.set(cat, (categoryCounts.get(cat) ?? 0) + ids.length)
      }
      if (toReject.length) {
        // Soft delete, matching prune-jobs.ts. This used to be a hard DELETE —
        // the only destructive removal path in the pipeline, cascading to
        // job_subcategories/job_tools — which made 5,448 rejections impossible
        // to audit after the fact. Rows now stay for review; the selection
        // query below filters on `active`, so they leave the backlog.
        await tx.update(jobs).set({ active: false, updatedAt: new Date() }).where(inArray(jobs.id, toReject))
        totalRejected += toReject.length
      }
    })

    process.stdout.write(`updated=${[...updatesByCategory.values()].reduce((a, b) => a + b.length, 0)} rejected=${toReject.length}\n`)
  }

  console.log('\n' + '='.repeat(60))
  console.log(`  Total processed:    ${rows.length}`)
  console.log(`  Categorized:        ${totalCategorized}`)
  console.log(`  Deactivated (not AI): ${totalRejected}  (active=false, recoverable)`)
  console.log(`  Skipped (no label): ${totalSkipped}`)
  console.log('='.repeat(60))
  console.log('\nCategory assignments:')
  for (const [c, n] of [...categoryCounts.entries()].sort((a, b) => b[1] - a[1])) {
    console.log(`  ${c.padEnd(28)} ${n}`)
  }

  // Log up to 10 random rejected jobs so the non-AI filter can be spot-checked.
  if (rejectedRows.length) {
    const sample = [...rejectedRows].sort(() => Math.random() - 0.5).slice(0, 10)
    console.log(`\nSample of ${sample.length} (of ${rejectedRows.length}) jobs dropped as non-AI:`)
    for (const j of sample) {
      console.log(`  [${j.id}] ${j.title} @ ${j.company}`)
    }
  }
}

main()
  .catch((err) => {
    console.error('[categorize] failed:', err)
    process.exitCode = 1
  })
  .finally(async () => {
    await pg.end({ timeout: 5 })
  })
