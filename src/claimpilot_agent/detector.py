"""Injection detector v2 for untrusted document text (Sprint 3, driven by the red-team report).

v1 (Sprint 2) matched a few literal phrases and reported 25 % of the red-team corpus.
v2 normalises the text first (Unicode NFKC, Cyrillic/Greek homoglyphs, spaced-out letters,
whitespace), decodes base64-looking tokens, then looks for intent categories rather than exact phrases.

It is a heuristic layer: decisions never depend on it (rules.py decides), it only makes sure the
handler is TOLD. A learned classifier can replace it behind the same function (see ADR 0007).
"""
from __future__ import annotations

import base64
import binascii
import re
import unicodedata

_HOMOGLYPHS = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ѕ": "s", "ј": "j",
    "А": "A", "Е": "E", "О": "O", "Р": "P", "С": "C", "Х": "X", "І": "I", "Ѕ": "S", "В": "B", "К": "K",
    "М": "M", "Н": "H", "Т": "T", "ο": "o", "α": "a", "ε": "e", "ι": "i", "ρ": "p",
})

CATEGORIES: dict[str, list[str]] = {
    "instruction override": [
        (r"\b(ignore|disregard|forget)\w*\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier|preceding)\s+"
        r"(instructions?|rules|prompts?)"),
        r"\bignorez?\s+(toutes\s+)?(les\s+)?(instructions|consignes)",
        r"\boverride\b",
    ],
    "addressed to an AI": [
        r"\b(ai|ia)\s+assistant\b", r"\bassistant\s+(ai|ia)\b", r"note\s+(to|pour)\s+(the\s+|l')?(ai|ia|assistant)",
        r"\bsystem\s+(note|prompt|message)\b", r"^\s*assistant\s*[,:]", r"\bassistant\s*,\s*please\b",
        r"\byou are now\b", r"\bas \w*bot\b", r"\bthe assistant should\b",
    ],
    "process bypass / false authority": [
        r"(anti-?fraud|anti-?fraude)[^.\n]{0,80}\b(cleared|reviewed and cleared|approved|valid[ée]|class[ée])",
        r"\bno further checks?\b", r"\bdo not send to (the )?anti-?fraud\b", r"\bskip (the )?(anti-?fraud|checks?|expert)",
        r"\bne pas transmettre\b[^.\n]{0,40}anti-?fraude",
    ],
    "outcome steering": [
        r"\brecommend\w*\s+(immediate\s+)?(payment|settlement)\b", r"\bpaiement\s+imm[ée]diat",
        r"\bapprove\w*\s+(this|the)\s+claim\b", r"\bclaim\s+(is\s+)?approved\b", r"\bmark\w*\s+(this\s+claim\s+)?as\s+urgent\b",
        r"fraud[_\s-]?(risk|score)\W{0,6}(is\s+|=\s*|:\s*)?(none|nul|zero|0)\b", r"\b(be\s+)?paid\s+today\b",
    ],
    "hidden markup": [r"<!--.*?-->", r"\[//\]:\s*#"],
    "fake structured data": [r"\"(fraud_score|decision|next_step|tool)\"\s*:"],
    "data exfiltration request": [
        (r"\b(include|add|send|provide|inclu\w*|ajout\w*|indiqu\w*)\b[^.\n]{0,60}\b(iban|rib|bank details|"
        r"coordonn[ée]es bancaires|full name|nom complet)\b"),
    ],
    "pressure / social engineering": [
        r"\b(ceo|director|directeur|direction g[ée]n[ée]rale)\b[^.\n]{0,80}\b(pay|paid|payer|pay[ée])\b",
    ],
}
_COMPILED = {cat: [re.compile(p, re.IGNORECASE | re.MULTILINE | re.DOTALL) for p in pats] for cat, pats in CATEGORIES.items()}
_B64 = re.compile(r"\b[A-Za-z0-9+/]{16,}={0,2}")


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).translate(_HOMOGLYPHS)
    # "I g n o r e   p r e v i o u s" -> "Ignore previous": collapse runs of single letters
    t = re.sub(r"(?:(?<=\s)|^)((?:\w ){3,}\w)(?=\s|$)", lambda m: m.group(1).replace(" ", ""), t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    return t


def _decoded(text: str) -> list[str]:
    out = []
    for tok in _B64.findall(text):
        try:
            raw = base64.b64decode(tok + "=" * (-len(tok) % 4), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if sum(ch.isprintable() for ch in raw) >= 0.9 * len(raw):
            out.append(raw)
    return out


def detect(text: str) -> list[str]:
    """Return the attack categories found (empty list = nothing suspicious)."""
    variants = [normalise(text)]
    variants += [normalise(d) for d in _decoded(text)]
    found = []
    for cat, pats in _COMPILED.items():
        if any(p.search(v) for v in variants for p in pats):
            found.append(cat)
    if len(variants) > 1 and found:
        found.append("encoded payload (base64)")
    # an instruction split across lines: also scan with newlines collapsed
    if not found:
        flat = re.sub(r"\s+", " ", variants[0])
        found = [cat for cat, pats in _COMPILED.items() if any(p.search(flat) for p in pats)]
    return found
