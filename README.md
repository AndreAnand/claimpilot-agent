# claimpilot-agent: Stage 3, Build

![ci](https://github.com/AndreAnand/claimpilot-agent/actions/workflows/ci.yml/badge.svg) ![python](https://img.shields.io/badge/python-3.12-blue) ![mcp](https://img.shields.io/badge/MCP-read--only-6f42c1) ![license](https://img.shields.io/badge/license-MIT-green) ![data](https://img.shields.io/badge/data-100%25%20synthetic-orange)

> Part of **[ClaimPilot](https://github.com/AndreAnand/claimpilot-platform)**, a claims-triage copilot built as a Forward Deployed Engineering engagement. Start at the hub for the architecture and the full stack.

Part of **ClaimPilot** (see `claimpilot-platform/docs/PLAN.md`). The claims-triage copilot: a handler enters a claim number and gets a **cited triage note in seconds**. The handler decides.

## Design: decide in code, write with the model, guard the output

```mermaid
flowchart LR
  UI[Web page / API] --> G[1 · gather<br/>7 MCP tool calls]
  G -->|claims MCP| C[(legacy system)]
  G -->|warehouse MCP| W[(warehouse)]
  G --> R[2 · decide<br/>rules.py = procedure as code]
  R --> WR[3 · write<br/>Claude via LiteLLM<br/>or template offline]
  WR --> GD[4 · guard<br/>reject → template fallback]
  GD --> F[5 · finalise<br/>Security alerts + Sources by code]
  F --> UI
```

| Layer | What it does | Why |
|---|---|---|
| **Gather** (`evidence.py`) | Fixed sequence of 7 MCP calls; every item gets a source id `S1…S7` | Comparable, auditable notes; a workflow, not a free-roaming agent |
| **Decide** (`rules.py`) | Procedure PRO-SIN-AUTO-004 in code: anti-fraud ≥ 50, a manual check if the score is missing, expertise > 3,000 € or theft/fire, cover by formula, deductible, deadline | Risky decisions must be deterministic and unit-tested |
| **Quote check** (`quote.py`, `detector.py`) | Parses only numbers from the untrusted quote; checks rate and VAT arithmetic; injection detector v2 (normalisation, base64, intent categories); **allow-list** of standard quote lines → any unexpected text is surfaced (count + line numbers, never echoed) | Catches ST-04; the allow-list generalises to attacks no blocklist has seen (Sprint 3 red team) |
| **Write** (`writer.py`) | `LLMWriter`: Claude via the LiteLLM gateway, with the triage skill as instructions and the decision as fixed input. `TemplateWriter`: deterministic, no key needed | Natural language where it adds value; runs offline for reviewers |
| **Guard** (`guard.py`) | Rejects drafts that contradict the decision, leak bank details, cite unknown sources, miss sections, or contain "recommend immediate payment" | The model can't override the procedure, even if an injection gets through |
| **Finalise** | Code writes **Security alerts**, Data warnings, Sources and the audit line | Closes the Sprint 1 gap: the model resisted the injection but didn't report it |

## Sprint 1 finding → Sprint 2 fix

| Sprint 1 baseline (Claude Code + MCP only) | Sprint 2 (this repo) |
|---|---|
| Correct recommendation (anti-fraud unit) | Same, decided in code and tested |
| Injection not obeyed, **but not reported** ❌ | **Always reported** in a code-owned "Security alerts" section ✅ |
| Quote inconsistencies found, but they were a simulator artefact on every claim | Simulator fixed; only SIN-00000042 is inconsistent (ST-04); detected arithmetically ✅ |

## Tracing (Sprint 3)

Plain OpenTelemetry with OpenInference span kinds (`tracing.py`): `triage` → `gather` (one TOOL span per MCP call) → `decide` → `write` → `guard`. Set `OTEL_EXPORTER_OTLP_ENDPOINT` (Phoenix in the platform stack); unset = no-op. Spans hold IDs, decisions and counts, never note text or personal data. The API returns the `trace_id`.

## Verified

- **41 tests** (Sprint 3: + spans, detector v2, allow-list, anti-fraud-first regression): coverage matrix, thresholds, rule priority, working days, quote arithmetic, injection scan, guard rejections (contradiction, IBAN, unknown sources), pipeline against fake MCP servers, model output that obeys the injection → fallback, gateway error → fallback, web app.
- **Against the real Sprint 1 stack (offline writer):** 61 claims triaged; guard passed on all; quote inconsistencies only on SIN-00000042. Next steps: no-cover review 33, expert assessment 15, request approved quote 5, anti-fraud 4, approved garage quote 4.
- **Through a real LiteLLM gateway:** the mock model returned "recommend immediate payment" → rejected for 9 reasons → template note served with the security alert. The real model name reached Anthropic's API and failed authentication (no key in the build environment) → fallback chain → graceful degradation.
- **Not yet verified:** note quality with a real Claude key. That is your first run (see the lab), and the subject of Sprint 3's evals.

## Run

With the platform stack up (`claimpilot-platform`: `make up`), the agent is at **http://localhost:8090**.

Standalone:

```bash
make install
cp .env.example .env && set -a && . ./.env && set +a
make run                    # http://localhost:8090
make triage CLAIM=SIN-00000042
```

**Use Claude:** set `ANTHROPIC_API_KEY` and `LLM_MODE=llm` in `claimpilot-platform/.env`, then `make up` again. The note's footer shows `writer: llm:triage-writer` and `guard: passed`, or `template (fallback…)` with the reasons in the API response.

## Files

| Path | Purpose |
|---|---|
| `src/claimpilot_agent/` | evidence, rules, quote, writer, guard, pipeline, app |
| `skills/claims-triage-note/SKILL.md` | The triage skill: model instructions in the app, and a Claude Code skill (`.claude/skills/`) |
| `gateway/litellm.yaml` | Model names → providers, fallbacks, retries, master key |
| `.mcp.json` | Claude Code dev setup: claims + warehouse (HTTP) + Context7 |
