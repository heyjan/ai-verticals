#!/usr/bin/env python3
"""Text normalization helpers shared across the dedup pipeline.

Kept dependency-free (stdlib only) so any module — feature extraction,
the fuzzy fallback, the merge step — can import it without pulling in
rapidfuzz or scikit-learn.
"""

import re
import unicodedata

# Company-suffix tokens stripped before comparison so "ACME GmbH" and
# "ACME AG" block together.
_COMPANY_SUFFIXES = (
    "gmbh", "ag", "se", "inc", "ltd", "co kg", "mbh", "e v", "kg", "ohg",
    "ug", "corp", "corporation", "llc", "group", "holding", "deutschland",
    "germany", "europe", "eu",
)

# Gender markers — (m/w/d), (w/m/x), "all genders", and *in / :in star forms.
_GENDER = re.compile(
    r"\(?\s*[mwfdx](?:\s*[/|]\s*[mwfdx]){1,2}\s*\)?"
    r"|\(\s*all\s+genders?\s*\)"
    r"|\b[a-zäöü]+[*:/]innen?\b",
    re.IGNORECASE,
)
# Leading seniority qualifier in parens, e.g. "(Junior) ", "(Senior) ".
_SENIORITY_PAREN = re.compile(r"\((junior|senior|lead|principal)\)", re.IGNORECASE)


# Invisible formatting characters that scraped markup carries through: soft
# hyphens (U+00AD) from justified HTML, zero-width spaces/joiners, and BOMs.
# They must be DELETED, not replaced — the punctuation pass below turns them
# into spaces, which shatters a word into fragments: "RW­TH Aa­chen"
# normalized to "rw th aa chen", so its blocking key became "rw" and it could
# never match "RWTH Aachen". 56 company names carried these.
_INVISIBLE = dict.fromkeys(map(ord, "­​‌‍⁠﻿"), None)


def normalize(text: str) -> str:
    """Lowercase, strip accents and invisible marks, drop punctuation."""
    if not text:
        return ""
    text = text.translate(_INVISIBLE)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(
        c for c in text
        if not unicodedata.combining(c) and unicodedata.category(c) != "Cf"
    )
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_company(name: str) -> str:
    """Normalize a company name and strip legal-form suffixes (GmbH, AG…)."""
    n = normalize(name)
    for suffix in _COMPANY_SUFFIXES:
        n = re.sub(rf"\b{suffix}\b", "", n)
    return re.sub(r"\s+", " ", n).strip()


def extract_city(location: str) -> str:
    """Pull the city from a location string (first comma-separated part)."""
    if not location:
        return ""
    return location.split(",")[0].strip()


def clean_title(title: str) -> str:
    """Strip gender/seniority noise from a title, then normalize().

    Used as a second title view alongside the raw normalized title — the
    benchmark showed gender-stripped token_set is the single strongest
    learned feature for separating true dups from role-distinct titles.
    """
    t = _GENDER.sub(" ", title or "")
    t = _SENIORITY_PAREN.sub(" ", t)
    return normalize(t)


# Seniority ---------------------------------------------------------------
# The model's top-3 feature is `clean_sort`, computed on gender/seniority-
# stripped titles — so it was trained blind to level and duly merged "Junior
# Machine Learning Engineer" into "Machine Learning Engineer". Level is a
# role-defining attribute, not noise, so it gets its own explicit signal.
# Unspecified maps to MID: "Junior X" vs "X" must read as a gap, since that
# is exactly the pair that was being collapsed.
_SENIORITY_PATTERNS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (0, ("praktikum", "praktikant", "intern", "internship", "werkstudent",
         "working student", "studentische", "trainee", "ausbildung", "azubi",
         "abschlussarbeit", "bachelorarbeit", "masterarbeit", "bachelorand",
         "masterand", "thesis", "dhbw", "duales studium", "dual student",
         "doktorand", "phd", "graduate program")),
    (1, ("junior", "entry level", "einsteiger", "berufseinsteiger")),
    (3, ("senior", "erfahren")),
    (4, ("lead", "leitung", "principal", "staff", "expert", "teamlead",
         "team lead", "architect")),
    (5, ("head of", "director", "vice president", "vp ", "chief", "cto", "cio")),
)
SENIORITY_MID = 2


