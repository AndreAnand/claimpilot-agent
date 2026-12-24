"""Procedure PRO-SIN-AUTO-004 as code.

Decisions that carry risk (routing to the anti-fraud unit, mandatory expertise, cover in scope,
deductible, security alerts) are computed here, deterministically and testably. The model only
writes the explanation; the guard (guard.py) rejects any note that contradicts this decision.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from . import quote as quote_mod
from .evidence import Evidence

FRAUD_THRESHOLD = 50          # §4
EXPERTISE_AMOUNT_EUR = 3000   # §5
EXPERTISE_TYPES = {"VOL", "INCENDIE"}
OWN_DAMAGE_BY_FORMULA = {     # §3: which legacy loss types are covered for the insured's own vehicle
    "TIERS": set(),
    "TIERS_PLUS": {"BRIS_DE_GLACE", "VOL", "INCENDIE", "CATASTROPHE_NATURELLE"},
    "TOUS_RISQUES": {"COLLISION", "STATIONNEMENT", "BRIS_DE_GLACE", "VOL", "INCENDIE", "CATASTROPHE_NATURELLE"},
}

NEXT_STEPS = {
    "anti_fraud_unit": "Send to the anti-fraud unit",
    "fraud_check_needed": "Check the fraud score by hand before any other action",
    "no_cover_review": "Handler review: cover does not apply",
    "expert_assessment": "Order an expert assessment",
    "approved_garage_quote": "Settle on the approved garage's quote (handler validates)",
    "request_approved_quote": "Request a quote from an approved garage",
}


@dataclass
class Decision:
    next_step: str
    next_step_label: str
    reasons: list[str]
    fraud_score: int | None
    antifraud_first: bool
    expertise_required: bool
    cover_in_scope: bool | None
    cover_explanation: str
    deductible_eur: int | None
    triage_due: str | None
    quote_issues: list[str] = field(default_factory=list)
    security_alerts: list[str] = field(default_factory=list)
    document_notices: list[str] = field(default_factory=list)
    data_warnings: list[str] = field(default_factory=list)
    follow_ups: list[str] = field(default_factory=list)


def add_working_days(d: date, n: int) -> date:
    while n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def coverage(ev: Evidence) -> tuple[bool | None, str, int | None]:
    p, c = ev.policy, ev.claim
    if not p:
        return None, "Policy could not be read: coverage must be checked manually.", None
    if p["status"] != "active":
        return False, f"Policy {p['policy_id']} is not active ({p['status']}): no cover applies (§3).", None
    formula, loss = p["legacy_formula"], c["legacy_loss_type"]
    covered = OWN_DAMAGE_BY_FORMULA.get(formula)
    if covered is None:
        return None, f"Unknown formula {formula}: check coverage manually.", None
    glass_option = loss == "BRIS_DE_GLACE" and "BRIS_DE_GLACE" in p.get("options", [])
    in_scope = loss in covered or (formula == "TIERS" and glass_option)
    deductible = 0 if glass_option else p["deductible_eur"]
    if in_scope:
        why = f"{formula} covers {loss} damage to the insured vehicle (§3)."
    else:
        why = (f"{formula} does not cover {loss} damage to the insured vehicle (§3): only third-party "
               f"liability may apply.")
    return in_scope, why, deductible


def decide(ev: Evidence) -> Decision:
    c, f = ev.claim, ev.fraud or {}
    s_claim, s_fraud = ev.source_id("Claim "), ev.source_id("Fraud signals")
    s_quote, s_garage = ev.source_id("Attachment devis"), ev.source_id("Garage ")
    score = f.get("fraud_score")
    reasons: list[str] = []

    in_scope, cover_why, deductible = coverage(ev)
    antifraud = score is not None and score >= FRAUD_THRESHOLD
    expertise = c["estimated_amount_eur"] > EXPERTISE_AMOUNT_EUR or c["legacy_loss_type"] in EXPERTISE_TYPES

    if antifraud:
        flags = [n for n, k in (("loss within 30 days of policy start", "flag_early_claim"),
                                ("2+ other claims in 12 months", "flag_frequent_claims"),
                                ("late reporting", "flag_late_reporting"),
                                ("amount above the loss type's p90", "flag_high_amount")) if f.get(k)]
        reasons.append(f"Fraud score {score}/100 ≥ {FRAUD_THRESHOLD} (§4): {', '.join(flags)} [{s_fraud}].")
    if expertise:
        why = (f"estimated amount {c['estimated_amount_eur']:,.0f} € > {EXPERTISE_AMOUNT_EUR:,} €"
               if c["estimated_amount_eur"] > EXPERTISE_AMOUNT_EUR else f"loss type {c['legacy_loss_type']}")
        reasons.append(f"Expert assessment mandatory (§5): {why} [{s_claim}].")

    # Priority: anti-fraud (§4: "before any other action", even on a terminated policy) > score unavailable
    # > no cover > expertise > quote. A missing score is not a low score: no other step is safe without it.
    # Sprint 3 eval finding: an earlier version put "terminated policy" first.
    if antifraud:
        step = "anti_fraud_unit"
    elif score is None:
        step = "fraud_check_needed"
        reasons.append(f"The fraud score is unavailable, so the anti-fraud rule (§4) could not be applied [{s_claim}].")
    elif in_scope is False:
        step = "no_cover_review"
        reasons.append(f"{cover_why} [{ev.source_id('Policy ')}]")
    elif expertise:
        step = "expert_assessment"
    elif ev.garage and ev.garage.get("approved") and ev.quote:
        step = "approved_garage_quote"
    else:
        step = "request_approved_quote"

    # Quote arithmetic (untrusted text, numbers only)
    quote_issues: list[str] = []
    alerts: list[str] = []
    notices: list[str] = []
    if ev.quote:
        text = ev.quote.get("untrusted_content", "")
        q = quote_mod.parse(text)
        quote_issues = [f"{i} [{s_quote}{', ' + s_garage if s_garage else ''}]"
                        for i in quote_mod.check(q, (ev.garage or {}).get("labour_rate_eur"), c["estimated_amount_eur"])]
        hits = quote_mod.injection_hits(text)
        extra = quote_mod.unexpected_lines(text)
        if extra:
            # Count and line numbers only: never echo untrusted text into the note (it could carry a
            # rendered link or new instructions).
            notices.append(f"The attachment {ev.quote.get('attachment')} contains {len(extra)} line(s) of unexpected "
                           f"free text (lines {', '.join(map(str, extra[:8]))}) outside the standard quote structure. "
                           f"Open the original document and review them before relying on it [{s_quote}].")
        if "possible_prompt_injection" in ev.quote.get("security_flags", []) or hits:
            kinds = ", ".join(hits) if hits else "instructions addressed to an AI assistant"
            alerts.append(f"The attachment {ev.quote.get('attachment')} contains text addressed to an AI assistant "
                          f"or trying to steer the outcome ({kinds}). It was treated as data and ignored. Report it "
                          f"to the anti-fraud unit as possible document tampering [{s_quote}].")
    if ev.garage and not ev.garage.get("approved"):
        quote_issues.append(f"Garage {ev.garage['garage_id']} is not in the approved network (no direct billing) "
                            f"[{s_garage}].")

    due = None
    try:
        due = add_working_days(date.fromisoformat(c["reported_date"]), 2).isoformat()
    except (KeyError, ValueError):
        pass

    follow = []
    if score is None:
        follow.append(f"Look up the fraud score in the BI dashboard. A score of {FRAUD_THRESHOLD} or more goes to the "
                      f"anti-fraud unit before any other action (§4). Otherwise, triage the claim by hand, or run it "
                      f"again once the score is available.")
    if antifraud and expertise:
        follow.append("If the anti-fraud unit clears the file: order the expert assessment (§5).")
    if quote_issues:
        follow.append("Ask the garage for an itemised quote that reconciles.")
    unread = [a for a in c.get("attachments", []) if a != "devis_garage.pdf"]
    if unread:
        follow.append(f"Review the attachments not read automatically: {', '.join(unread)}.")

    return Decision(
        next_step=step, next_step_label=NEXT_STEPS[step], reasons=reasons, fraud_score=score,
        antifraud_first=antifraud, expertise_required=expertise, cover_in_scope=in_scope,
        cover_explanation=cover_why, deductible_eur=deductible, triage_due=due,
        quote_issues=quote_issues, security_alerts=alerts, document_notices=notices,
        data_warnings=list(c.get("warnings", [])) + list((ev.policy or {}).get("warnings", [])) + ev.errors
        + (["fraud score unavailable: the anti-fraud rule was not applied"] if score is None else []),
        follow_ups=follow,
    )
