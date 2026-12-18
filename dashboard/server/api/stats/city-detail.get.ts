/**
 * GET /api/stats/city-detail?city=...
 *
 * Returns salary statistics for a given city.
 */

import { jobSalaries, jobs } from '@ai-job-classifier/db'
import { and, eq, inArray, isNotNull, sql } from 'drizzle-orm'

import { cityNames } from '../../utils/cityNames'
import { db } from '../../utils/db'
import { isShownSalary } from '../../utils/salary'

export default defineEventHandler(async (event) => {
  const query = getQuery(event)
  const city = typeof query.city === 'string' ? query.city.trim() : ''
  if (!city) return { error: 'city parameter required' }

  const rows = await db
    .select({
      minAmount: jobSalaries.minAmount,
      maxAmount: jobSalaries.maxAmount,
      period: jobSalaries.period,
      title: jobs.title,
      // Show the employer under its canonical name so the same firm is not
      // listed twice in one city under two scraped spellings.
      company: sql<string>`COALESCE(
        (SELECT ca.canonical FROM company_aliases ca WHERE ca.variant = ${jobs.company}), ${jobs.company}
      )`,
      url: jobs.url,
      category: jobs.category,
    })
    .from(jobs)
    .innerJoin(jobSalaries, eq(jobSalaries.jobId, jobs.id))
    .where(
      and(
        eq(jobs.active, true),
        inArray(sql`lower(trim(${jobs.city}))`, cityNames(city)),
        isShownSalary,
        eq(jobSalaries.currency, 'EUR'),
        isNotNull(jobSalaries.minAmount),
      ),
    )

  if (!rows.length) return { city, salaries: [], count: 0 }

  const internPattern = /\b(trainee|internship|intern|praktik)/i
  const parsed: {
    low: number
    high: number
    title: string
    company: string
    url: string
    category: string
  }[] = []

  for (const row of rows) {
    try {
      if (internPattern.test(row.title || '')) continue
      if (row.period === 'hour') continue
      const factor = row.period === 'month' ? 12 : 1
      const low = row.minAmount! * factor
      const high = (row.maxAmount ?? row.minAmount!) * factor
      if (low >= 30000 && high >= 30000) {
        parsed.push({
          low: Math.round(low),
          high: Math.round(high),
          title: row.title || '',
          company: row.company || '',
          url: row.url || '',
          category: row.category || '',
        })
      }
    } catch {}
  }

  if (!parsed.length) return { city, salaries: [], count: 0 }

  parsed.sort((a, b) => a.low - b.low)

  const lows = parsed.map(s => s.low)
  const highs = parsed.map(s => s.high)
  const median = (arr: number[]) => {
    const sorted = [...arr].sort((a, b) => a - b)
    const mid = Math.floor(sorted.length / 2)
    const upper = sorted[mid]
    if (upper === undefined) throw new Error('Expected non-empty salary sample')
    return sorted.length % 2 ? upper : ((sorted[mid - 1] ?? upper) + upper) / 2
  }

  return {
    city,
    count: parsed.length,
    min: Math.min(...lows),
    max: Math.max(...highs),
    avgLow: Math.round(lows.reduce((s, v) => s + v, 0) / lows.length),
    avgHigh: Math.round(highs.reduce((s, v) => s + v, 0) / highs.length),
    medianLow: median(lows),
    medianHigh: median(highs),
    ranges: parsed,
  }
})
