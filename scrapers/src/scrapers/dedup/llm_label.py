#!/usr/bin/env python3
"""Label dedup candidate pairs with DeepSeek V4-Flash.

Produces the supervision the 2026-06 model never had: it was fit on 23
positives, which is too few to estimate recall (measured 26.1%) or to make a
precision estimate transfer. The judge is asked the one question that matters
— *are these two postings the same opening?* — and its verdicts become both
training labels and a regression set.

The prompt encodes the failure modes found by measuring the deployed model on
real data (see reports/incident-2026-08-05-*.md): seniority collapsed
("Junior ML Engineer" merged into "ML Engineer"), and shared boilerplate
templates treated as evidence of sameness.

Idempotent: existing verdicts in --out are kept and their pairs skipped, so a
run can be interrupted and resumed, or extended after new candidates appear.

Usage (scrapers image, data mounted, DEEPSEEK_API_KEY in env):
    python -m scrapers.dedup.llm_label \
        --candidates data/processed/dedup_candidates.json \
        --out        data/processed/dedup_judged.json
"""

import argparse
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

from .text import truncate_words

BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-flash")
DESC_WORDS = 120
BATCH = 8
MAX_RETRIES = 3

SYSTEM_PROMPT = """You judge whether two German/English job postings, scraped from LinkedIn, Xing and Glassdoor, are THE SAME job opening reposted — not merely similar jobs.

Answer duplicate=true when the two rows are one opening appearing twice. Strong evidence:
- Same employer group written differently: a parent brand on one platform and the legal operating entity on the other ("Liebherr Group" vs "Liebherr-Werk Ehingen GmbH", "1&1" vs "1&1 Telecommunication SE", "NXP Semiconductors" vs "DE63 NXP Semiconductors Germany GmbH"). This is normal and expected across platforms.
- Same city written differently ("Ehingen (Donau)" vs "Ehingen an der Donau", "Frankfurt" vs "Frankfurt am Main").
- Title differing only by gender markers (m/w/d), language, punctuation, or a trailing location clause.
- A job board or agency reposting an employer's advert verbatim.

Answer duplicate=false when they are distinct openings, even if the text is near-identical:
- DIFFERENT SENIORITY IS A DIFFERENT JOB. "Junior X" vs "X", "X Manager" vs "X Senior Manager", "Werkstudent X" vs "X" are NOT duplicates. This is the single most common mistake — be strict.
- Different role or specialisation, even within one team: "AI Engineer" vs "AI Agent Developer", "Data Scientist" vs "Azure DevOps Engineer", "Vertrieb" vs "Cybersecurity".
- One employer using ONE boilerplate description across several genuinely different openings. Judge the TITLES when descriptions are identical company boilerplate.
- The same role advertised for different countries or sites.

If the evidence is genuinely balanced, answer duplicate=false and give confidence <= 0.5 — a wrong merge destroys a real listing, a missed merge only leaves a duplicate.

Return strict JSON, one entry per pair given:
{"verdicts":[{"pair_id":<int>,"duplicate":<bool>,"confidence":<0.0-1.0>,"reason":"<max 15 words>"}]}"""


def _render(p: dict) -> str:
    a, b = p["a"], p["b"]
    s = p.get("signals", {})
    return (
        f"[pair_id={p['id']}]\n"
        f"  A: title={a['title']!r} company={a['company']!r} city={a['city']!r} source={a['source']!r}\n"
        f"     {truncate_words(a['description'], DESC_WORDS)}\n"
        f"  B: title={b['title']!r} company={b['company']!r} city={b['city']!r} source={b['source']!r}\n"
        f"     {truncate_words(b['description'], DESC_WORDS)}\n"
        f"  signals: title_token_sort={s.get('token_sort')} desc_cosine={s.get('desc_cos')} "
        f"seniority_gap={s.get('sen_gap')} company_prefix_related={s.get('company_prefix')}"
    )


