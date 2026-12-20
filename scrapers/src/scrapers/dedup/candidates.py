#!/usr/bin/env python3
"""Generate labelling candidates from the production pair distribution.

The 2026-06 model was trained on 520 pairs resampled from marginal fuzzy-score
bands. Its cross-validated precision (85.7%) did not survive contact with
production, because production does not draw pairs from that distribution.
This module emits pairs the way the pipeline actually meets them:

  intra_company — blocked on normalized company, past the model's own
                  `candidate()` title gate. This is exactly the set
                  `deduplicate()` / `resolve_db.py` score today.

  cross_company — same city (fuzzily), different company block, and either a
                  near-identical description or a whole-token company-prefix
                  relation. This is the pipeline's blind spot: LinkedIn posts
                  under the parent brand ("Liebherr Group"), Xing under the
                  operating entity ("Liebherr-Werk Ehingen GmbH"), so the two
                  never share a block and are never compared.

City blocking is deliberately loose — keyed on the first *and* last token of
the normalized city, so "Ehingen (Donau)" meets "Ehingen an der Donau" and
"Stadt Heilbronn" meets "Heilbronn". Precision is the matcher's job; blocking
only has to avoid missing things.

Usage (scrapers image, data mounted):
    python -m scrapers.dedup.candidates \
        --jobs data/processed/db_jobs.json \
        --out  data/processed/dedup_candidates.json
"""

import argparse
import itertools
import json
from collections import defaultdict
from pathlib import Path

from rapidfuzz import fuzz

from .features import candidate
from .text import company_prefix_match, normalize, normalize_company, seniority_rank, truncate_words

# Blocks larger than this are aggregator noise (job boards posting thousands
# under one name); pairing them is quadratic and yields little signal.
MAX_COMPANY_BLOCK = 200
MAX_CITY_BLOCK = 3000
# Cross-company pairs need a genuinely similar description to be worth an
# opinion; below this they are simply different jobs in the same town.
DESC_COS_MIN = 0.70
CITY_RATIO_MIN = 60
FIELDS = ("id", "source", "title", "company", "city", "description")


def _rec(j: dict) -> dict:
    return {k: j.get(k) or ("" if k != "id" else 0) for k in FIELDS}


def _signals(a: dict, b: dict, desc_cos: float | None = None) -> dict:
    na, nb = normalize(a["title"]), normalize(b["title"])
    ca, cb = normalize(a.get("city", "")), normalize(b.get("city", ""))
    return {
        "token_sort": round(fuzz.token_sort_ratio(na, nb), 1),
        "token_set": round(fuzz.token_set_ratio(na, nb), 1),
        "company_sort": round(
            fuzz.token_sort_ratio(normalize_company(a["company"]), normalize_company(b["company"])), 1
        ),
        "company_prefix": company_prefix_match(a["company"], b["company"]),
        "city_ratio": round(fuzz.ratio(ca, cb), 1) if (ca and cb) else None,
        "sen_gap": abs(seniority_rank(a["title"]) - seniority_rank(b["title"])),
        "desc_cos": round(desc_cos, 3) if desc_cos is not None else None,
    }


def intra_company_pairs(jobs: list[dict]) -> list[tuple[dict, dict]]:
    """Pairs the production matcher scores today: same company block, past
    the cheap title gate."""
    blocks: dict[str, list[dict]] = defaultdict(list)
    for j in jobs:
        blocks[normalize_company(j.get("company") or "")].append(j)

    out = []
    for key, block in blocks.items():
        if not key or len(block) < 2 or len(block) > MAX_COMPANY_BLOCK:
            continue
        for a, b in itertools.combinations(block, 2):
            if candidate(a, b):
                out.append((a, b))
    return out


