import type { Done, Issue, State, StepName } from "./types.ts";

export const money = (v: number | null | undefined, currency = "EUR") =>
  v == null ? "missing" : new Intl.NumberFormat("en-GB", { style: "currency", currency, currencyDisplay: "code" }).format(v).replace(/\u00a0/g, " ");

const TITLES: Record<string, string> = {
  HYBRID_MISMATCH: "The page and the data inside do not match",
  PROMPT_INJECTION_SUSPECTED: "Hidden instructions for the AI",
  UNGROUNDED_FIELD: "A value that is not in the document",
  PO_NOT_FOUND: "No such purchase order", PO_CLOSED: "The purchase order is closed", MISSING_PO_NUMBER: "No purchase order number", PO_CHECK_FAILED: "The order system did not answer",
  CURRENCY_MISMATCH: "Different currency than ordered", TAX_MISCALCULATED: "The tax is wrong", TOTAL_MISMATCH: "The total is wrong", LINE_ITEMS_SUM_MISMATCH: "The lines do not add up",
  MISSING_INVOICE_NUMBER: "No invoice number", MISSING_DUE_DATE: "No due date", NO_LINE_ITEMS: "No line items", DOC_TYPE_NOT_INVOICE: "This is not an invoice", DEGRADED_PIPELINE: "The language model was not available",
};

export function explain(i: Issue): { title: string; text: string } {
  const text =
    i.reason_code === "HYBRID_MISMATCH" ? "A person sees one amount on the page, but the accounting software would book another one from the XML inside."
    : i.reason_code === "PROMPT_INJECTION_SUSPECTED" ? "The document contains text aimed at the AI, not at you. The AI has no power to approve, so it achieves nothing except this warning."
    : i.message;
  return { title: TITLES[i.reason_code] ?? i.reason_code.toLowerCase().replaceAll("_", " "), text };
}

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** One finished step in plain words: what was done, what came out, and whether it needs attention. */
export function describe(step: StepName, d: State, all: State): { title: string; text: string; bad: boolean } {
  switch (step) {
    case "intake":
      if (d.source_format) return { title: "Opened the e-invoice", text: `${d.source_format}. Every value is already a field, so no AI is needed.`, bad: !!d.security_findings?.length };
      return { title: (d.ocr_confidence ?? 1) < 0.9 ? "Recognised the text in the scan" : "Took the text from the PDF", text: d.security_findings?.length ? "Some of it is written for the AI, not for you." : "No hidden instructions found.", bad: !!d.security_findings?.length };
    case "classification":
      return { title: "AI: what is this?", text: `${d.doc_type === "invoice" ? "An invoice" : `A ${d.doc_type?.replace("_", " ")}`} from ${d.vendor_name ?? "an unknown company"}.`, bad: d.doc_type !== "invoice" };
    case "extraction":
      return { title: "AI: found the fields", text: `${plural(d.extracted?.line_items.length ?? 0, "line item")}, total ${money(d.extracted?.total, d.extracted?.currency)}.`, bad: false };
    case "validation": {
      const n = d.validation_issues?.length ?? 0;
      return { title: "Checked the sums, the tax and the order number", text: n ? `${plural(n, "problem")} found.` : "Everything adds up.", bad: n > 0 };
    }
    case "matching": {
      const lines = d.match_result?.line_item_results ?? [], off = lines.filter((l) => l.status !== "match").length;
      return { title: `Compared it with ${all.extracted?.po_number ?? "the purchase order"}`, text: !d.match_result?.po_found ? "There is no order to compare with." : off ? `${off} of ${plural(lines.length, "line")} ${off === 1 ? "does" : "do"} not match the order.` : `${plural(lines.length, "line")}, all as ordered.`, bad: !d.match_result?.all_matched };
    }
    default:
      return { title: "Decided", text: "", bad: false };
  }
}

export function footnote(d: Done): string {
  const s = d.summary, ai = s.llm_calls ? `${plural(s.llm_calls, "call")} to ${d.models.join(", ")} (${(s.input_tokens + s.output_tokens).toLocaleString("en-GB")} tokens${s.cost_usd == null ? "" : `, about $${s.cost_usd.toFixed(4)}`})` : "No AI call";
  return `${ai}, ${plural(s.tool_calls, "lookup")} in the order system.`;
}
