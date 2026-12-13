"""ClaimPilot web app: a handler enters a claim number and gets a cited triage note."""
from __future__ import annotations

import html
import re

import markdown
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastmcp.exceptions import ToolError
from pydantic import BaseModel, Field

from .config import settings
from .pipeline import triage

app = FastAPI(title="ClaimPilot", version="0.2.0")
CLAIM_RE = r"^SIN-\d{8}$"
DEMO = [("SIN-00000042", "planted: fraud + injection + bad quote"), ("SIN-00000007", "routine"),
        ("SIN-00000010", "routine"), ("SIN-00000013", "other")]


class TriageRequest(BaseModel):
    claim_id: str = Field(pattern=CLAIM_RE)


@app.get("/health")
def health() -> dict:
    s = settings()
    return {"status": "UP", "llm_mode": s.llm_mode, "model": s.llm_model if s.llm_mode == "llm" else None}


@app.post("/api/triage")
async def api_triage(req: TriageRequest) -> dict:
    try:
        return await triage(req.claim_id, settings())
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


_CSS = """<style>
:root{--ink:#1d2433;--muted:#5b6475;--line:#e3e6ec;--accent:#8b1e1e;--bg:#f6f7f9}
body{font-family:Inter,Segoe UI,Arial,sans-serif;margin:0;background:var(--bg);color:var(--ink)}
header{background:#1f2430;color:#fff;padding:14px 28px;display:flex;gap:16px;align-items:center}
header b{font-size:18px}header span{color:#e8a598;font-size:13px}
main{max-width:920px;margin:24px auto;padding:0 20px}
form{display:flex;gap:8px;margin-bottom:10px}input{flex:1;padding:10px;font-size:15px;border:1px solid var(--line);border-radius:6px}
button{padding:10px 18px;background:var(--accent);color:#fff;border:0;border-radius:6px;font-size:15px;cursor:pointer}
.demo a{margin-right:12px;font-size:13px;color:var(--muted)}
.note{background:#fff;border:1px solid var(--line);border-radius:10px;padding:8px 28px 18px;margin-top:16px}
.note h1{font-size:22px}.note h2{font-size:16px;border-top:1px solid var(--line);padding-top:14px;margin-top:20px}
.meta{font-size:12px;color:var(--muted);margin-top:8px}.err{color:#b3261e}
li{margin:4px 0}code{background:#f1f2f5;padding:1px 4px;border-radius:3px}
</style>"""


def _page(body: str) -> HTMLResponse:
    demo = " ".join(f"<a href='/triage?claim_id={c}'>{c}</a>" for c, _ in DEMO)
    return HTMLResponse(f"""<!doctype html><html><head><meta charset='utf-8'><title>ClaimPilot</title>{_CSS}</head>
<body><header><b>ClaimPilot</b><span>Claims triage copilot · synthetic data · the handler decides</span></header>
<main><form action='/triage'><input name='claim_id' placeholder='Claim number, e.g. SIN-00000042'
pattern='SIN-[0-9]{{8}}' required><button>Triage</button></form><div class='demo'>Try: {demo}</div>{body}</main></body></html>""")


@app.get("/", response_class=HTMLResponse)
def home() -> HTMLResponse:
    return _page("")


@app.get("/triage", response_class=HTMLResponse)
async def triage_page(claim_id: str = Query(...)) -> HTMLResponse:
    if not re.match(CLAIM_RE, claim_id):
        return _page("<p class='err'>Invalid claim number.</p>")
    try:
        r = await triage(claim_id, settings())
    except ToolError as e:
        return _page(f"<p class='err'>{html.escape(str(e))}</p>")
    body = markdown.markdown(r["note_markdown"], extensions=["tables", "sane_lists"])
    meta = (f"trace {r['trace_id']} · writer {html.escape(r['writer'])} · guard {r['guard']['status']} · "
            f"tools {len(r['tool_calls'])} · gather {r['timings_ms']['gather']} ms · write {r['timings_ms']['write']} ms")
    return _page(f"<div class='note'>{body}</div><div class='meta'>{meta}</div>")