def cross_company_pairs(jobs: list[dict], desc_cos_min: float = DESC_COS_MIN) -> list[tuple[dict, dict, float]]:
    """The blind spot: same city (fuzzy), different company block, similar
    description or a company-prefix relation."""
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer

    blocks: dict[str, list[dict]] = defaultdict(list)
    for j in jobs:
        toks = normalize(j.get("city") or "").split()
        if not toks:
            continue
        for key in {toks[0], toks[-1]}:  # loose city blocking, see module doc
            blocks[key].append(j)

    seen: set[tuple[int, int]] = set()
    out: list[tuple[dict, dict, float]] = []

    def consider(a: dict, b: dict, cos: float) -> None:
        if normalize_company(a.get("company") or "") == normalize_company(b.get("company") or ""):
            return  # already covered by the intra-company stream
        ca, cb = normalize(a.get("city") or ""), normalize(b.get("city") or "")
        if fuzz.ratio(ca, cb) < CITY_RATIO_MIN:
            return
        k = (min(a["id"], b["id"]), max(a["id"], b["id"]))
        if k in seen:
            return
        seen.add(k)
        out.append((a, b, cos))

    for key, block in blocks.items():
        n = len(block)
        if n < 2 or n > MAX_CITY_BLOCK:
            continue

        # (1) Description-similar pairs. The similarity matrix is thresholded
        # in numpy and only the surviving indices reach Python — a per-pair
        # loop over a 3000-row block is 4.5M iterations and dominates runtime.
        docs = [normalize(truncate_words(j.get("description") or "", 250)) for j in block]
        if any(docs):
            try:
                X = TfidfVectorizer(min_df=1, sublinear_tf=True).fit_transform(docs)
            except ValueError:
                X = None
            if X is not None:
                for start in range(0, n, 500):  # chunked so memory stays bounded
                    chunk = (X[start : start + 500] @ X.T).toarray()
                    rows, cols = np.nonzero(chunk >= desc_cos_min)
                    for r, c in zip(rows, cols):
                        ia = start + int(r)
                        ib = int(c)
                        if ia < ib:  # upper triangle only, skips self-pairs
                            consider(block[ia], block[ib], float(chunk[r, c]))

        # (2) Company-prefix pairs regardless of description: only names
        # sharing a first token can be prefix-related, so group on it instead
        # of testing all pairs.
        by_first: dict[str, list[dict]] = defaultdict(list)
        for j in block:
            toks = normalize_company(j.get("company") or "").split()
            if toks:
                by_first[toks[0]].append(j)
        for group in by_first.values():
            if len(group) < 2 or len(group) > 60:
                continue
            for a, b in itertools.combinations(group, 2):
                if company_prefix_match(a.get("company") or "", b.get("company") or ""):
                    consider(a, b, 0.0)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Build dedup labelling candidates")
    ap.add_argument("--jobs", required=True, help="JSON array of jobs (id, source, title, company, city, description)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--desc-cos-min", type=float, default=DESC_COS_MIN)
    args = ap.parse_args()

    jobs = json.loads(Path(args.jobs).read_text(encoding="utf-8"))
    jobs = [j for j in jobs if (j.get("title") or "").strip() and (j.get("company") or "").strip()]
    print(f"jobs: {len(jobs):,}")

    intra = intra_company_pairs(jobs)
    print(f"  intra_company candidates : {len(intra):,}")
    cross = cross_company_pairs(jobs, args.desc_cos_min)
    print(f"  cross_company candidates : {len(cross):,}")

    pairs = []
    for a, b in intra:
        pairs.append({"stream": "intra_company", "a": _rec(a), "b": _rec(b), "signals": _signals(a, b)})
    for a, b, cos in cross:
        pairs.append({"stream": "cross_company", "a": _rec(a), "b": _rec(b), "signals": _signals(a, b, cos)})
    for i, p in enumerate(pairs):
        p["id"] = i

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(pairs, ensure_ascii=False), encoding="utf-8")
    print(f"\ntotal candidates: {len(pairs):,} → {args.out}")


if __name__ == "__main__":
    main()
