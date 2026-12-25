# InvoiceFlow: watch an invoice get checked

An AI agent reads an invoice, does the sums again and compares it with the purchase order. If everything fits, it is approved. If something is off, it stops and asks a person.

**[Try it live](https://invoiceflowlive.z1.web.core.windows.net)** on six samples, or with your own XRechnung or ZUGFeRD file.

![The page says ten chairs, the data inside charges for twenty](docs/live.jpg)

That invoice shows ten chairs on the page. The machine-readable data inside the same PDF charges for twenty, and that is what accounting software would book. InvoiceFlow compares both.

**Why now.** German companies must be able to *receive* structured e-invoices since 1 January 2025. *Sending* them becomes mandatory on 1 January 2027 above EUR 800,000 turnover and on 1 January 2028 for everyone else ([overview](https://www.cleartax.com/de/en/b2b-e-invoicing-germany); check the BMF guidance for your case). Ordinary PDFs and scans will not disappear, so it reads both.

| What comes in | How it is read |
|---|---|
| XRechnung (UBL or CII XML), ZUGFeRD / Factur-X PDF | Exactly, by code. No AI, no cost, nothing to misread. |
| Ordinary PDF | Text layer, then a language model with structured output |
| Scan or photo | Text recognition (Tesseract), then the language model |

## How it works

```
intake (OCR / XML) → classification (LLM) → extraction (LLM) → validation (rules + PO lookup)
              └────── e-invoice: skips the model ──────^
             → matching (MCP: lookup_po / lookup_vendor / get_catalog_item)
             → human_review → auto-approve, or interrupt() and wait for a person
```

MCP server runs as a genuinely separate process (stdio or SSE), not an in-process function call. `human_review` uses LangGraph's native `interrupt()` — the run actually pauses, persisted via SQLite, and resumes exactly where it left off once a human decides.

## Results

- **All 86 invoices of the official [XRechnung test suite](https://github.com/itplr-kosit/xrechnung-testsuite) (2026-08-31) are read completely**, and lines, discounts, tax and total add up in every one. CI repeats this on the full suite. This reads invoices, it does not certify them: use the [KoSIT validator](https://github.com/itplr-kosit/validator) for legal conformity.
- **21 of 21 purpose-built cases with a real model** (gpt-4.1-mini on Azure OpenAI, one run on 25 December 2026): 5 clean invoices approved, 16 faulty ones sent to a person. One invoice costs less than $0.001.
- All 21 purpose-built test cases (5 clean, 16 deliberately malformed) → **21/21 correct reason codes**.
- **Harness bug found and fixed:** an earlier version of this harness reported 16 of those 21 as FAIL. Root cause: it looked for an `__interrupt__` key in the `ainvoke()` result, which only exists in newer LangGraph releases, so on older ones every paused run looked finished. The API had the same flaw (its review queue and resume flow rely on it). Both now read the checkpointed state (`agent.graph.pending_review`), and the harness reports a real **21/21** through the real MCP server over stdio.
- **186 Python tests with 89% line coverage, plus 4 for the page** (CI fails below 80%): validation and matching rules, the end-to-end graph with auto-approve / approve / edit / reject paths, every FastAPI endpoint, intake branches, the output store, the MCP catalog tools, and the hardening below (retries, fallback, tracing, injection and tool-policy tests). The model code path is tested with stand-in chat models only; CI never calls a live provider, and without a key the 21-case harness uses the offline heuristic parser.

## Production hardening

**Observability.** Every run produces an OpenTelemetry span tree: one span per graph node, per model call (`gen_ai.*` attributes: model, input/output tokens, cost) and per MCP tool call. `GET /traces/{invoice_id}` returns it with a summary (pipeline ms, tokens, cost, errors). Set `OTEL_EXPORTER_OTLP_ENDPOINT` (and `OTEL_EXPORTER_OTLP_HEADERS` if your backend needs auth) to ship the same spans over OTLP/HTTP; a test in CI sends spans to a local OTLP receiver and decodes them, but I have not tried a hosted backend such as Langfuse. Cost is computed from a small price table that you can override (`LLM_PRICES_JSON`); a model without a known price is reported as unpriced, never guessed. With no API key the "model" is the heuristic parser, which costs 0 and is labelled `heuristic`.

**Reliability.** Every outside call runs under a timeout, retries transient failures with jittered backoff, and sits behind a per-dependency circuit breaker (`GET /health/dependencies`). Failures are classified (timeout, rate limit, unavailable, invalid output, policy). If the first chat model fails the next one in the chain answers; if all fail, the heuristic parser runs, confidence is capped, and a `DEGRADED_PIPELINE` issue forces human review. If the ERP/catalog tools fail for good, the invoice gets a `PO_CHECK_FAILED` issue and goes to review instead of returning a 500. The graph has no loops, so there is no runaway-iteration case. [Failure-injection results](docs/reliability_eval.md): across 420 runs with 10–100% injected faults, 0 crashes and 0 unsafe approvals; the price of failing safe is that clean invoices go to a person when a dependency stays down (12% of them at a 30% fault rate).

**Security.** The invoice is attacker-controlled text. Four layers, in order of how much they can be trusted ([measurements](docs/injection_eval.md)): (1) the model has no tools and cannot approve anything, since auto-approval needs every deterministic check (arithmetic, PO, vendor, line items) to pass, so even a model reporting confidence 1.0 cannot approve a mismatched invoice; (2) **output grounding**: every extracted identifier, vendor name and amount must appear in the document text, so a model talked into reporting the values the PO expects produces an `UNGROUNDED_FIELD` and goes to a human (a test shows the same forgery is auto-approved with the check off); (3) MCP calls pass an allowlist with per-argument shape checks (SQL fragments, path traversal, extra or missing arguments are refused before reaching the server), non-object results are rejected, a server missing a required tool is refused, and every call - allowed, refused or failed - is written to an append-only audit log (`GET /audit/tools`); (4) a regex tripwire plus hidden-character stripping and prompt fencing. **The tripwire is weak and I measured it:** 100% on the 80 phrasings it was built on, **20% on 40 phrasings written afterwards**; a zero-shot 1.5B LLM judge gets about 52% on the same held-out set with a few false alarms and is not wired in. Set `API_KEY` to require an `X-API-Key` header on every route except the health check; the review/approve endpoints are otherwise open, so do not expose the API without it. Limits: grounding does not help when the document itself carries false values (that is ordinary PO matching), and it has not been tried against a live model that may reformat values; there is no per-user identity, only the shared key.

## The live demo

```
React page (Azure Storage) ──> agent/live.py (Azure Container Apps, sleeps when idle) ──> Azure OpenAI
                                        └──> MCP server with the order system
```

- **Visitors cannot spend the model budget or send it personal data.** The model only sees the bundled samples, at most 100 runs a day. Uploads must be e-invoices, are read by code and deleted after the run.
- **No keys.** The API reaches the model with its managed identity; key access is switched off.
- **It always works.** While the server wakes up, the page plays a recorded real run and says so.
- `agent/api.py`, with the open review queue, stays internal. Everything is set up by `deploy/deploy.sh` (Terraform). It shares a Container Apps environment, whose name you set in `deploy/variables.tf`.

Results can be downloaded as Excel. `n8n/invoice_intake_workflow.json` connects the internal API to an n8n workflow: a webhook takes the file, approved invoices go on, doubtful ones trigger a message.

## Run it

```bash
pip install -r requirements.txt
python mcp_server/db.py                          # seed mock ERP
python test_invoices/generate_test_invoices.py    # generate the 21 test cases
python test_invoices/run_tests.py                 # run them end-to-end, no server needed
```

The live demo on your own computer (no API key needed for the e-invoices):
```bash
uvicorn agent.live:app                    # API on localhost:8000
cd web && npm install && npm run dev      # page on localhost:5173
```

Full stack (API + dashboard + n8n):
```bash
docker compose up --build
# API: localhost:8000 · Dashboard: localhost:8501 · n8n: localhost:5678
```

No API key needed — classification/extraction fall back to a deterministic offline parser. Set `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `AZURE_OPENAI_ENDPOINT` (signs in with your `az login`) for the real LLM path.

## Use the MCP server with Claude Desktop

The ERP lookup server is a standalone MCP server, so any MCP client can use it, not just this agent. To give Claude Desktop the three tools (`lookup_po`, `lookup_vendor`, `get_catalog_item`), add this to `claude_desktop_config.json` (Settings → Developer → Edit Config) and restart Claude:

```json
{
  "mcpServers": {
    "invoice-catalog": {
      "command": "python",
      "args": ["/absolute/path/to/InvoiceFlow/mcp_server/server.py"]
    }
  }
}
```

Then ask Claude things like *"Is PO-1001 still open, and what's its total?"* and it answers from the ERP database through the tools. The database seeds itself on first start.

Check it works without Claude (spawns the server over stdio the same way Claude does, lists the tools, calls one):
```bash
python mcp_server/smoke_test.py
```

Full architecture diagram, all 21 test cases, and MCP server details in [`docs/DETAILS.md`](docs/DETAILS.md).
