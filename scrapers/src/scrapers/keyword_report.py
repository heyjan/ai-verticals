#!/usr/bin/env python3
"""Per-keyword yield report for the LinkedIn city scraper.

Answers "which search KEYWORDS earn their requests?" over the scrapes in
data/raw. It reads the raw outputs rather than the DB because the AI filter
(clean.py) drops ~85% of scraped jobs before import, and that noise share per
keyword is exactly what decides whether a keyword stays.

Per keyword:
  ran      cities where the keyword actually ran (keywords stop at the
           per-city cap, so later ones are skipped in big cities)
  capped   cities where it hit the cap, i.e. results were cut off
  pages    search pages requested
  found    unique jobs it returned
  only     jobs no other keyword found
  ai       of `found`, jobs that pass the AI filter
  ai_only  AI-relevant jobs no other keyword found: what removing it loses

Needs scrapes made after search_hits tracking was added (2026-12-14).

Usage (scrapers image, data mounted):
    python -m scrapers.keyword_report                       # all tracked runs
    python -m scrapers.keyword_report --since 2026-12-15    # runs from that date
"""

import argparse
import glob
import json
import re
from collections import defaultdict
from pathlib import Path

from .clean import is_ai_relevant

RUN_RE = re.compile(r"linkedin_cities_(\d{8}_\d{6})\.json$")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw-dir", default="data/raw")
    ap.add_argument("--since", default="", help="Only runs on/after YYYY-MM-DD")
    args = ap.parse_args()
    since = args.since.replace("-", "")

    found: dict[str, set[str]] = defaultdict(set)       # keyword -> job ids
    relevant: set[str] = set()
    effort = defaultdict(lambda: {"ran": 0, "capped": 0, "pages": 0})
    runs = 0

    for path in sorted(glob.glob(f"{args.raw_dir}/linkedin_cities_*.json")):
        m = RUN_RE.search(path)
        if not m or m.group(1)[:8] < since:
            continue  # partial/log files, or before --since
        jobs = json.loads(Path(path).read_text(encoding="utf-8"))
        if not any(j.get("search_hits") for j in jobs):
            continue  # scraped before tracking existed
        runs += 1
        for j in jobs:
            jid = f"{m.group(1)}:{j['job_id']}"   # per run: a re-find counts again
            if is_ai_relevant(j.get("title", ""), j.get("description", ""))[0]:
                relevant.add(jid)
            for h in j.get("search_hits", []):
                found[h["keyword"]].add(jid)
        progress = Path(path).with_name(f"linkedin_cities_progress_{m.group(1)}.jsonl")
        if progress.exists():
            for line in progress.read_text(encoding="utf-8").splitlines():
                ev = json.loads(line)
                if ev.get("event") != "city_done":
                    continue
                for kw, ks in (ev["stats"].get("keywords") or {}).items():
                    effort[kw]["ran"] += 1
                    effort[kw]["capped"] += bool(ks.get("capped"))
                    effort[kw]["pages"] += ks.get("pages", 0)

    if not runs:
        print("No tracked runs found (search_hits missing).")
        return

    print(f"{runs} run(s) from {args.raw_dir}" + (f" since {args.since}" if args.since else ""))
    head = f"{'keyword':<10} {'ran':>5} {'capped':>6} {'pages':>6} {'found':>6} {'only':>5} {'ai':>5} {'ai%':>5} {'ai_only':>7}"
    print(head)
    print("-" * len(head))
    for kw in sorted(found, key=lambda k: -len(found[k] & relevant)):
        ids = found[kw]
        others = set().union(*(found[k] for k in found if k != kw))
        only = ids - others
        ai = ids & relevant
        e = effort[kw]
        print(f"{kw:<10} {e['ran']:>5} {e['capped']:>6} {e['pages']:>6} {len(ids):>6} "
              f"{len(only):>5} {len(ai):>5} {100 * len(ai) / max(len(ids), 1):>4.0f}% {len(only & relevant):>7}")


if __name__ == "__main__":
    main()
