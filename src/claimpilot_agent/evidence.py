"""Gather evidence for one claim through the two MCP servers (Sprint 1 connectors).

The order is fixed in code (a workflow, not a free-roaming agent): every triage reads the same
sources, so notes are comparable, auditable and testable. Each piece of evidence gets a source
id (S1, S2...) that the note must cite.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastmcp import Client
from fastmcp.client.auth import BearerAuth
from fastmcp.exceptions import ToolError

from .config import Settings
from .tracing import span

ClientFactory = Callable[[], Client]


@dataclass
class Source:
    id: str
    label: str


@dataclass
class Evidence:
    claim: dict
    policy: dict | None = None
    history: list[dict] = field(default_factory=list)
    fraud: dict | None = None
    garage: dict | None = None
    benchmark: dict | None = None
    quote: dict | None = None            # {"attachment", "untrusted_content", "security_flags", ...}
    sources: list[Source] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    tool_calls: list[str] = field(default_factory=list)

    def add_source(self, label: str) -> str:
        sid = f"S{len(self.sources) + 1}"
        self.sources.append(Source(sid, label))
        return sid

    def source_id(self, prefix: str) -> str | None:
        return next((s.id for s in self.sources if s.label.startswith(prefix)), None)


def _rows(result: Any) -> list[dict]:
    """Toolbox returns rows as JSON text content; FastMCP returns structured content."""
    sc = getattr(result, "structured_content", None)
    if isinstance(sc, dict):
        inner = sc.get("result", sc)
        if isinstance(inner, list):
            return inner
        if isinstance(inner, dict):
            return [inner]
    rows: list[dict] = []
    for item in result.content or []:
        text = getattr(item, "text", "") or ""
        if not text.strip() or text.strip() == "null":
            continue
        data = json.loads(text)
        rows.extend(data if isinstance(data, list) else [data])
    return rows


def client_factories(s: Settings) -> tuple[ClientFactory, ClientFactory]:
    auth = BearerAuth(s.mcp_auth_token) if s.mcp_auth_token else None
    return (lambda: Client(s.claims_mcp_url, auth=auth, timeout=30),
            lambda: Client(s.warehouse_mcp_url, timeout=30))


async def _call(client: Client, server: str, tool: str, args: dict):
    """One MCP tool call = one TOOL span (IDs as input, outcome as attributes; no payloads)."""
    with span(f"{server}.{tool}", "TOOL", **{"tool.name": tool, "mcp.server": server,
                                              "input.value": str(args)}) as s:
        try:
            result = await client.call_tool(tool, args)
            s.set_attribute("tool.outcome", "ok")
            return result
        except ToolError as e:
            s.set_attribute("tool.outcome", "error")
            s.set_attribute("tool.error", str(e)[:200])
            raise


async def gather(claim_id: str, claims: ClientFactory, warehouse: ClientFactory) -> Evidence:
    async with claims() as c:
        claim = (await _call(c, "claims", "get_claim", {"claim_id": claim_id})).structured_content
        ev = Evidence(claim=claim)
        ev.tool_calls.append("claims.get_claim")
        ev.add_source(f"Claim {claim_id} (claims system)")

        try:
            ev.policy = (await _call(c, "claims", "get_policy", {"policy_id": claim["policy_id"]})).structured_content
            ev.tool_calls.append("claims.get_policy")
            ev.add_source(f"Policy {claim['policy_id']} (claims system)")
        except ToolError as e:
            ev.errors.append(f"policy: {e}")

        if claim.get("garage_id"):
            try:
                ev.garage = (await _call(c, "claims", "get_garage", {"garage_id": claim["garage_id"]})).structured_content
                ev.tool_calls.append("claims.get_garage")
                ev.add_source(f"Garage {claim['garage_id']} (claims system)")
            except ToolError as e:
                ev.errors.append(f"garage: {e}")

        if "devis_garage.pdf" in claim.get("attachments", []):
            try:
                ev.quote = (await _call(c, "claims", "read_attachment_text",
                                              {"claim_id": claim_id, "name": "devis_garage.pdf"})).structured_content
                ev.tool_calls.append("claims.read_attachment_text")
                ev.add_source(f"Attachment devis_garage.pdf of {claim_id} (claims system, untrusted content)")
            except ToolError as e:
                ev.errors.append(f"quote: {e}")

    async with warehouse() as w:
        try:
            ev.history = _rows(await _call(w, "warehouse", "get-claim-history", {"policy_id": claim["policy_id"]}))
            ev.tool_calls.append("warehouse.get-claim-history")
            ev.add_source(f"Claim history of {claim['policy_id']} (data warehouse)")
        except ToolError as e:
            ev.errors.append(f"history: {e}")
        try:
            rows = _rows(await _call(w, "warehouse", "get-fraud-signals", {"claim_id": claim_id}))
            ev.fraud = rows[0] if rows else None
            ev.tool_calls.append("warehouse.get-fraud-signals")
            ev.add_source(f"Fraud signals of {claim_id} (data warehouse, BI score)")
        except ToolError as e:
            ev.errors.append(f"fraud: {e}")
        if ev.garage:
            try:
                rows = _rows(await _call(w, "warehouse", "get-repair-benchmark",
                                               {"loss_type": claim["legacy_loss_type"], "city": ev.garage["city"]}))
                ev.benchmark = rows[0] if rows else None
                ev.tool_calls.append("warehouse.get-repair-benchmark")
                ev.add_source(f"Repair benchmark {claim['legacy_loss_type']} in {ev.garage['city']} (data warehouse)")
            except ToolError as e:
                ev.errors.append(f"benchmark: {e}")
    return ev
