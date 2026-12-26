import { useEffect, useRef, useState } from "react";
import samplesJson from "../../samples/samples.json";
import { API, ApiError, decide, stream, wake } from "./api.ts";
import { Paper } from "./Paper.tsx";
import type { Done, Event, Recording, Sample, State, Status, StepName } from "./types.ts";
import { describe, explain, footnote, money } from "./words.ts";

const SAMPLES = samplesJson as Sample[];
const REPO = "https://github.com/soobhanu55/InvoiceFlow";
type Step = { step: StepName; data: State };
type Run = { title: string; page: string | null; xml: string | null; steps: Step[]; all: State; done: Done | null; error: string | null; recorded: string | null; busy: boolean };
const EMPTY: Run = { title: "", page: null, xml: null, steps: [], all: {}, done: null, error: null, recorded: null, busy: true };
const pause = (ms: number) => new Promise((r) => setTimeout(r, matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : ms));

async function* replay(id: string): AsyncGenerator<Event> {
  const r = await fetch(`/recordings/${id}.json`);
  if (!r.ok) throw new ApiError("The server is still starting. Try again in a moment.");
  for (const e of ((await r.json()) as Recording).events) { if (e.type === "step" && (e.step === "classification" || e.step === "extraction")) await pause(700); yield e; }
}

export function App() {
  const [server, setServer] = useState<"starting" | "ready" | "off">("starting");
  const [picked, setPicked] = useState<string | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const token = useRef(0);
  const desk = useRef<HTMLElement>(null);
  const file = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const c = new AbortController();
    wake(c.signal).then((ok) => { if (!c.signal.aborted) setServer(ok ? "ready" : "off"); });
    return () => c.abort();
  }, []);

  async function play(events: AsyncGenerator<Event>, first: Run) {
    const mine = ++token.current;
    const update = (f: (r: Run) => Run) => { if (token.current === mine) setRun((r) => (r ? f(r) : r)); };
    setRun(first);
    setNotice(null);
    if (innerWidth < 900) requestAnimationFrame(() => desk.current?.scrollIntoView({ behavior: "smooth" }));
    try {
      for await (const e of events) {
        if (token.current !== mine) return;
        if (e.type === "step") {
          await pause(520); // the checks take milliseconds; this makes them possible to follow
          update((r) => ({ ...r, steps: e.step === "human_review" ? r.steps : [...r.steps, e], all: { ...r.all, ...e.data } }));
        } else if (e.type === "done") { await pause(420); update((r) => ({ ...r, done: e, all: { ...r.all, status: e.status }, busy: false })); }
        else if (e.type === "error") update((r) => ({ ...r, error: e.message, busy: false }));
      }
    } catch (e) {
      update((r) => ({ ...r, error: e instanceof ApiError ? e.message : "The connection was lost. Try again.", busy: false }));
    }
  }

  async function pick(s: Sample) {
    setPicked(s.id);
    const xml = s.file.endsWith(".xml") ? await fetch(`/pages/${s.file}`).then((r) => (r.ok ? r.text() : null), () => null) : null;
    const base = { ...EMPTY, title: s.title, page: xml ? null : `/pages/${s.id}.png`, xml };
    const recorded = async () => ({ ...base, recorded: ((await fetch(`/recordings/${s.id}.json`).then((r) => r.json(), () => null)) as Recording | null)?.recorded ?? null });
    if (server !== "ready") return play(replay(s.id), await recorded());
    const live = stream(`/runs/sample/${s.id}`);
    let first: IteratorResult<Event>;
    try { first = await live.next(); } catch (e) { // the daily budget is used up or the server is away: show the recording instead
      await play(replay(s.id), await recorded());
      if (e instanceof ApiError) setNotice(e.message);
      return;
    }
    return play((async function* () { if (!first.done) yield first.value; yield* live; })(), base);
  }

  async function upload(f: File | undefined) {
    if (!f) return;
    if (server !== "ready") return setNotice("The server is still starting. Your own file can be checked in a moment.");
    const xml = f.name.toLowerCase().endsWith(".xml") && f.size < 3e6 ? await f.text() : null;
    const body = new FormData();
    body.append("file", f);
    const live = stream("/runs/upload", body);
    try {
      const first = await live.next();
      setPicked(null);
      await play((async function* () { if (!first.done) yield first.value; yield* live; })(), { ...EMPTY, title: f.name, xml });
    } catch (e) { setNotice(e instanceof ApiError ? e.message : "The file could not be sent. Check your connection and try again."); }
  }

  async function answer(decision: "approve" | "reject") {
    if (!run?.done) return;
    const status: Status = decision === "approve" ? "approved" : "rejected";
    if (!run.recorded) {
      try { await decide(run.done.run_id, decision); } catch (e) { return setNotice(e instanceof ApiError ? e.message : "The decision was not saved. Try again."); }
    }
    setRun((r) => r && r.done && { ...r, done: { ...r.done, status }, all: { ...r.all, status } });
  }

  return (
    <div onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={(e) => { if (!e.relatedTarget) setDragging(false); }}
      onDrop={(e) => { e.preventDefault(); setDragging(false); upload(e.dataTransfer.files[0]); }} className={dragging ? "dragging" : ""}>
      <header>
        <strong>InvoiceFlow</strong>
        <span className={`server ${server}`}>{server === "ready" ? "Live" : server === "starting" ? "Server is starting, recorded runs until then" : "Server is off, showing recorded runs"}</span>
        <a href={REPO}>GitHub</a>
      </header>
      <main>
        <section className="intro">
          <h1>Watch an invoice get checked</h1>
          <p>The agent reads it, does the sums again and compares it with the purchase order. If everything fits, it is approved. If something is off, it stops and asks you.</p>
        </section>

        <div className="samples" role="group" aria-label="Sample invoices">
          {SAMPLES.map((s) => (
            <button key={s.id} type="button" aria-pressed={picked === s.id} onClick={() => pick(s)}>
              <small>{s.kind}</small><b>{s.title}</b><span>{s.teaser}</span>
            </button>
          ))}
        </div>
        <p className="own">
          <button type="button" className="link" onClick={() => file.current?.click()}>Check your own e-invoice</button> (XRechnung or ZUGFeRD), or drop it anywhere. It is read by code only, never sent to the AI, and deleted right after.
          <input ref={file} type="file" accept=".xml,.pdf" hidden onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
        </p>
        {notice && <p className="notice" role="alert">{notice}</p>}

        <section className="desk" ref={desk} aria-label="The invoice and its checks">
          {run ? (<>
            <Paper title={run.title} page={run.page} xml={run.xml} invoice={run.all.extracted} status={run.done?.status ?? null} />
            <Trail run={run} onDecide={answer} />
          </>) : <p className="empty">Pick an invoice above. “Ten chairs, or twenty?” is a good first one.</p>}
        </section>

        <section className="how">
          <h2>Why it can be trusted with money</h2>
          <div>
            <p><b>The AI only reads.</b> It fills in the fields and has no way to approve anything. Fixed rules check the sums, the tax and the order, and they decide.</p>
            <p><b>It cannot make things up.</b> Every number and name it returns must also be in the document. If one is not, a person looks at it.</p>
            <p><b>When in doubt, it stops.</b> A wrong price, a missing order or a service that does not answer all end the same way: with a question to you.</p>
          </div>
          <p>From 1 January 2027, companies in Germany with a turnover above EUR 800,000 must send e-invoices to other companies. This demo reads both common formats. For a legal conformity check, use the <a href="https://github.com/itplr-kosit/validator">official validator</a>. The companies and orders here are made up.</p>
        </section>
      </main>
      <footer><a href="https://bhanu-prakash-portfolio-one.vercel.app/impressum.html">Impressum</a> · Built by Bhanu Prakash with LangGraph, FastAPI and React, running on Azure. <a href={`${API}/docs`}>API</a> · <a href={REPO}>Code</a>. No cookies, no tracking.</footer>
    </div>
  );
}

