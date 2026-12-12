/**
 * GET /api/stats/top-companies?filter=all|us&includeAgencies=1
 *
 * Ranks by CANONICAL company (company_aliases) and, by default, counts only
 * real employers (company_kinds) — recruiters, job boards and gig platforms
 * are excluded because they inflate the list with other people's listings.
 * Pass includeAgencies=1 to see them.
 */

import { sql } from 'drizzle-orm'

import { db } from '../../utils/db'
import { canonicalCompany, companyKind, employerFilter, jobsWithCompanyIdentity } from '../../utils/companies'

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
  if (US_EXCLUDE.some(p => lower.includes(p))) return false
  return US_COMPANY_PREFIXES.some(p => lower.startsWith(p))
}

interface Row {
  company: string
  count: number
  kind: string
  variants: number
  categories: string[]
  description: string | null
}

export default defineEventHandler(async (event) => {
  const query = getQuery(event)
  const filter = (query.filter as string) || 'all'
  const includeAgencies = query.includeAgencies === '1' || query.includeAgencies === 'true'

  // One pass: group on the canonical name, collect the distinct categories and
  // the description in the same query. The previous version issued three
  // queries and bound a 50-element text[] to correlate them.
  const rows = await db.execute<Row>(sql`
    SELECT ${canonicalCompany}                                        AS company,
           count(*)::int                                              AS count,
           count(DISTINCT j.company)::int                             AS variants,
           ${companyKind}                                             AS kind,
           COALESCE(array_agg(DISTINCT j.category) FILTER (WHERE j.category IS NOT NULL AND j.category <> ''), '{}') AS categories,
           cd.description                                             AS description
    FROM ${jobsWithCompanyIdentity}
    LEFT JOIN company_descriptions cd ON cd.company = COALESCE(ca.canonical, j.company)
    WHERE j.active AND j.company <> ''
      ${employerFilter(includeAgencies)}
    GROUP BY ${canonicalCompany}, ${companyKind}, cd.description
    ORDER BY 2 DESC`)
  // Deliberately unlimited: the US filter is applied in JS below, and 10 of the
  // ~21 US-prefixed employers rank outside the top 400 overall. Capping here
  // silently truncated filter=us. ~2.6k grouped rows is a cheap scan.

  const companies = (filter === 'us' ? rows.filter(r => isUsCompany(r.company)) : rows).slice(0, 50)

  return companies.map(r => ({
    company: r.company,
    count: Number(r.count),
    // Surfaced so the UI can badge a grouped employer or, with
    // includeAgencies=1, mark who is an agency rather than an employer.
    kind: r.kind,
    variants: Number(r.variants),
    categories: r.categories ?? [],
    description: r.description ?? null,
  }))
})
