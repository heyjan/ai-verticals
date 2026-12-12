import { sql, type SQL } from 'drizzle-orm'

/**
 * Shared company-identity SQL for the stats endpoints.
 *
 * Two tables sit behind every "which companies" question, both keyed on the
 * canonical name and neither rewriting `jobs.company`:
 *
 *   company_aliases — variant -> canonical. Without it one employer is several
 *     rows: Accenture was 29 + 26 + 12 across "Accenture DACH", "Accenture
 *     Dienstleistungen GmbH" and "Accenture".
 *   company_kinds   — employer / staffing / jobboard / platform. A "top
 *     employers" list led by Instaffo (a job board republishing other people's
 *     ads) and DataAnnotation (a gig platform posting one remote engagement
 *     across 27 cities) answers the wrong question.
 *
 * Exposed as JOIN clauses rather than correlated subqueries on purpose: a
 * subquery referencing `j.company` cannot appear beside `GROUP BY <canonical>`
 * ("subquery uses ungrouped column"), whereas a joined column can simply be
 * added to the GROUP BY.
 *
 * Both joins are LEFT and both COALESCE to the permissive default, so a company
 * nobody has grouped or classified still appears, named as scraped. That
 * matters: classification only covers companies with >= 2 active listings, so
 * most of the long tail has no row at all.
 */

/** `jobs j` plus the identity tables. Use with the expressions below. */
export const jobsWithCompanyIdentity: SQL = sql`
  jobs j
  LEFT JOIN company_aliases ca ON ca.variant = j.company
  LEFT JOIN company_kinds   ck ON ck.company = COALESCE(ca.canonical, j.company)`

/** Canonical employer name; safe to GROUP BY. */
export const canonicalCompany: SQL<string> = sql`COALESCE(ca.canonical, j.company)`

/** Party kind, defaulting to employer when unclassified. */
export const companyKind: SQL<string> = sql`COALESCE(ck.kind, 'employer')`

/** `AND` fragment restricting to real employers, or empty to include everyone. */
export function employerFilter(includeNonEmployers = false): SQL {
  return includeNonEmployers ? sql`` : sql` AND ${companyKind} = 'employer'`
}

/**
 * Canonical name for a bare `jobs` query that has no alias join — used by
 * endpoints that only need the name, not the kind.
 */
export function canonicalOf(companyCol: SQL | string): SQL<string> {
  const col = typeof companyCol === 'string' ? sql.raw(companyCol) : companyCol
  return sql`COALESCE((SELECT ca2.canonical FROM company_aliases ca2 WHERE ca2.variant = ${col}), ${col})`
}
