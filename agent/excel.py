"""One processed invoice as an Excel workbook: fields, line items against the purchase order, and what was flagged."""
from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

FIELDS = [("Invoice number", "invoice_number"), ("PO number", "po_number"), ("Vendor", "vendor_name"), ("Invoice date", "invoice_date"),
          ("Due date", "due_date"), ("Currency", "currency"), ("Net total", "subtotal"), ("Tax", "tax_amount"), ("Total", "total")]


def _write(ws, rows: list[list[Any]], header: bool = True) -> None:
    for r, row in enumerate(rows, 1):
        for c, value in enumerate(row, 1):
            cell = ws.cell(r, c, value)
            if isinstance(value, str):
                cell.data_type = "s"  # text from a document must never become a formula
            elif isinstance(value, float):
                cell.number_format = "#,##0.00"
            if header and r == 1:
                cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4D3A")
    for c in range(1, max(map(len, rows)) + 1):
        ws.column_dimensions[get_column_letter(c)].width = min(60, 3 + max(len(str(row[c - 1])) for row in rows if len(row) >= c and row[c - 1] is not None))


def workbook(status: str, extracted: dict, issues: list[dict], match: dict | None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Invoice"
    _write(ws, [["Field", "Value"], ["Status", status.replace("_", " ")], *[[label, extracted.get(key)] for label, key in FIELDS]])
    results = {(r["sku"], r["description"]): r for r in (match or {}).get("line_item_results", [])}
    rows = [["SKU", "Description", "Quantity", "Unit price", "Line total", "PO quantity", "PO unit price", "Check"]]
    for li in extracted.get("line_items") or []:
        r = results.get((li["sku"], li["description"]), {})
        rows.append([li["sku"], li["description"], li["quantity"], li["unit_price"], li["line_total"], r.get("po_qty"), r.get("po_unit_price"), r.get("status", "").replace("_", " ")])
    _write(wb.create_sheet("Line items"), rows)
    _write(wb.create_sheet("Findings"), [["Code", "Severity", "What was found"], *[[i["reason_code"], i["severity"], i["message"]] for i in issues]])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
