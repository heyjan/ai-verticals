#!/usr/bin/env python3
"""Head-to-head: fuzzy rule vs fuzzy+model, on the real pair distribution.

Answers the only question that decides whether a trained model earns its
place: on the pairs production actually meets, how many merges does the model
add on top of the fuzzy rule, and are those merges right?

Two modes, usually run together:

  volume  — over every intra-company candidate pair in the DB, count merges by
            fuzzy alone vs fuzzy+model, and list what the model adds. This is
            the measurement that showed the 2026-06 model lifting merges by
            63.6% while collapsing seniority levels.

  scored  — if LLM verdicts are supplied, score both matchers against them:
            precision, recall and the disagreements worth eyeballing.

Usage (scrapers image, data mounted):
    python -m scrapers.dedup_eval --jobs data/processed/db_jobs.json \
        --model data/models/dedup_model.joblib \
        [--candidates data/processed/dedup_candidates.json \
         --judged data/processed/dedup_judged.json]
"""

import argparse
import json
from pathlib import Path

from .dedup import build_match_fn
from .dedup.candidates import intra_company_pairs
from .dedup.fuzzy import is_duplicate
from .dedup.text import seniority_rank


def volume_report(jobs: list[dict], model_path: str, show: int) -> None:
    match_fn, desc = build_match_fn(model_path)
    print(f"matcher: {desc}\n")

    pairs = intra_company_pairs(jobs)
    fuzzy_only = model_extra = both = 0
    extras = []
    for a, b in pairs:
        f = is_duplicate(a, b)
        m = match_fn(a, b)
        if f and m:
            both += 1
        elif f and not m:
            fuzzy_only += 1
        elif m and not f:
            model_extra += 1
            extras.append((a, b))

    fuzzy_total = both + fuzzy_only
    print(f"intra-company candidate pairs   : {len(pairs):,}")
    print(f"merged by fuzzy rule            : {fuzzy_total:,}")
    print(f"ADDITIONAL merges from the model: {model_extra:,}")
    if fuzzy_total:
        print(f"→ model lifts merges by {model_extra / fuzzy_total * 100:.1f}%")

    sen_bad = sum(1 for a, b in extras if seniority_rank(a["title"]) != seniority_rank(b["title"]))
    if extras:
        print(f"\nof the {len(extras)} extra merges, {sen_bad} join DIFFERENT seniority levels "
              f"({sen_bad / len(extras) * 100:.0f}%) — these are near-certainly wrong")

    for a, b in extras[:show]:
        flag = "SENIORITY" if seniority_rank(a["title"]) != seniority_rank(b["title"]) else "         "
        print(f"\n  {flag}  {a['company'][:40]} | {a['city'][:18]}")
        print(f"    [{a['id']:>6}] {a['title'][:64]}")
        print(f"    [{b['id']:>6}] {b['title'][:64]}")


def scored_report(candidates_path: str, judged_path: str, model_path: str, show: int) -> None:
    cands = {c["id"]: c for c in json.loads(Path(candidates_path).read_text(encoding="utf-8"))}
    verdicts = json.loads(Path(judged_path).read_text(encoding="utf-8"))
    match_fn, desc = build_match_fn(model_path)

    rows = []
    for v in verdicts:
        c = cands.get(v["pair_id"])
        if c is None:
            continue
        a, b = c["a"], c["b"]
        rows.append((c, bool(v["duplicate"]), is_duplicate(a, b), match_fn(a, b), v))

    def score(name: str, idx: int) -> None:
        tp = sum(1 for r in rows if r[idx] and r[1])
        fp = sum(1 for r in rows if r[idx] and not r[1])
        fn = sum(1 for r in rows if not r[idx] and r[1])
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        print(f"  {name:<18} precision={prec*100:5.1f}%  recall={rec*100:5.1f}%  F1={f1*100:5.1f}%  "
              f"(tp={tp} fp={fp} fn={fn})")

    print(f"\nscored against {len(rows):,} LLM verdicts "
          f"({sum(1 for r in rows if r[1]):,} judged duplicates) — matcher: {desc}")
    score("fuzzy only", 2)
    score("fuzzy + model", 3)

    disagree = [r for r in rows if r[2] != r[3]]
    print(f"\nfuzzy/model disagreements: {len(disagree):,} (the pairs worth your review)")
    for c, truth, f, m, v in disagree[:show]:
        who = "model says dup" if m and not f else "fuzzy says dup"
        ok = "agrees with judge" if (m if m != f else f) == truth else "CONTRADICTS judge"
        print(f"\n  {who} / {ok}  [judge: {'dup' if truth else 'not dup'} — {v.get('reason','')}]")
        print(f"    [{c['a']['id']:>6}] {c['a']['title'][:58]} @ {c['a']['company'][:30]}")
        print(f"    [{c['b']['id']:>6}] {c['b']['title'][:58]} @ {c['b']['company'][:30]}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Evaluate the dedup matcher")
    ap.add_argument("--jobs", help="JSON array of DB jobs for the volume report")
    ap.add_argument("--model", default="data/models/dedup_model.joblib")
    ap.add_argument("--candidates")
    ap.add_argument("--judged")
    ap.add_argument("--show", type=int, default=12)
    args = ap.parse_args()

    if args.jobs:
        jobs = [j for j in json.loads(Path(args.jobs).read_text(encoding="utf-8"))
                if (j.get("title") or "").strip() and (j.get("company") or "").strip()]
        volume_report(jobs, args.model, args.show)

    if args.judged and args.candidates:
        scored_report(args.candidates, args.judged, args.model, args.show)


if __name__ == "__main__":
    main()
