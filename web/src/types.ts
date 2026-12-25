export type LineItem = { sku: string | null; description: string; quantity: number; unit_price: number; line_total: number };
export type Invoice = {
  invoice_number: string | null; po_number: string | null; vendor_name: string | null; invoice_date: string | null; due_date: string | null;
  currency: string; line_items: LineItem[]; subtotal: number | null; tax_amount: number | null; total: number | null;
};
export type Issue = { reason_code: string; message: string; severity: "error" | "warning" };
export type MatchLine = { sku: string | null; description: string; invoice_qty: number; invoice_unit_price: number; po_qty: number | null; po_unit_price: number | null; status: string };
export type Match = { po_found: boolean; vendor_verified: boolean; line_item_results: MatchLine[]; all_matched: boolean };
export type State = {
  source_format?: string; doc_type?: string; vendor_name?: string | null; extracted?: Invoice; validation_issues?: Issue[]; match_result?: Match;
  security_findings?: string[]; ocr_confidence?: number; status?: Status;
};
export type Status = "auto_approved" | "approved" | "rejected" | "needs_review";
export type StepName = "intake" | "classification" | "extraction" | "validation" | "matching" | "human_review";
export type Done = {
  type: "done"; run_id: string; status: Status; overall_confidence: number; steps: Partial<Record<StepName, number>>; tools: { name: string; ms: number }[]; models: string[];
  summary: { llm_calls: number; input_tokens: number; output_tokens: number; cost_usd: number | null; tool_calls: number };
};
export type Event = { type: "start"; run_id: string } | { type: "step"; step: StepName; data: State; log: string[] } | Done | { type: "error"; message: string };
export type Sample = { id: string; file: string; title: string; kind: string; model: boolean; teaser: string };
export type Recording = { recorded: string; events: Event[] };
