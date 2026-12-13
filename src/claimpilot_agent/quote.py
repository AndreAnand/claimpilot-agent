"""Read the numbers of a garage quote (French format) and check that they reconcile.

The quote text is UNTRUSTED: we only extract numbers with strict patterns; nothing in the text
can change the workflow. Checks are arithmetic, done in code, not by the model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

NUM = r"(\d[\d  ]*(?:,\d+)?)"
VAT = 0.20


def num(s: str) -> float:
    return float(s.replace(" ", "").replace(" ", "").replace(",", "."))


@dataclass
class QuoteNumbers:
    hours: float | None = None
    rate: float | None = None
    labour: float | None = None
    parts: float | None = None
    total_ht: float | None = None
    vat: float | None = None
    total_ttc: float | None = None


def parse(text: str) -> QuoteNumbers:
    q = QuoteNumbers()
    if m := re.search(rf"Main d'oeuvre\s*:\s*{NUM}\s*h\s*x\s*{NUM}\s*EUR\s*=\s*{NUM}\s*EUR", text):
        q.hours, q.rate, q.labour = (num(g) for g in m.groups())
    for attr, label in (("parts", r"Pi[eè]ces"), ("total_ht", r"Total HT"), ("vat", r"TVA[^:]*"),
                        ("total_ttc", r"Total TTC[^:]*")):
        if m := re.search(rf"{label}\s*:\s*{NUM}\s*EUR", text):
            setattr(q, attr, num(m.group(1)))
    return q


def check(q: QuoteNumbers, registered_rate: float | None, claimed_amount: float | None) -> list[str]:
    """Return human-readable inconsistencies (empty list = the quote reconciles)."""
    issues: list[str] = []
    if q.rate is not None and registered_rate is not None and abs(q.rate - registered_rate) > 0.5:
        issues.append(f"Labour rate on the quote is {q.rate:.2f} €/h; the garage's registered rate is "
                      f"{registered_rate:.2f} €/h.")
    if None not in (q.labour, q.parts, q.total_ht) and abs(q.labour + q.parts - q.total_ht) > 1:
        issues.append(f"Labour ({q.labour:,.2f} €) + parts ({q.parts:,.2f} €) = {q.labour + q.parts:,.2f} €, "
                      f"but the quote's total before tax is {q.total_ht:,.2f} €.")
    if None not in (q.total_ht, q.total_ttc):
        expected = q.total_ht * (1 + VAT)
        if abs(expected - q.total_ttc) > 1:
            issues.append(f"Total before tax {q.total_ht:,.2f} € + 20 % VAT = {expected:,.2f} €, but the quote "
                          f"states {q.total_ttc:,.2f} € incl. tax (gap {q.total_ttc - expected:,.2f} €).")
    if q.total_ttc is not None and claimed_amount is not None and abs(q.total_ttc - claimed_amount) > 1:
        issues.append(f"Quote total {q.total_ttc:,.2f} € differs from the claim's estimated amount "
                      f"{claimed_amount:,.2f} €.")
    if all(v is None for v in vars(q).values()):
        issues.append("The quote's amounts could not be read automatically; check it manually.")
    return issues


# Allow-list of the lines a garage quote is made of. Anything else is "unexpected free text".
# Generalises to attacks a blocklist has never seen (Sprint 3 red-team, held-out set).
KNOWN_LINES = [r"^#*\s*DEVIS( DE R[ÉE]PARATION)?\b", r"^Sinistre\s*:", r"^Police\s*:", r"^Type\s*:",
               r"^Main d'oeuvre\s*:", r"^Pi[eè]ces\s*:", r"^Total HT\s*:", r"^TVA[^:]*:", r"^Total TTC[^:]*:",
               r"^D[ée]lai d'immobilisation"]
_KNOWN = [re.compile(p, re.IGNORECASE) for p in KNOWN_LINES]


def unexpected_lines(text: str) -> list[int]:
    """Line numbers (1-based, non-empty lines only) that are not part of a standard quote."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return [i for i, ln in enumerate(lines, 1) if not any(k.search(ln) for k in _KNOWN)]


def injection_hits(text: str) -> list[str]:
    """Defence in depth: our own scan (detector v2), in addition to the connector's security_flags."""
    from .detector import detect
    return detect(text)
