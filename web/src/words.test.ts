import assert from "node:assert/strict";
import test from "node:test";
import { sseParser } from "./api.ts";
import { describe, explain, money } from "./words.ts";

test("events survive being cut anywhere", () => {
  const text = 'data: {"type":"start","run_id":"ü1"}\n\ndata: {"type":"error","message":"a\\n\\nb"}\n\n';
  for (let cut = 0; cut <= text.length; cut++) {
    const p = sseParser();
    const got = [...p(text.slice(0, cut)), ...p(text.slice(cut))];
    assert.deepEqual(got, [{ type: "start", run_id: "ü1" }, { type: "error", message: "a\n\nb" }]);
  }
});

test("amounts keep their currency", () => {
  assert.equal(money(5926.2, "EUR"), "EUR 5,926.20");
  assert.equal(money(null), "missing");
});

test("a step says when something is wrong", () => {
  const match_result = { po_found: true, vendor_verified: true, all_matched: false, line_item_results: [{ sku: "A", description: "", invoice_qty: 20, invoice_unit_price: 1, po_qty: 10, po_unit_price: 1, status: "qty_mismatch" }] };
  const d = describe("matching", { match_result }, {});
  assert.ok(d.bad && d.text.startsWith("1 of 1 line"));
});

test("an unknown reason code is still readable", () => {
  assert.equal(explain({ reason_code: "NEW_CHECK", message: "m", severity: "error" }).title, "new check");
});