def seniority_rank(title: str) -> int:
    """Coarse level of a job title: 0=student … 5=executive, 2=unspecified.

    Scans most-senior-first so "Senior Werkstudent" style collisions resolve
    to the more specific end, and matches on the normalized title so
    punctuation and casing do not matter.
    """
    n = f" {normalize(title)} "
    for rank, needles in reversed(_SENIORITY_PATTERNS):
        for needle in needles:
            if f" {needle.strip()} " in n or n.strip().startswith(f"{needle.strip()} "):
                return rank
    return SENIORITY_MID


# Country ------------------------------------------------------------------
# DACH is three markets, not one. An Austrian or Swiss posting is a distinct
# listing even when the employer and title are identical, so it must never be
# merged into the German one. Only ~10% of rows name a country in `location`,
# so the city carries most of the signal.
#
# Deliberately conservative: an unknown country never blocks a merge, and an
# ambiguous location naming several countries resolves to unknown. Names that
# exist in more than one country (Baden, Höchst, Brugg) are left out entirely.
_AT_CITIES = frozenset({
    "wien", "graz", "linz", "salzburg", "innsbruck", "klagenfurt", "villach",
    "wels", "sankt polten", "st polten", "dornbirn", "bregenz", "nenzing",
    "hagenberg", "leoben", "steyr", "wiener neustadt", "eisenstadt", "kufstein",
    "osterreich", "austria",
})
_CH_CITIES = frozenset({
    "zurich", "zuerich", "basel", "bern", "genf", "geneve", "geneva", "lausanne",
    "winterthur", "zug", "luzern", "st gallen", "sankt gallen", "lugano", "biel",
    "thun", "chur", "schaffhausen", "neuchatel", "fribourg", "sion", "aarau",
    "wittenbach", "kreuzlingen", "berneck", "uzwil", "aadorf", "teufen",
    "bussnang", "tagerwilen", "wil sankt gallen", "thurgau", "appenzell",
    "schweiz", "switzerland", "suisse",
})
_COUNTRY_PATTERNS = (
    ("AT", ("osterreich", "oesterreich", "austria")),
    ("CH", ("schweiz", "switzerland", "suisse", "svizzera")),
    ("DE", ("deutschland", "germany")),
)


def country_of(job: dict) -> str | None:
    """Best-effort country for a posting: 'DE', 'AT', 'CH', or None.

    `location` wins when it names exactly one country; a string naming several
    (e.g. "Deutschland, Schweiz") is ambiguous and yields None. Otherwise the
    normalized city is looked up in the curated AT/CH sets — everything else
    is left unknown rather than assumed German.
    """
    loc = normalize(job.get("location") or "")
    hits = {code for code, needles in _COUNTRY_PATTERNS if any(n in loc for n in needles)}
    if len(hits) == 1:
        return hits.pop()

    city = normalize(job.get("city") or "")
    if city in _AT_CITIES:
        return "AT"
    if city in _CH_CITIES:
        return "CH"
    return None


def different_countries(a: dict, b: dict) -> bool:
    """True only when both sides resolve to a country and they disagree."""
    ca, cb = country_of(a), country_of(b)
    return ca is not None and cb is not None and ca != cb


def company_prefix_match(a: str, b: str) -> bool:
    """True when one normalized company name is a whole-token prefix of the
    other — the "Liebherr Group" / "Liebherr-Werk Ehingen GmbH" pattern that
    LinkedIn (parent brand) and Xing (legal entity) produce for the same job.
    """
    ta, tb = normalize_company(a).split(), normalize_company(b).split()
    if not ta or not tb:
        return False
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return long_[: len(short)] == short


def truncate_words(text: str, n: int) -> str:
    """First `n` whitespace tokens of `text` (empty string if falsy).

    Descriptions run ~460 words; the benchmark found the first ~100 words
    carry the discriminating signal and that the long tail only adds noise.
    """
    return " ".join((text or "").split()[:n])
