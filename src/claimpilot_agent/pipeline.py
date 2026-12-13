"""Triage pipeline: gather (MCP) -> decide (code) -> write (LLM or template) -> guard -> finalise."""
from __future__ import annotations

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
    trace_id = uuid.uuid4().hex[:12]
    t0 = time.perf_counter()
    claims_f, wh_f = factories or client_factories(s)
    ev = await gather(claim_id, claims_f, wh_f)
    t1 = time.perf_counter()
    decision = decide(ev)
    writer = writer or make_writer(s)

    guard_status, issues, writer_used = "passed", [], writer.name
    try:
        draft = writer.write(ev, decision)
        if writer.name != "template":
            g = validate(draft, decision, ev)
            if not g.passed:
                guard_status, issues = "fallback", g.issues
                draft, writer_used = TemplateWriter().write(ev, decision), f"template (fallback from {writer.name})"
    except Exception as e:  # noqa: BLE001 - model/gateway errors must never block the handler
        guard_status, issues = "fallback", [f"writer error: {type(e).__name__}: {e}"[:300]]
        draft, writer_used = TemplateWriter().write(ev, decision), f"template (fallback from {writer.name})"
    t2 = time.perf_counter()

    note = finalise(draft, decision, ev, {"writer": writer_used, "guard": guard_status})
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
