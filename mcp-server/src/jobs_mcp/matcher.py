"""One-pass technology detection over job text (Aho-Corasick over every dictionary term)."""

from __future__ import annotations

import html
from collections import defaultdict

import ahocorasick

from .techdict import TECHS, Tech


def _bounded(text: str, start: int, end: int, term: str) -> bool:
    """The match must not continue an alphanumeric run, unless the term's own edge is punctuation."""
    if term[0].isalnum() and start > 0 and text[start - 1].isalnum():
        return False
    if term[-1].isalnum() and end < len(text) and text[end].isalnum():
        return False
    return True


class TechMatcher:
    def __init__(self, techs: tuple[Tech, ...] = TECHS) -> None:
        ci: dict[str, set[int]] = defaultdict(set)
        cs: dict[str, set[int]] = defaultdict(set)
        for idx, tech in enumerate(techs):
            for term in tech.terms:
                ci[term.lower()].add(idx)
            for term in tech.cs:
                cs[term].add(idx)
        self._ci = self._build(ci)
        self._cs = self._build(cs)

    @staticmethod
    def _build(terms: dict[str, set[int]]) -> ahocorasick.Automaton | None:
        if not terms:
            return None
        automaton = ahocorasick.Automaton()
        for term, idxs in terms.items():
            automaton.add_word(term, (term, frozenset(idxs)))
        automaton.make_automaton()
        return automaton

    @staticmethod
    def _scan(automaton: ahocorasick.Automaton | None, text: str, found: set[int]) -> None:
        if automaton is None or not text:
            return
        for end_idx, (term, idxs) in automaton.iter(text):
            if idxs <= found:
                continue
            end = end_idx + 1
            if _bounded(text, end - len(term), end, term):
                found |= idxs

    def detect(self, text: str) -> frozenset[int]:
        """Indices into TECHS of every technology the text mentions."""
        if not text:
            return frozenset()
        text = html.unescape(text)
        found: set[int] = set()
        # Boundary checks run on the same string the automaton scanned, so a lowercase mapping
        # that changes string length (rare: U+0130) cannot shift offsets.
        self._scan(self._ci, text.lower(), found)
        self._scan(self._cs, text, found)
        return frozenset(found)

    def evidence(self, text: str, idx: int, width: int = 90, limit: int = 3) -> list[str]:
        """Short snippets around the places where technology ``idx`` is mentioned."""
        tech = TECHS[idx]
        text = html.unescape(text or "")
        lowered = text.lower()
        spans: list[tuple[int, int]] = []
        for haystack, terms in ((lowered, [t.lower() for t in tech.terms]), (text, list(tech.cs))):
            for term in terms:
                start = haystack.find(term)
                while start != -1 and len(spans) < 20:
                    end = start + len(term)
                    if _bounded(haystack, start, end, term):
                        spans.append((start, end))
                    start = haystack.find(term, start + 1)
        spans.sort()
        snippets: list[str] = []
        last_end = -1
        for start, end in spans:
            if start < last_end:
                continue
            lo, hi = max(0, start - width), min(len(text), end + width)
            snippet = " ".join(text[lo:hi].split())
            snippets.append(("…" if lo else "") + snippet + ("…" if hi < len(text) else ""))
            last_end = hi
            if len(snippets) >= limit:
                break
        return snippets
