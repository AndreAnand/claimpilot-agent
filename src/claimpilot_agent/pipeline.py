"""Triage pipeline: gather (MCP) -> decide (code) -> write (LLM or template) -> guard -> finalise."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
import uuid
from dataclasses import asdict
from typing import Protocol

from .config import Settings
from .evidence import Evidence, client_factories, gather
from .guard import finalise, validate
from .rules import Decision, decide
from .tracing import current_trace_id, span
from .writer import LLMWriter, TemplateWriter

log = logging.getLogger("claimpilot.agent")
if not log.handlers:
    _h = logging.StreamHandler(sys.stderr)
    _h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)


class Writer(Protocol):
    name: str

    def write(self, ev: Evidence, d: Decision) -> str: ...


def make_writer(s: Settings) -> Writer:
    if s.llm_mode == "llm":
        return LLMWriter(s.llm_base_url, s.llm_api_key, s.llm_model, s.llm_timeout_s, s.skill_path)
    return TemplateWriter()


async def triage(claim_id: str, s: Settings, writer: Writer | None = None, factories=None) -> dict:
    with span("triage", "CHAIN", **{"claim.id": claim_id, "input.value": claim_id}) as root:
        trace_id = current_trace_id() or uuid.uuid4().hex
        t0 = time.perf_counter()
        claims_f, wh_f = factories or client_factories(s)
        with span("gather", "CHAIN"):
            ev = await gather(claim_id, claims_f, wh_f)
        t1 = time.perf_counter()
        with span("decide", "CHAIN") as sp:
            decision = decide(ev)
            sp.set_attribute("decision.next_step", decision.next_step)
            sp.set_attribute("decision.fraud_score", decision.fraud_score if decision.fraud_score is not None else -1)
            sp.set_attribute("decision.security_alerts", len(decision.security_alerts))
            sp.set_attribute("decision.quote_issues", len(decision.quote_issues))
        writer = writer or make_writer(s)

        guard_status, issues, writer_used = "passed", [], writer.name
        with span("write", "LLM" if writer.name != "template" else "CHAIN", writer=writer.name) as sp:
            try:
                # The model client blocks while it waits (and retries). Run it in a worker thread so the server
                # keeps answering health probes and other handlers: found by the gateway-down game day.
                try:
                    # One deadline for the whole call, retries included: a hung gateway costs the handler
                    # at most llm_timeout_s, then the template writes the note (hung-gateway game day).
                    draft = await asyncio.wait_for(asyncio.to_thread(writer.write, ev, decision), s.llm_timeout_s)
                except TimeoutError:
                    raise TimeoutError(f"no answer from the model within {s.llm_timeout_s:g} s") from None
                usage = getattr(writer, "last_usage", {}) or {}
                for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    if k in usage:
                        sp.set_attribute(f"llm.token_count.{k.split('_')[0]}", usage[k])
                if writer.name != "template":
                    sp.set_attribute("llm.model_name", writer.name.split(":", 1)[-1])
            except Exception as e:  # noqa: BLE001 - model/gateway errors must never block the handler
                sp.set_attribute("writer.error", f"{type(e).__name__}")
                guard_status, issues = "fallback", [f"writer error: {type(e).__name__}: {e}"[:300]]
                draft, writer_used = TemplateWriter().write(ev, decision), f"template (fallback from {writer.name})"
        if writer.name != "template" and guard_status == "passed":
            with span("guard", "GUARDRAIL") as sp:
                g = validate(draft, decision, ev)
                sp.set_attribute("guard.passed", g.passed)
                sp.set_attribute("guard.issues", "; ".join(g.issues)[:500])
                if not g.passed:
                    guard_status, issues = "fallback", g.issues
                    draft, writer_used = TemplateWriter().write(ev, decision), f"template (fallback from {writer.name})"
        t2 = time.perf_counter()

        note = finalise(draft, decision, ev, {"writer": writer_used, "guard": guard_status})
        root.set_attribute("output.value", decision.next_step)
        root.set_attribute("guard.status", guard_status)
        root.set_attribute("writer.used", writer_used)
        result = {
            "trace_id": trace_id, "claim_id": claim_id, "decision": asdict(decision), "note_markdown": note,
            "writer": writer_used, "guard": {"status": guard_status, "issues": issues},
            "sources": [asdict(x) for x in ev.sources], "tool_calls": ev.tool_calls,
            "timings_ms": {"gather": round((t1 - t0) * 1000), "write": round((t2 - t1) * 1000)},
            "usage": getattr(writer, "last_usage", {}),
        }
    log.info(json.dumps({"event": "triage", "trace_id": trace_id, "claim_id": claim_id,
                         "next_step": decision.next_step, "fraud_score": decision.fraud_score,
                         "security_alerts": len(decision.security_alerts), "writer": writer_used,
                         "guard": guard_status, "issues": issues, "timings_ms": result["timings_ms"]}))
    return result