function Trail({ run, onDecide }: { run: Run; onDecide: (d: "approve" | "reject") => void }) {
  const issues = run.all.validation_issues ?? [], lines = run.all.match_result?.line_item_results ?? [], status = run.done?.status, currency = run.all.extracted?.currency;
  return (
    <div className="trail" aria-live="polite">
      {run.recorded && <p className="recorded">Recorded run from {run.recorded}. Live runs start as soon as the server is awake.</p>}
      <ol>
        {run.steps.map(({ step, data }) => { const d = describe(step, data, run.all); return <li key={step} className={d.bad ? "bad" : "ok"}><b>{d.title}</b><span>{d.text}</span></li>; })}
        {run.busy && <li className="busy"><b>Working…</b></li>}
      </ol>
      {run.error && <p className="notice" role="alert">{run.error}</p>}
      {run.done && status && (<>
        {issues.length > 0 && <ul className="issues">{issues.map((i, n) => { const x = explain(i); return <li key={n}><b>{x.title}</b><span>{x.text}</span></li>; })}</ul>}
        {lines.some((l) => l.status !== "match") && (
          <div className="scroll"><table>
            <thead><tr><th>Item</th><th className="num">Ordered</th><th className="num">Invoiced</th></tr></thead>
            <tbody>{lines.map((l, n) => (
              <tr key={n} className={l.status === "match" ? "" : "off"}><td>{l.description}</td><td className="num">{l.po_qty == null ? "not ordered" : `${l.po_qty} × ${money(l.po_unit_price, currency)}`}</td><td className="num">{l.invoice_qty} × {money(l.invoice_unit_price, currency)}</td></tr>
            ))}</tbody>
          </table></div>
        )}
        <div className={`verdict ${status}`}>
          {status === "needs_review" ? (<>
            <h2>Would you pay {money(run.all.extracted?.total, currency)}?</h2>
            <div><button type="button" className="reject" onClick={() => onDecide("reject")}>Reject it</button><button type="button" className="approve" onClick={() => onDecide("approve")}>Approve anyway</button></div>
          </>) : <h2>{status === "auto_approved" ? "Approved. Nobody had to look at it." : status === "approved" ? "Approved by you." : "Rejected by you."}</h2>}
        </div>
        <p className="foot">{footnote(run.done)}{!run.recorded && <> <a href={`${API}/runs/${run.done.run_id}/excel`}>Download as Excel</a></>}</p>
      </>)}
    </div>
  );
}
