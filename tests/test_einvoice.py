"""XRechnung (UBL and CII) and ZUGFeRD, against KoSIT's official test invoices and the demo samples."""
import os
from pathlib import Path

import pytest

from agent import einvoice
from agent.graph import build_graph, pending_review
from agent.nodes.validation import EPSILON

ROOT = Path(__file__).resolve().parent.parent
# CI also runs this on the complete suite: XRECHNUNG_SUITE=<unpacked release> pytest tests/test_einvoice.py
OFFICIAL = sorted(Path(os.environ.get("XRECHNUNG_SUITE", ROOT / "tests" / "fixtures" / "xrechnung")).rglob("*.xml"))


def run(path, invoice_id="e"):
    import asyncio

    from langgraph.checkpoint.memory import MemorySaver

    graph, cfg = build_graph(MemorySaver()), {"configurable": {"thread_id": invoice_id}}

    async def go():
        return await graph.ainvoke({"invoice_id": invoice_id, "file_path": str(path)}, config=cfg), await pending_review(graph, cfg)

    return asyncio.run(go())


def codes(state):
    return {i["reason_code"] for i in state["validation_issues"]}


def test_the_official_files_are_there():
    assert len(OFFICIAL) >= (86 if "XRECHNUNG_SUITE" in os.environ else 54)


@pytest.mark.parametrize("path", OFFICIAL, ids=lambda p: p.stem)
def test_official_invoice_is_read_completely_and_adds_up(path):
    _, _, inv = einvoice.parse(path.read_bytes())
    assert inv.invoice_number and inv.vendor_name and inv.invoice_date and inv.line_items
    assert abs(sum(li.line_total for li in inv.line_items) + inv.adjustments - inv.subtotal) <= EPSILON
    assert abs(inv.subtotal + (inv.tax_amount or 0) - inv.total) <= EPSILON


def test_the_adds_up_check_can_fail():
    _, _, inv = einvoice.parse((ROOT / "samples" / "desks.xml").read_bytes().replace(b">3345.09<", b">3345.90<"))
    assert abs(inv.subtotal + inv.tax_amount - inv.total) > EPSILON


@pytest.mark.parametrize("name", ["desks.xml", "docks.pdf"])
def test_clean_e_invoices_are_approved_without_a_model(name, catalog_and_store, monkeypatch):
    from agent import llm

    def no_model(*_):
        raise AssertionError("a structured invoice must not reach the model")

    monkeypatch.setattr(llm, "_mock_extract", no_model)
    monkeypatch.setattr(llm, "_mock_classify", no_model)
    state, review = run(ROOT / "samples" / name)
    assert review is None and state["status"] == "auto_approved" and state["validation_issues"] == []


def test_zugferd_page_and_data_that_disagree_go_to_a_person(catalog_and_store):
    state, review = run(ROOT / "samples" / "chairs.pdf")
    assert review is not None and "HYBRID_MISMATCH" in codes(state)
    assert state["match_result"]["line_item_results"][0]["status"] == "qty_mismatch"


def test_invoice_in_another_currency_than_the_order(tmp_path, catalog_and_store):
    p = tmp_path / "usd.xml"
    p.write_bytes((ROOT / "samples" / "desks.xml").read_bytes().replace(b"EUR", b"USD"))
    state, review = run(p)
    assert review is not None and "CURRENCY_MISMATCH" in codes(state)


def test_document_level_discount_is_part_of_the_net_total(tmp_path, catalog_and_store):
    xml = (ROOT / "samples" / "desks.xml").read_text("utf-8")
    xml = xml.replace('<cbc:TaxExclusiveAmount currencyID="EUR">2811.00', '<cbc:TaxExclusiveAmount currencyID="EUR">2711.00').replace(
        '<cbc:PayableAmount', '<cbc:AllowanceTotalAmount currencyID="EUR">100.00</cbc:AllowanceTotalAmount><cbc:PayableAmount')
    _, _, inv = einvoice.parse(xml.encode())
    assert inv.adjustments == -100 and abs(sum(li.line_total for li in inv.line_items) + inv.adjustments - inv.subtotal) <= EPSILON


BOMB = b'<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><x>&b;</x>'
XXE = b'<!DOCTYPE x [<!ENTITY f SYSTEM "file:///etc/passwd">]><x>&f;</x>'


@pytest.mark.parametrize("xml", [b"", b"hello", b"<a><b></a>", b"<html/>", BOMB, XXE, b" " * (einvoice.MAX_XML_BYTES + 1)])
def test_anything_else_is_refused(xml):
    with pytest.raises(einvoice.NotAnEInvoice):
        einvoice.parse(xml)


def test_text_where_a_number_belongs_is_refused():
    xml = (ROOT / "samples" / "desks.xml").read_bytes().replace(b">3345.09<", b">a lot<")
    with pytest.raises(einvoice.NotAnEInvoice):
        einvoice.parse(xml)


def test_an_ordinary_pdf_has_no_e_invoice():
    assert einvoice.embedded_xml(ROOT / "samples" / "monitors.pdf") is None
