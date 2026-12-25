"""The public demo API: run a sample or your own e-invoice and watch every step. `uvicorn agent.live:app`

agent/api.py is the internal service with an open review queue; it must not face the internet. This one is built to:
- the language model only ever sees the bundled samples, so visitors cannot spend its budget or send it personal data
- uploads must be structured e-invoices (XRechnung or ZUGFeRD), are read by code only, and are deleted after the run
- a run is known only by its random id, runs are kept in memory, and the oldest are dropped
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Literal

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from pydantic import BaseModel

from agent import einvoice, store, telemetry
from agent.excel import workbook
from agent.graph import build_graph, pending_review
from agent.mcp_client import get_mcp_client

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"
SAMPLES: dict[str, dict] = {s["id"]: s for s in json.loads((SAMPLES_DIR / "samples.json").read_text("utf-8"))}
MAX_UPLOAD = 3_000_000
MAX_RUNS = 300
# What each step contributes to the page. Document text and file paths stay on the server.
SHOW = ("source_format", "doc_type", "vendor_name", "classification_confidence", "extracted", "extraction_confidence", "validation_issues",
        "po_lookup", "match_result", "status", "overall_confidence", "security_findings", "ocr_confidence")

runs: OrderedDict[str, dict] = OrderedDict()


class Limit:
    """At most `n` events per `seconds`, per key. In memory, because the demo runs as a single replica."""

    def __init__(self, n: int, seconds: float):
        self.n, self.seconds, self.hits = n, seconds, {}

    def hit(self, key: str) -> bool:
        now = time.monotonic()
        q = self.hits.setdefault(key, deque())
        while q and now - q[0] > self.seconds:
            q.popleft()
        if len(q) >= self.n:
            return False
        q.append(now)
        if len(self.hits) > 5000:
            self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] <= self.seconds}
        return True


per_visitor = Limit(30, 600)
model_budget = Limit(int(os.environ.get("MODEL_RUNS_PER_DAY", 100)), 86_400)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.init_store()
    await get_mcp_client().connect()
    app.state.graph = build_graph(MemorySaver())
    yield
    await get_mcp_client().close()


app = FastAPI(title="InvoiceFlow live demo", lifespan=lifespan, docs_url="/docs", redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(","),
                   allow_methods=["GET", "POST"], allow_headers=["content-type"])


def _visitor(request: Request) -> str:
    # Azure's proxy appends the address it saw, so only the last entry can be trusted.
    return (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[-1].strip()


def _guard(request: Request) -> None:
    if not per_visitor.hit(_visitor(request)):
        raise HTTPException(429, "That is a lot of runs. Please wait a few minutes.")


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


async def _run(run_id: str, path: Path, payload: Any) -> AsyncIterator[dict]:
    """One event per finished step, then a closing event with the outcome and the trace."""
    graph, config = app.state.graph, {"configurable": {"thread_id": run_id}}
    run = runs[run_id]
    try:
        async for update in graph.astream(payload, config=config, stream_mode="updates"):
            for node, values in update.items():
                if node == "__interrupt__":
                    continue
                data = {k: values[k] for k in SHOW if k in (values or {})}
                run["state"].update(data)
                log = (values or {}).get("audit_log", [])
                yield {"type": "step", "step": node, "data": data, "log": [line.split(": ", 1)[-1] for line in log[run["logged"]:]]}
                run["logged"] = max(run["logged"], len(log))
        review = await pending_review(graph, config)
        status = "needs_review" if review is not None else run["state"].get("status")
        run["state"]["status"] = status
        if review is not None:
            run["state"]["overall_confidence"] = review["overall_confidence"]
        trace = telemetry.get_trace(run_id)
        tools = [{"name": s["name"], "ms": s["ms"]} for s in trace["spans"] if s["name"].startswith("mcp.")]
        yield {"type": "done", "run_id": run_id, "status": status, "overall_confidence": run["state"].get("overall_confidence"),
               "steps": {s["name"][5:]: s["ms"] for s in trace["spans"] if s["name"].startswith("node.")}, "tools": tools, "summary": trace["summary"],
               "models": sorted({s["attributes"]["gen_ai.request.model"] for s in trace["spans"] if "gen_ai.request.model" in s["attributes"]})}
    except Exception:  # the visitor gets a plain message, the log gets the details
        import logging

        logging.getLogger("invoiceflow.live").exception("run %s failed", run_id)
        yield {"type": "error", "message": "This run failed on the server. Try another invoice."}
    finally:
        if run.pop("delete", False):
            path.unlink(missing_ok=True)


def _start(path: Path, delete: bool) -> StreamingResponse:
    run_id = uuid.uuid4().hex
    runs[run_id] = {"state": {}, "logged": 0, "delete": delete}
    while len(runs) > MAX_RUNS:
        old, _ = runs.popitem(last=False)
        app.state.graph.checkpointer.delete_thread(old)

    async def body():
        yield _sse({"type": "start", "run_id": run_id})
        async for event in _run(run_id, path, {"invoice_id": run_id, "file_path": str(path)}):
            yield _sse(event)

    return StreamingResponse(body(), media_type="text/event-stream", headers={"cache-control": "no-store", "x-accel-buffering": "no"})


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/runs/sample/{name}")
async def run_sample(name: str, request: Request) -> StreamingResponse:
    sample = SAMPLES.get(name)
    if sample is None:
        raise HTTPException(404, "There is no such sample")
    _guard(request)
    if sample["model"] and not model_budget.hit("all"):
        raise HTTPException(503, "Today's budget for the language model is used up. The recorded run still works.")
    return _start(SAMPLES_DIR / sample["file"], delete=False)


@app.post("/runs/upload")
async def run_upload(file: UploadFile, request: Request) -> StreamingResponse:
    _guard(request)
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise HTTPException(413, "The file is larger than 3 MB.")
    pdf = content[:5] == b"%PDF-"
    path = Path(tempfile.gettempdir()) / f"{uuid.uuid4().hex}{'.pdf' if pdf else '.xml'}"
    path.write_bytes(content)
    try:
        xml = einvoice.embedded_xml(path) if pdf else content
        if xml is None:
            raise HTTPException(422, "This PDF has no e-invoice inside. The online demo reads XRechnung and ZUGFeRD files; for ordinary PDFs run it on your own computer.")
        einvoice.parse(xml)
    except einvoice.NotAnEInvoice as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(422, "This is not an XRechnung or ZUGFeRD invoice.") from exc
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    return _start(path, delete=True)


class Decision(BaseModel):
    decision: Literal["approve", "reject"]


@app.post("/runs/{run_id}/decision")
async def decide(run_id: str, body: Decision) -> dict:
    run = runs.get(run_id)
    if run is None:
        raise HTTPException(404, "This run is no longer on the server. Start it again.")
    if run["state"].get("status") != "needs_review":
        raise HTTPException(409, "This invoice is not waiting for a decision.")
    run["state"]["status"] = "deciding"
    events = [e async for e in _run(run_id, Path(), Command(resume={"decision": body.decision, "corrections": None}))]
    return events[-1]


@app.get("/runs/{run_id}/excel")
async def excel(run_id: str) -> Response:
    run = runs.get(run_id)
    if run is None or not run["state"].get("extracted"):
        raise HTTPException(404, "This run is no longer on the server. Start it again.")
    s = run["state"]
    return Response(workbook(s["status"] or "", s["extracted"], s.get("validation_issues", []), s.get("match_result")),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"content-disposition": 'attachment; filename="invoice.xlsx"'})
