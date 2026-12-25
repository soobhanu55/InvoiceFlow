"""The public demo API: what visitors can and, more importantly, cannot do."""
import json
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from openpyxl import load_workbook

from agent import live, llm
from agent.excel import workbook
from agent.graph import build_graph

SAMPLES = Path(live.SAMPLES_DIR)


@pytest.fixture
def client(catalog_and_store, monkeypatch, tmp_path):
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "AZURE_OPENAI_ENDPOINT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(live.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(live, "per_visitor", live.Limit(30, 600))
    monkeypatch.setattr(live, "model_budget", live.Limit(300, 86400))
    live.runs.clear()
    live.app.state.graph = build_graph(MemorySaver())
    return TestClient(live.app)


def events(response):
    assert response.status_code == 200, response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def upload(client, name, content):
    return client.post("/runs/upload", files={"file": (name, content)})


def test_clean_sample_streams_every_step_and_is_approved(client):
    ev = events(client.post("/runs/sample/desks"))
    assert [e["step"] for e in ev if e["type"] == "step"] == ["intake", "validation", "matching", "human_review"]
    assert ev[-1]["type"] == "done" and ev[-1]["status"] == "auto_approved" and ev[-1]["models"] == []


def test_doubtful_sample_waits_for_a_decision_that_counts_once(client):
    done = events(client.post("/runs/sample/chairs"))[-1]
    assert done["status"] == "needs_review"
    url = f"/runs/{done['run_id']}/decision"
    assert client.post(url, json={"decision": "maybe"}).status_code == 422
    assert client.post(url, json={"decision": "reject"}).json()["status"] == "rejected"
    assert client.post(url, json={"decision": "approve"}).status_code == 409


def test_uploads_are_deleted_and_never_reach_the_model(client, tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "_mock_extract", lambda *_: pytest.fail("model called"))
    ev = events(upload(client, "x.xml", (SAMPLES / "desks.xml").read_bytes()))
    assert ev[-1]["status"] == "auto_approved"
    assert not list(tmp_path.glob("*.xml"))


@pytest.mark.parametrize("name", ["monitors.pdf", "scan.png"])
def test_files_that_would_need_the_model_are_refused(client, tmp_path, name):
    assert upload(client, name, (SAMPLES / name).read_bytes()).status_code == 422
    assert not list(tmp_path.glob("*.pdf")) and not list(tmp_path.glob("*.xml"))


def test_big_and_hostile_uploads(client):
    assert upload(client, "big.xml", b"x" * (live.MAX_UPLOAD + 1)).status_code == 413
    assert upload(client, "bomb.xml", b'<!DOCTYPE x [<!ENTITY a "aa">]><x>&a;</x>').status_code == 422


def test_events_do_not_leak_server_paths_or_document_text(client):
    body = client.post("/runs/sample/chairs").text
    assert "file_path" not in body and "raw_text" not in body and str(SAMPLES) not in body and "visible_text" not in body


def test_limits(client, monkeypatch):
    monkeypatch.setattr(live, "per_visitor", live.Limit(2, 600))
    codes = [client.post("/runs/sample/desks", headers={"x-forwarded-for": f"9.9.9.{i}, 1.2.3.4"}).status_code for i in range(3)]
    assert codes == [200, 200, 429]  # a made-up first address does not help
    monkeypatch.setattr(live, "per_visitor", live.Limit(30, 600))
    monkeypatch.setattr(live, "model_budget", live.Limit(0, 60))
    assert client.post("/runs/sample/monitors").status_code == 503
    assert client.post("/runs/sample/desks").status_code == 200


def test_unknown_things_are_404(client):
    assert client.post("/runs/sample/nope").status_code == 404
    assert client.get("/runs/nope/excel").status_code == 404
    assert client.post("/runs/nope/decision", json={"decision": "approve"}).status_code == 404


def test_old_runs_are_dropped(client, monkeypatch):
    monkeypatch.setattr(live, "MAX_RUNS", 2)
    first = events(client.post("/runs/sample/desks"))[-1]["run_id"]
    for _ in range(2):
        events(client.post("/runs/sample/desks"))
    assert client.get(f"/runs/{first}/excel").status_code == 404


def test_excel_has_the_invoice_the_order_and_the_findings(client):
    run_id = events(client.post("/runs/sample/chairs"))[-1]["run_id"]
    wb = load_workbook(BytesIO(client.get(f"/runs/{run_id}/excel").content))
    assert wb.sheetnames == ["Invoice", "Line items", "Findings"]
    row = [c.value for c in wb["Line items"][2]]
    assert row[2] == 20 and row[5] == 10 and row[7] == "qty mismatch"
    assert "HYBRID_MISMATCH" in [c.value for c in wb["Findings"]["A"]]


def test_document_text_cannot_become_an_excel_formula():
    data = workbook("approved", {"vendor_name": "=HYPERLINK(\"http://x\")", "line_items": []}, [], None)
    cell = load_workbook(BytesIO(data))["Invoice"]["B5"]
    assert cell.value.startswith("=") and cell.data_type == "s"