def judge_batch(client: httpx.Client, api_key: str, batch: list[dict]) -> list[dict]:
    body = {
        "model": MODEL,
        "response_format": {"type": "json_object"},
        "temperature": 0.0,
        "max_tokens": 3000,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "Pairs:\n\n" + "\n\n".join(_render(p) for p in batch)},
        ],
    }
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = client.post(
                f"{BASE_URL}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=body,
                timeout=180.0,
            )
            if r.status_code == 429 or r.status_code >= 500:
                raise httpx.HTTPError(f"retryable status {r.status_code}")
            if r.status_code >= 400:
                # Deterministic: retrying reproduces it. Skip the batch.
                print(f"  [judge] non-retryable {r.status_code}: {r.text[:200]}")
                return []
            choice = r.json()["choices"][0]
            content = (choice["message"].get("content") or "").strip()
            if not content:
                # Seen in practice on ~1 batch in 3: a 200 with an empty body,
                # usually alongside finish_reason=length. Retry, then split.
                raise ValueError(f"empty content (finish_reason={choice.get('finish_reason')})")
            verdicts = json.loads(content).get("verdicts", [])
            if not isinstance(verdicts, list):
                raise ValueError("verdicts not a list")
            return verdicts
        except Exception as e:  # transport, 5xx, malformed JSON, empty body
            if attempt == MAX_RETRIES:
                if len(batch) > 1:
                    # Split rather than lose the batch: a single oversized or
                    # awkward pair should not cost the other seven.
                    mid = len(batch) // 2
                    print(f"  [judge] batch of {len(batch)} failed ({e}); splitting")
                    return (judge_batch(client, api_key, batch[:mid])
                            + judge_batch(client, api_key, batch[mid:]))
                print(f"  [judge] giving up on pair {batch[0]['id']}: {e}")
                return []
            time.sleep(2 * attempt)
    return []


def main() -> None:
    ap = argparse.ArgumentParser(description="Label dedup candidates with DeepSeek")
    ap.add_argument("--candidates", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=0, help="Only judge the first N unjudged pairs (0 = all)")
    ap.add_argument("--batch", type=int, default=BATCH)
    ap.add_argument("--workers", type=int, default=6, help="Concurrent requests (429s are retried with backoff)")
    ap.add_argument("--stream", choices=("intra_company", "cross_company"),
                    help="Judge only one candidate stream (they are ordered intra-first, so a plain "
                         "--limit never reaches the cross-company set)")
    args = ap.parse_args()

    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("[judge] DEEPSEEK_API_KEY is not set")

    pairs = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
    byid = {p["id"]: p for p in pairs}

    out_path = Path(args.out)
    judged: dict[int, dict] = {}
    if out_path.exists():
        for v in json.loads(out_path.read_text(encoding="utf-8")):
            judged[v["pair_id"]] = v
        print(f"[judge] resuming — {len(judged):,} verdicts already on disk")

    todo = [p for p in pairs if p["id"] not in judged]
    if args.stream:
        todo = [p for p in todo if p["stream"] == args.stream]
    if args.limit:
        todo = todo[: args.limit]
    batches = [todo[i : i + args.batch] for i in range(0, len(todo), args.batch)]
    print(f"[judge] model={MODEL}  pairs to judge: {len(todo):,}  "
          f"({len(batches)} batches of {args.batch}, {args.workers} workers)")

    lock = threading.Lock()

    def flush() -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(out_path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(sorted(judged.values(), key=lambda v: v["pair_id"]), ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        tmp.replace(out_path)  # atomic, so an interrupted run never truncates verdicts

    done = 0
    with httpx.Client(limits=httpx.Limits(max_connections=args.workers * 2)) as client:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(judge_batch, client, api_key, b): b for b in batches}
            for fut in as_completed(futures):
                batch = futures[fut]
                verdicts = fut.result()
                got = 0
                with lock:
                    for v in verdicts:
                        pid = v.get("pair_id")
                        if pid in byid and isinstance(v.get("duplicate"), bool):
                            v["stream"] = byid[pid]["stream"]
                            judged[pid] = v
                            got += 1
                    done += len(batch)
                    n = done
                    if n % (args.batch * 20) < args.batch:
                        flush()
                print(f"  [{n:>6}/{len(todo)}] labelled {got}/{len(batch)}", flush=True)

    flush()
    dups = sum(1 for v in judged.values() if v["duplicate"])
    print(f"\n[judge] verdicts: {len(judged):,}  duplicates: {dups:,} ({dups / max(len(judged), 1) * 100:.1f}%)")
    for stream in ("intra_company", "cross_company"):
        sub = [v for v in judged.values() if v.get("stream") == stream]
        if sub:
            d = sum(1 for v in sub if v["duplicate"])
            print(f"  {stream:<15} {len(sub):>6,} judged  {d:>5,} duplicates ({d / len(sub) * 100:.1f}%)")
    print(f"→ {args.out}")


if __name__ == "__main__":
    main()
