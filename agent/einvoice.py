"""Structured e-invoices (EN 16931): XRechnung as UBL or CII XML, and ZUGFeRD / Factur-X PDFs with the XML inside.

These carry every value in a machine-readable field, so they are parsed exactly and never go through the language model.
This reads invoices. It does not certify them: for a legal conformity check use the official KoSIT validator.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from defusedxml.ElementTree import fromstring  # refuses entity bombs and external entities

from agent.state import ExtractedInvoice, LineItem

MAX_XML_BYTES = 5_000_000
UBL = "urn:oasis:names:specification:ubl:schema:xsd:"
NS = {
    "cac": UBL + "CommonAggregateComponents-2", "cbc": UBL + "CommonBasicComponents-2",
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
}
CREDIT_TYPES = {"81", "83", "381", "396", "532"}  # UNTDID 1001 codes that EN 16931 treats as credit notes


class NotAnEInvoice(ValueError):
    """Well-formed or not, this is not an XML invoice this module understands."""


def _t(node: ET.Element | None, path: str) -> str | None:
    el = node.find(path, NS) if node is not None else None
    return (el.text or "").strip() or None if el is not None else None


def _n(node: ET.Element | None, path: str) -> float | None:
    v = _t(node, path)
    return float(v) if v is not None else None


def _single_rate(rates: list[float | None]) -> float | None:
    """The tax rate if the whole invoice uses one, else None (the total is then checked without it)."""
    known = {r for r in rates if r is not None}
    return round(known.pop() / 100, 6) if len(known) == 1 else None


def _unit_price(price: float | None, per: float | None) -> float:
    return (price or 0.0) / (per or 1.0)  # prices may be quoted per 100 or per 1000 units


def _cii_date(node: ET.Element | None, path: str) -> str | None:
    v = _t(node, path + "/udt:DateTimeString")
    return f"{v[:4]}-{v[4:6]}-{v[6:8]}" if v and len(v) == 8 and v.isdigit() else v


def _ubl(root: ET.Element) -> tuple[str, ExtractedInvoice]:
    credit = root.tag.endswith("}CreditNote")
    line, qty = ("CreditNoteLine", "CreditedQuantity") if credit else ("InvoiceLine", "InvoicedQuantity")
    party, totals = root.find("cac:AccountingSupplierParty/cac:Party", NS), root.find("cac:LegalMonetaryTotal", NS)
    items = [
        LineItem(
            sku=_t(li, "cac:Item/cac:SellersItemIdentification/cbc:ID"),
            description=_t(li, "cac:Item/cbc:Name") or _t(li, "cac:Item/cbc:Description") or "",
            quantity=_n(li, f"cbc:{qty}") or 0.0,
            unit_price=_unit_price(_n(li, "cac:Price/cbc:PriceAmount"), _n(li, "cac:Price/cbc:BaseQuantity")),
            line_total=_n(li, "cbc:LineExtensionAmount") or 0.0,
        )
        for li in root.findall(f"cac:{line}", NS)
    ]
    currency = _t(root, "cbc:DocumentCurrencyCode") or "EUR"
    # A second TaxTotal in the accounting currency is allowed, so take the one in the document currency.
    tax = [a for a in root.findall("cac:TaxTotal/cbc:TaxAmount", NS) if a.get("currencyID", currency) == currency]
    code = _t(root, "cbc:CreditNoteTypeCode") or _t(root, "cbc:InvoiceTypeCode") or ""
    return "credit_note" if credit or code in CREDIT_TYPES else "invoice", ExtractedInvoice(
        invoice_number=_t(root, "cbc:ID"),
        po_number=_t(root, "cac:OrderReference/cbc:ID"),
        vendor_name=_t(party, "cac:PartyLegalEntity/cbc:RegistrationName") or _t(party, "cac:PartyName/cbc:Name"),
        invoice_date=_t(root, "cbc:IssueDate"),
        due_date=_t(root, "cbc:DueDate") or _t(root, "cac:PaymentMeans/cbc:PaymentDueDate"),
        currency=currency, line_items=items,
        subtotal=_n(totals, "cbc:TaxExclusiveAmount"),
        adjustments=(_n(totals, "cbc:ChargeTotalAmount") or 0.0) - (_n(totals, "cbc:AllowanceTotalAmount") or 0.0),
        tax_rate=_single_rate([float(p.text or 0) for p in root.findall("cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent", NS)]),
        tax_amount=float(tax[0].text or 0) if tax else None,
        total=_n(totals, "cbc:TaxInclusiveAmount"), extraction_confidence=1.0,
    )


def _cii(root: ET.Element) -> tuple[str, ExtractedInvoice]:
    doc, deal = root.find("rsm:ExchangedDocument", NS), root.find("rsm:SupplyChainTradeTransaction", NS)
    agreement = deal.find("ram:ApplicableHeaderTradeAgreement", NS) if deal is not None else None
    settle = deal.find("ram:ApplicableHeaderTradeSettlement", NS) if deal is not None else None
    totals = settle.find("ram:SpecifiedTradeSettlementHeaderMonetarySummation", NS) if settle is not None else None
    items = []
    for li in deal.findall("ram:IncludedSupplyChainTradeLineItem", NS) if deal is not None else []:
        price = li.find("ram:SpecifiedLineTradeAgreement/ram:NetPriceProductTradePrice", NS)
        items.append(LineItem(
            sku=_t(li, "ram:SpecifiedTradeProduct/ram:SellerAssignedID"),
            description=_t(li, "ram:SpecifiedTradeProduct/ram:Name") or "",
            quantity=_n(li, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity") or 0.0,
            unit_price=_unit_price(_n(price, "ram:ChargeAmount"), _n(price, "ram:BasisQuantity")),
            line_total=_n(li, "ram:SpecifiedLineTradeSettlement/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount") or 0.0,
        ))
    currency = _t(settle, "ram:InvoiceCurrencyCode") or "EUR"
    tax = [a for a in totals.findall("ram:TaxTotalAmount", NS) if a.get("currencyID", currency) == currency] if totals is not None else []
    rates = [float(p.text or 0) for p in settle.findall("ram:ApplicableTradeTax/ram:RateApplicablePercent", NS)] if settle is not None else []
    return "credit_note" if _t(doc, "ram:TypeCode") in CREDIT_TYPES else "invoice", ExtractedInvoice(
        invoice_number=_t(doc, "ram:ID"),
        po_number=_t(agreement, "ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID"),
        vendor_name=_t(agreement, "ram:SellerTradeParty/ram:Name"),
        invoice_date=_cii_date(doc, "ram:IssueDateTime"),
        due_date=_cii_date(settle, "ram:SpecifiedTradePaymentTerms/ram:DueDateDateTime"),
        currency=currency, line_items=items,
        subtotal=_n(totals, "ram:TaxBasisTotalAmount"),
        adjustments=(_n(totals, "ram:ChargeTotalAmount") or 0.0) - (_n(totals, "ram:AllowanceTotalAmount") or 0.0),
        tax_rate=_single_rate(rates), tax_amount=float(tax[0].text or 0) if tax else None,
        total=_n(totals, "ram:GrandTotalAmount"), extraction_confidence=1.0,
    )


def parse(xml: bytes) -> tuple[str, str, ExtractedInvoice]:
    """(format name, document type, invoice). Raises NotAnEInvoice for anything else, including hostile XML."""
    if len(xml) > MAX_XML_BYTES:
        raise NotAnEInvoice("XML is larger than 5 MB")
    try:
        root = fromstring(xml)
        if root.tag in (f"{{{UBL}Invoice-2}}Invoice", f"{{{UBL}CreditNote-2}}CreditNote"):
            return ("UBL", *_ubl(root))
        if root.tag == f"{{{NS['rsm']}}}CrossIndustryInvoice":
            return ("CII", *_cii(root))
    except NotAnEInvoice:
        raise
    except Exception as exc:  # malformed XML, forbidden entities, text where a number belongs
        raise NotAnEInvoice(f"not a readable XML invoice ({type(exc).__name__})") from exc
    raise NotAnEInvoice(f"unknown XML root element {root.tag[:80]!r}")


def text_of(xml: bytes) -> str:
    """Every value in the XML, one per line: what the injection scan and the grounding check look at."""
    return "\n".join(t for el in fromstring(xml).iter() if (t := (el.text or "").strip()))


def embedded_xml(pdf: Path) -> bytes | None:
    """The invoice XML inside a ZUGFeRD / Factur-X PDF, or None for an ordinary PDF."""
    from pypdf import PdfReader

    try:
        for name, contents in PdfReader(pdf).attachments.items():
            if name.lower() in ("factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml"):
                return contents[0]
    except Exception:  # a PDF whose attachments cannot be read is treated as an ordinary PDF
        return None
    return None
