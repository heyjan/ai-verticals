/**
 * Shared DeepSeek client + model pin.
 *
 * DeepSeek retired the `deepseek-chat` / `deepseek-reasoner` aliases with the
 * V4 release (cutoff 2026-07-24 15:59 UTC). Enforcement was switched on for
 * ~48h and took the daily categorize step down on 2026-07-24..26 with
 * `400 The supported API model names are deepseek-v4-pro or deepseek-v4-flash`.
 * The alias currently soft-routes to deepseek-v4-flash again, but it is past
 * its published retirement date and can be withdrawn without notice — and
 * while it routes, the responses come from a *different model* than the one
 * requested, with no record of which.
 *
 * So the model is pinned explicitly, in one place. Override via DEEPSEEK_MODEL
 * (e.g. `deepseek-v4-pro`) without touching source or rebuilding the image.
 */

import { config } from 'dotenv'
import OpenAI from 'openai'

// Loaded here as well as in each entrypoint: ES imports evaluate before the
// importing module's body, so MODEL would otherwise be read before the
// entrypoint's own config() call has populated process.env.
config({ path: '.env' })

export const DEEPSEEK_BASE_URL = 'https://api.deepseek.com'

/** The model every classifier script talks to. */
export const MODEL = process.env.DEEPSEEK_MODEL ?? 'deepseek-v4-flash'

/**
 * Truncate to `n` UTF-16 code units without splitting a character.
 *
 * `String.prototype.slice` counts code units, so cutting inside a surrogate
 * pair — i.e. any emoji — leaves a lone surrogate. `JSON.stringify` then emits
 * an unpaired `\udXXX`, which is not valid JSON, and DeepSeek rejects the
 * entire request body (`400 ... unexpected end of hex escape`). This took the
 * categorize step down for four runs on 2026-08-03..05 over a single listing.
 *
 * Postgres rejects unpaired surrogates on write, so every string reaching us
 * is well-formed and the cut point is the only place one can be created —
 * dropping a trailing high surrogate is therefore sufficient, and costs one
 * regex test rather than a full code-point walk of the source string.
 */
export function truncate(text: string | null | undefined, n: number): string {
  return descWindow(text, 0, n)
}

/**
 * The slice of a description actually worth showing the model.
 *
 * Measured 2026-08-05: of the postings categorize hard-deleted as non-AI,
 * 91% had no AI/ML signal in the first 600 characters — and for 53% the
 * signal sat *beyond* it. Large employers open with several hundred
 * characters of "About us" copy, so a head-anchored window feeds the model
 * marketing and hides the role. Skipping the intro lands on the actual
 * responsibilities and requirements.
 *
 * `start` is pulled back when the description is too short to honour it, so
 * a brief posting still yields its final `len` characters rather than "".
 * Both ends are surrogate-trimmed — slicing at an offset can begin on a lone
 * low surrogate just as easily as it can end on a lone high one.
 */
export function descWindow(text: string | null | undefined, start: number, len: number): string {
  const s = text || ''
  const from = Math.min(start, Math.max(0, s.length - len))
  let cut = s.slice(from, from + len)
  if (/^[\uDC00-\uDFFF]/.test(cut)) cut = cut.slice(1)
  if (/[\uD800-\uDBFF]$/.test(cut)) cut = cut.slice(0, -1)
  return cut
}

/**
 * True for errors that will fail identically however often they are retried:
 * a 4xx that is not rate-limiting (bad request, auth, missing model). Callers
 * use this to skip a poisoned batch immediately instead of spending the retry
 * budget on a guaranteed failure.
 */
export function isDeterministic(err: unknown): boolean {
  const status = (err as { status?: number } | null)?.status
  return status !== undefined && status >= 400 && status < 500 && status !== 429
}

/**
 * DeepSeek-specific request extras, spread into every chat call.
 *
 * V4 models think by default, and `max_tokens` is a shared budget: reasoning
 * is spent first, so a batch that reasons past the limit returns HTTP 200 with
 * `finish_reason=length` and an EMPTY body. That is the "empty response" that
 * broke categorize, classify and the dedup judge in three separate ways.
 *
 * The retired `deepseek-chat` alias routed to V4-Flash *non-thinking*, so
 * pinning to `deepseek-v4-flash` on 2026-08-05 silently switched these jobs
 * into thinking mode. Measured on a trivial prompt: 95 reasoning + 6 content
 * tokens with thinking, 5 tokens total without — ~20x the billed output for
 * rule-following classification that never needed it.
 *
 * Set DEEPSEEK_THINKING=1 to turn it back on for a run where the extra
 * deliberation is worth paying for.
 *
 * Typed as Record<string, unknown> deliberately: spreading (rather than naming
 * the property inline) is what stops the SDK's excess-property check from
 * rejecting a provider-specific field.
 */
export const REQUEST_EXTRAS: Record<string, unknown> =
  process.env.DEEPSEEK_THINKING === '1' ? {} : { thinking: { type: 'disabled' } }

export function createClient(tag: string): OpenAI {
  const apiKey = process.env.DEEPSEEK_API_KEY
  if (!apiKey) {
    console.error(`[${tag}] Missing DEEPSEEK_API_KEY in .env`)
    process.exit(1)
  }
  return new OpenAI({ baseURL: DEEPSEEK_BASE_URL, apiKey })
}

/**
 * Fail fast when the pinned model is no longer served.
 *
 * One cheap GET /models at startup turns the next retirement into a clear
 * startup error instead of a mid-run 400 that strands a partial batch and
 * gets swallowed by `make categorize || log WARNING` in the daily scripts.
 */
export async function assertModelAvailable(client: OpenAI, tag: string): Promise<void> {
  let available: string[]
  try {
    const res = await client.models.list()
    available = res.data.map((m) => m.id)
  } catch (err) {
    // A reachability problem is not a model problem — let the run proceed and
    // fail on the real call, which has retries.
    console.warn(`[${tag}] could not list models (${err instanceof Error ? err.message : err}); continuing`)
    return
  }

  if (!available.includes(MODEL)) {
    console.error(
      `[${tag}] DEEPSEEK_MODEL='${MODEL}' is not served by DeepSeek. ` +
        `Available: ${available.join(', ')}. Set DEEPSEEK_MODEL in .env to one of these.`,
    )
    process.exit(1)
  }
  console.log(`[${tag}] model: ${MODEL}`)
}
