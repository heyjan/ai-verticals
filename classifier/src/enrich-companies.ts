/**
 * Fetch short German-language descriptions for the top companies in
 * the dataset and write them into the `company_descriptions` table.
 *
 * Top = top 50 by job count + top 50 by job count restricted to known
 * US-headquartered firms (the dashboard's "US filter" needs the latter).
 */

import { config } from 'dotenv'
import { companyDescriptions, db, jobs, pg } from '@ai-job-classifier/db'
import { count, desc, eq, sql } from 'drizzle-orm'

import { MODEL, REQUEST_EXTRAS, assertModelAvailable, createClient } from './deepseek.ts'

config({ path: '.env' })

const client = createClient('enrich')

const US_COMPANY_PREFIXES = [
  'accenture', 'adobe', 'agilent', 'amazon', 'amd ', 'anthropic', 'apple',
  'applied materials', 'aws ', 'aws emea', 'boeing', 'boston scientific',
  'broadcom', 'caterpillar', 'cisco', 'citi', 'cloudflare', 'cognizant',
  'coinbase', 'corning', 'crowdstrike', 'cummins', 'databricks', 'datadog',
  'dell', 'figma', 'garmin', 'ge aerospace', 'ge healthcare',
  'general dynamics', 'google', 'hewlett packard', 'honeywell', 'ibm',
  'intel', 'intuit', 'intuitive', 'iqvia', 'john deere',
  'johnson & johnson', 'jpmorgan', 'keysight', 'kraken', 'merck',
  'meta platforms', 'microsoft', 'mongodb', 'netflix', 'nvidia', 'nxp',
  'okta', 'openai', 'oracle', 'palantir', 'palo alto networks',
  'procter & gamble', 'qualcomm', 'salesforce', 'servicenow', 'snowflake',
  'spacex', 'stripe', 'stryker', 'te connectivity', 'tesla',
  'thermo fisher', 'trimble', 'twilio', 'uber', 'veeva systems', 'vmware',
  'western digital', 'workday', 'zebra', 'zscaler',
]

const US_EXCLUDE = ['amazonen-werke', 'citizengo', 'snapaddy', 'merck kgaa', 'merck group', 'merck healthcare']

function isUsCompany(name: string): boolean {
  const lower = name.toLowerCase()
  if (US_EXCLUDE.some((p) => lower.includes(p))) return false
  return US_COMPANY_PREFIXES.some((p) => lower.startsWith(p))
}

async function getDescription(companyName: string): Promise<string> {
  const res = await client.chat.completions.create({
    model: MODEL,
    ...REQUEST_EXTRAS,
    messages: [
      {
        role: 'system',
        content:
          'Du bist ein präziser Business-Analyst. Zu einem Firmennamen lieferst du eine Beschreibung in 2-3 Sätzen: Was macht das Unternehmen, in welcher Branche ist es tätig, und welche Relevanz hat es für KI/Tech? Falls du dir unsicher bist, sag das kurz. Antworte ausschließlich auf Deutsch.',
      },
      { role: 'user', content: `Beschreibe das Unternehmen: ${companyName}` },
    ],
    // 2-3 German sentences run ~120 tokens; the headroom is for the odd long
    // company name. Note this budget is shared with reasoning on V4 models, so
    // it only works because REQUEST_EXTRAS turns thinking off — with thinking
    // on, 200 tokens were consumed entirely by reasoning and every company
    // came back empty (and was silently skipped by the caller).
    max_tokens: 400,
    temperature: 0.3,
  })

  return res.choices[0]?.message?.content?.trim() ?? ''
}

