from fastapi.testclient import TestClient

from claimpilot_agent import app as app_module


def test_health():
    with TestClient(app_module.app) as c:
        assert c.get("/health").json()["status"] == "UP"


def test_api_validates_claim_id():
    with TestClient(app_module.app) as c:
        assert c.post("/api/triage", json={"claim_id": "DROP TABLE"}).status_code == 422


def test_page_renders_note(monkeypatch):
    async def fake_triage(claim_id, s):
        return {"note_markdown": "# Triage note\n\n## Security alerts\n\n- ⚠️ test\n", "trace_id": "t",
                "writer": "template", "guard": {"status": "passed"}, "tool_calls": [], "timings_ms":
                {"gather": 1, "write": 1}}
    monkeypatch.setattr(app_module, "triage", fake_triage)
    with TestClient(app_module.app) as c:
        html = c.get("/triage", params={"claim_id": "SIN-00000042"}).text
    assert "<h2>Security alerts</h2>" in html and "guard passed" in html


def test_page_rejects_bad_id():
    with TestClient(app_module.app) as c:
        assert "Invalid claim number" in c.get("/triage", params={"claim_id": "<script>"}).text
