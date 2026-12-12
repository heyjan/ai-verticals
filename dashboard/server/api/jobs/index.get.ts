/**
 * GET /api/jobs
 *
 * Paginated job listing with optional filters.
 */

import { jobSalaries, jobs } from '@ai-job-classifier/db'
import { and, asc, count, eq, ilike, or, sql, type SQL } from 'drizzle-orm'

import { db } from '../../utils/db'
import { isShownSalary } from '../../utils/salary'

export default defineEventHandler(async (event) => {
  const query = getQuery(event)

  const page = Math.max(1, Number(query.page) || 1)
  const limit = Math.min(100, Math.max(1, Number(query.limit) || 20))
  const category = (query.category as string) || ''
  const city = (query.city as string) || ''
  const search = (query.search as string) || ''

  // Live listings only — taken-down jobs are soft-deleted (active=false).
  const filters: SQL[] = [eq(jobs.active, true)]
  if (category) filters.push(eq(jobs.category, category))
  if (city) filters.push(eq(jobs.city, city))
  if (search) {
    const term = `%${search}%`
    const expr = or(ilike(jobs.title, term), ilike(jobs.company, term))
    if (expr) filters.push(expr)
  }
  const where = filters.length ? and(...filters) : undefined

  const [{ value: total }] = await db
    .select({ value: count() })
    .from(jobs)
    .where(where)

  const pages = Math.ceil(total / limit)
  const offset = (page - 1) * limit

  const rows = await db
    .select({
      id: jobs.id,
      source: jobs.source,
      source_id: jobs.sourceId,
      title: jobs.title,
      company: jobs.company,
      location: jobs.location,
      city: jobs.city,
      // Only employer-stated (or legacy) salaries are shown; estimates read as ''.
      salary: sql<string>`COALESCE(${jobSalaries.raw}, '')`,
      job_level: jobs.jobLevel,
      posted_ago: jobs.postedAgo,
      contract_type: jobs.contractType,
      sector: jobs.sector,
      url: jobs.url,
      category: jobs.category,
    })
    .from(jobs)
    .leftJoin(jobSalaries, and(eq(jobSalaries.jobId, jobs.id), isShownSalary))
    .where(where)
    .orderBy(asc(jobs.id))
    .limit(limit)
    .offset(offset)

  return { jobs: rows, total, page, pages }
})
