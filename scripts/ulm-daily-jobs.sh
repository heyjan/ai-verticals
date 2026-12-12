#!/usr/bin/env bash
# ulm-daily-jobs.sh — emit newly-seen AI job listings in Ulm (+~50km) and
# full-remote roles from the ai-verticals postgres DB into a markdown file.
#
# "New" = jobs whose first_seen_at falls within the lookback window (default
# 24h). The scrape pipelines run the previous evening (20:00 / 22:00 Berlin),
# so a 09:00 run picks up everything imported since the last run. Runs are
# idempotent per day: re-running the same day overwrites that day's section.
#
# Env overrides:
#   LOOKBACK_HOURS  window for "new" listings (default 24)
#   OUT             output markdown file (default ~/ai-verticals-ulm-jobs.md)
#   PG_CONTAINER    postgres container name (default ai-verticals-postgres-1)
set -euo pipefail

LOOKBACK_HOURS="${LOOKBACK_HOURS:-24}"
OUT="${OUT:-$HOME/ai-verticals-ulm-jobs.md}"
PG_CONTAINER="${PG_CONTAINER:-ai-verticals-postgres-1}"

# Cities within ~50km of Ulm that appear (or plausibly will appear) in the
# free-text `city` column. The DB has no geo coordinates, so radius = this
# curated allow-list. Neckarsulm is deliberately excluded (~90km, near
# Heilbronn). Match is exact on `city`; add names here as new ones surface.
NEARBY="'Ulm','Neu-Ulm','Senden','Illertissen','Günzburg','Langenau',\
'Blaubeuren','Ehingen','Laupheim','Biberach an der Riß','Biberach',\
'Heidenheim','Heidenheim an der Brenz','Geislingen','Geislingen an der Steige',\
'Weißenhorn','Vöhringen','Memmingen','Dornstadt','Erbach','Dietenheim',\
'Giengen','Giengen an der Brenz','Nersingen','Elchingen','Pfaffenhofen an der Roth'"

# Remote predicate: real remote/home-office signals only. Deliberately NOT
# keying off city='Deutschland'/'Germany' — those are nationwide on-site posts.
REMOTE="location ilike '%remote%' or location ilike '%homeoffice%' \
or location ilike '%home office%' or title ilike '%remote%' or city ilike 'remote'"

DATE_BERLIN="$(TZ=Europe/Berlin date +%F)"

psql() { docker exec -i "$PG_CONTAINER" psql -U jobs -d jobs -At "$@"; }

# One markdown bullet per row. `scope` groups the two buckets; a job matching
# both (e.g. a remote role in Ulm) is counted as Ulm-area.
rows="$(psql -F $'\t' 2>/dev/null <<SQL || true
with nearby as (select unnest(array[${NEARBY}]) as c)
select
  case when city in (select c from nearby) then 'ulm' else 'remote' end as scope,
  '- **' || replace(title,'|','/') || '** — ' || company
    || ' · ' || city
    || case when s.raw is not null then ' · ' || s.raw else '' end
    || ' · _' || source || '_'
    || case when url <> '' then ' — [link](' || url || ')' else ' — _(no link)_' end
from jobs
-- Only employer-stated (or pre-provenance legacy) salaries; estimates hidden.
left join job_salaries s on s.job_id = jobs.id and s.kind in ('employer', 'legacy')
where active
  and first_seen_at >= now() - interval '${LOOKBACK_HOURS} hours'
  and (city in (select c from nearby) or (${REMOTE}))
order by scope, first_seen_at desc;
SQL
)"

ulm_lines="$(printf '%s\n'   "$rows" | awk -F'\t' '$1=="ulm"    {sub(/^[^\t]*\t/,""); print}')"
rem_lines="$(printf '%s\n'   "$rows" | awk -F'\t' '$1=="remote" {sub(/^[^\t]*\t/,""); print}')"
ulm_n="$(printf '%s' "$ulm_lines" | grep -c '^- ' || true)"
rem_n="$(printf '%s' "$rem_lines" | grep -c '^- ' || true)"

# Assemble this run's section in a temp file, then prepend it to OUT so the
# newest day is always on top. Re-running the same day replaces that section.
tmp="$(mktemp)"
{
  echo "## ${DATE_BERLIN} — ${ulm_n} Ulm-area · ${rem_n} remote (last ${LOOKBACK_HOURS}h)"
  echo
  echo "### Ulm + ~50km"
  if [ "$ulm_n" -gt 0 ]; then printf '%s\n' "$ulm_lines"; else echo "_none_"; fi
  echo
  echo "### Full remote"
  if [ "$rem_n" -gt 0 ]; then printf '%s\n' "$rem_lines"; else echo "_none_"; fi
  echo
} > "$tmp"

if [ ! -f "$OUT" ]; then
  printf '# AI jobs — Ulm (+50km) & remote\n\n_Auto-generated daily from the ai-verticals DB._\n\n' > "$OUT"
fi

# Drop any existing section for today (idempotent re-runs), then prepend.
header_body="$(sed -n '1,4p' "$OUT")"
rest="$(awk -v d="## ${DATE_BERLIN} " '
  NR<=4{next}
  $0 ~ "^"d {skip=1; next}
  /^## / {skip=0}
  !skip {print}
' "$OUT")"

{ printf '%s\n\n' "$header_body"; cat "$tmp"; printf '%s\n' "$rest"; } > "${OUT}.new"
mv "${OUT}.new" "$OUT"
rm -f "$tmp"

echo "$(date -u +%FT%TZ) wrote ${ulm_n} Ulm-area + ${rem_n} remote to ${OUT}"
