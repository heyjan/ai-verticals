import { jobSalaries, SHOWN_SALARY_KINDS } from '@ai-job-classifier/db'
import { inArray, sql } from 'drizzle-orm'

/**
 * Display rule for salaries: only employer-stated figures, plus the legacy
 * ones imported before provenance was tracked. Portal estimates (Xing
 * SalaryEstimate, Glassdoor estimates) and unlabelled figures are stored in
 * job_salaries but never shown. See the job_salaries comment in db/schema.ts.
 */
export const isShownSalary = inArray(jobSalaries.kind, [...SHOWN_SALARY_KINDS])

/** Same rule for hand-written SQL that aliases job_salaries as `s`. */
export const SHOWN_SALARY_KINDS_SQL = sql.raw(
  SHOWN_SALARY_KINDS.map((k) => `'${k}'`).join(', '),
)