async function main(): Promise<void> {
  await assertModelAvailable(client, 'enrich')

  // Re-key any description stored against a name that is now a variant, so a
  // grouping run does not strand descriptions under names we no longer rank by
  // ("Accenture Dienstleistungen GmbH" -> "Accenture"). Where the canonical
  // already has one, the variant row is redundant and goes.
  // DISTINCT ON is load-bearing: several variants can map to one canonical
  // ("Accenture DACH" and "Accenture Dienstleistungen GmbH" both -> "Accenture"),
  // and company is UNIQUE, so promoting them all in one statement collides.
  // Keep the longest description as the survivor; the rest are dropped below.
  const rekeyed = await db.execute<{ n: number }>(sql`
    WITH cand AS (
      SELECT DISTINCT ON (a.canonical) d.id, a.canonical
      FROM company_descriptions d
      JOIN company_aliases a ON d.company = a.variant
      WHERE NOT EXISTS (SELECT 1 FROM company_descriptions x WHERE x.company = a.canonical)
      ORDER BY a.canonical, length(d.description) DESC, d.id
    ), moved AS (
      UPDATE company_descriptions d SET company = c.canonical, updated_at = now()
      FROM cand c WHERE d.id = c.id RETURNING 1
    ) SELECT count(*)::int AS n FROM moved`)
  const dropped = await db.execute<{ n: number }>(sql`
    WITH gone AS (
      DELETE FROM company_descriptions d USING company_aliases a
      WHERE d.company = a.variant RETURNING 1
    ) SELECT count(*)::int AS n FROM gone`)
  console.log(`[enrich] reconciled stored descriptions onto canonical names: ${rekeyed[0]?.n ?? 0} re-keyed, ${dropped[0]?.n ?? 0} redundant removed`)

  // Rank by CANONICAL company so variants of one employer count together —
  // Accenture was three separate rows (29 + 26 + 12) before grouping.
  //
  // Counts ACTIVE listings by default: 61% of rows are inactive (expired via
  // prune, or judged non-AI), so counting everything ranks firms on dead
  // history. Set RANK_ALL_TIME=1 to rank by total listings instead.
  const rankAllTime = process.env.RANK_ALL_TIME === '1'
  // Staffing agencies, job boards and gig platforms are not employers — a
  // "top employers" list led by Instaffo and DataAnnotation answers the wrong
  // question. See company_kinds; INCLUDE_NON_EMPLOYERS=1 keeps them in.
  const includeAll = process.env.INCLUDE_NON_EMPLOYERS === '1'
  const allCompanies = await db.execute<{ company: string; count: number }>(sql`
    SELECT COALESCE(a.canonical, j.company) AS company,
           count(*) FILTER (WHERE ${rankAllTime ? sql`true` : sql`j.active`})::int AS count
    FROM jobs j
    LEFT JOIN company_aliases a ON a.variant = j.company
    LEFT JOIN company_kinds  k ON k.company  = COALESCE(a.canonical, j.company)
    WHERE j.company <> ''
      ${includeAll ? sql`` : sql`AND COALESCE(k.kind, 'employer') = 'employer'`}
    GROUP BY 1
    HAVING count(*) FILTER (WHERE ${rankAllTime ? sql`true` : sql`j.active`}) > 0
    ORDER BY 2 DESC`)
  console.log(
    `[enrich] ranking by ${rankAllTime ? 'ALL-TIME' : 'ACTIVE'} listings across ${allCompanies.length} canonical companies` +
      `${includeAll ? ' (incl. agencies/boards/platforms)' : ' (employers only)'}`,
  )

  if (!allCompanies.length) {
    console.log('[enrich] No companies found in the database.')
    return
  }

  const top50All = allCompanies.slice(0, 50).map((c) => c.company)
  const top50Us = allCompanies
    .filter((c) => isUsCompany(c.company))
    .slice(0, 50)
    .map((c) => c.company)

  const targets = Array.from(new Set([...top50All, ...top50Us]))

  // Keep existing descriptions; only fetch firms that newly entered the top
  // set and don't have one yet. Pass FORCE=1 to re-fetch everything.
  const force = process.env.FORCE === '1'
  const existing = force
    ? []
    : await db.select({ company: companyDescriptions.company }).from(companyDescriptions)
  const known = new Set(existing.map((r) => r.company))

  const toEnrich = targets.filter((c) => !known.has(c))
  console.log(
    `[enrich] ${top50All.length} top overall + ${top50Us.length} top US = ${targets.length} unique targets; ${known.size} already stored, ${toEnrich.length} new to fetch`,
  )

  if (!toEnrich.length) {
    console.log('[enrich] Nothing new to enrich.')
    return
  }

  let success = 0
  for (const company of toEnrich) {
    try {
      console.log(`[enrich] ${success + 1}/${toEnrich.length} — ${company}`)
      const description = await getDescription(company)
      if (description) {
        await db
          .insert(companyDescriptions)
          .values({ company, description })
          .onConflictDoUpdate({
            target: companyDescriptions.company,
            set: { description: sql`excluded.description` },
          })
        success++
      } else {
        console.warn(`[enrich] Empty response for "${company}", skipping`)
      }
    } catch (err) {
      console.error(`[enrich] Failed for "${company}":`, err)
    }
  }

  console.log(`[enrich] Done. Stored descriptions for ${success}/${toEnrich.length} companies.`)
}

main()
  .catch((err) => {
    console.error('[enrich] failed:', err)
    process.exitCode = 1
  })
  .finally(async () => {
    await pg.end({ timeout: 5 })
  })
