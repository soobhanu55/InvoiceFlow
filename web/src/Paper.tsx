import { useState } from "react";
import type { Invoice, Status } from "./types.ts";
import { money } from "./words.ts";

const STAMP: Partial<Record<Status, string>> = { auto_approved: "Approved", approved: "Approved", rejected: "Rejected" };

/** The document as a person would see it. An XML invoice has no page, so its data is laid out as one. */
export function Paper({ title, page, xml, invoice, status }: { title: string; page: string | null; xml: string | null; invoice?: Invoice; status: Status | null }) {
  const [raw, setRaw] = useState(false);
  return (
    <figure className="paper">
      <div className="sheet">
        {page ? <img src={page} alt={`Page 1 of the invoice “${title}”`} />
          : raw && xml ? <pre>{xml.replace(/></g, ">\n<").slice(0, 9000)}</pre>
          : invoice ? <Laid invoice={invoice} /> : <div className="blank" />}
        {status && STAMP[status] && <div className={`stamp ${status === "rejected" ? "no" : "yes"}`} key={status}>{STAMP[status]}</div>}
      </div>
      <figcaption>{page ? title : <>{title}. An e-invoice has no page, so this is its data laid out as one.{xml && <> <button type="button" className="link" onClick={() => setRaw(!raw)}>{raw ? "Show it laid out" : "Show the real file"}</button></>}</>}</figcaption>
    </figure>
  );
}

function Laid({ invoice: v }: { invoice: Invoice }) {
  return (
    <div className="laid">
      <h3>{v.vendor_name ?? "Unknown vendor"}</h3>
      <dl><dt>Invoice</dt><dd>{v.invoice_number ?? "missing"}</dd><dt>Order</dt><dd>{v.po_number ?? "missing"}</dd><dt>Date</dt><dd>{v.invoice_date ?? "missing"}</dd><dt>Due</dt><dd>{v.due_date ?? "missing"}</dd></dl>
      <table>
        <tbody>{v.line_items.slice(0, 14).map((l, i) => <tr key={i}><td>{l.description}<small>{l.sku}</small></td><td className="num">{l.quantity} × {money(l.unit_price, v.currency)}</td><td className="num">{money(l.line_total, v.currency)}</td></tr>)}</tbody>
        <tfoot><tr><td colSpan={2}>Net</td><td className="num">{money(v.subtotal, v.currency)}</td></tr><tr><td colSpan={2}>Tax</td><td className="num">{money(v.tax_amount, v.currency)}</td></tr><tr className="sum"><td colSpan={2}>Total</td><td className="num">{money(v.total, v.currency)}</td></tr></tfoot>
      </table>
      {v.line_items.length > 14 && <p>and {v.line_items.length - 14} more lines</p>}
    </div>
  );
}
