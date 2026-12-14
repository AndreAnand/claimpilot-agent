"""Runtime configuration (environment variables, 12-factor style)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    claims_mcp_url: str = field(default_factory=lambda: os.getenv("CLAIMS_MCP_URL", "http://localhost:8080/mcp"))
    warehouse_mcp_url: str = field(default_factory=lambda: os.getenv("WAREHOUSE_MCP_URL", "http://localhost:5000/mcp"))
    mcp_auth_token: str = field(default_factory=lambda: os.getenv("MCP_AUTH_TOKEN", ""))
    # LLM through the LiteLLM gateway (OpenAI-compatible API). "offline" = deterministic writer, no model call.
    llm_mode: str = field(default_factory=lambda: os.getenv("LLM_MODE", "offline"))
    llm_base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", "http://localhost:4000"))
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", "sk-local-only"))
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "triage-writer"))
    # Hard deadline for the model's note, as the handler experiences it (retries included). Past it, the
    # template writes the note. 20 s: set by the hung-gateway game day (docs/gamedays in the hub).
    llm_timeout_s: float = field(default_factory=lambda: float(os.getenv("LLM_TIMEOUT_S", "20")))
    skill_path: Path = field(default_factory=lambda: Path(os.getenv(
        "SKILL_PATH", Path(__file__).resolve().parents[2] / "skills" / "claims-triage-note" / "SKILL.md")))


def settings() -> Settings:
    return Settings()
