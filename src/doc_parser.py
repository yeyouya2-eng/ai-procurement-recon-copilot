"""Document parsing utilities for PDF (pdfplumber) and CSV/Excel quote tables."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, BinaryIO

import pandas as pd
import pdfplumber

from src.models import ExtractedQuote, QuoteLineItem


def extract_pdf_pages(source: Path | bytes | BinaryIO) -> list[dict[str, Any]]:
    """Extract text and tables per page from a PDF file path, bytes, or file-like object."""
    if isinstance(source, (bytes, bytearray)):
        stream: Any = io.BytesIO(source)
    else:
        stream = source

    pages: list[dict[str, Any]] = []
    with pdfplumber.open(stream) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            tables = page.extract_tables() or []
            pages.append(
                {
                    "page_number": idx,
                    "text": text.strip(),
                    "tables": tables,
                }
            )
    return pages


def format_pages_for_llm(pages: list[dict[str, Any]]) -> str:
    """Combine page text and extracted table rows into a clean prompt context."""
    blocks: list[str] = []
    for p in pages:
        block = f"--- Page {p['page_number']} ---\n{p['text']}"
        if p["tables"]:
            table_lines = []
            for t_idx, table in enumerate(p["tables"], start=1):
                table_lines.append(f"[Table {t_idx}]")
                for row in table:
                    cleaned = [str(cell).replace("\n", " ").strip() if cell is not None else "" for cell in row]
                    table_lines.append(" | ".join(cleaned))
            block += "\n\nExtracted Tables:\n" + "\n".join(table_lines)
        blocks.append(block)
    return "\n\n".join(blocks)


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = re.sub(r"[^\d.\-]", "", str(val))
    return float(cleaned) if cleaned else default


def _clean_opt_str(val: Any) -> str | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if not s or s.upper() in {"N/A", "NA", "NONE", "NULL", "NOT PROVIDED", "NAN"}:
        return None
    return s


def parse_tabular_quote(source: Path | bytes | BinaryIO, filename: str) -> ExtractedQuote:
    """Parse CSV or Excel quotation/invoice table directly into ExtractedQuote."""
    ext = Path(filename).suffix.lower()
    if isinstance(source, (bytes, bytearray)):
        buf: Any = io.BytesIO(source)
    else:
        buf = source

    if ext in {".xlsx", ".xls"}:
        df = pd.read_excel(buf)
    else:
        df = pd.read_csv(buf)

    if df.empty:
        raise ValueError("Uploaded table is empty.")

    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    first = df.iloc[0]

    items: list[QuoteLineItem] = []
    for i, row in df.iterrows():
        qty = _to_float(row.get("quantity", row.get("qty", 0)))
        up = _to_float(row.get("unit_price", row.get("price", 0)))
        lt = _to_float(row.get("line_total", row.get("total", qty * up)))
        items.append(
            QuoteLineItem(
                line_no=int(_to_float(row.get("line_no", i + 1), i + 1)),
                po_number=_clean_opt_str(row.get("po_number")),
                item_code=str(row.get("item_code", row.get("sku", f"ITEM-{i+1}"))).strip(),
                description=str(row.get("description", row.get("item_name", ""))).strip(),
                unit=str(row.get("unit", "unit")).strip(),
                quantity=qty,
                unit_price=up,
                line_total=lt,
            )
        )

    grand_total = round(sum(item.line_total for item in items), 2)
    doc_type_raw = str(first.get("document_type", "Quotation")).strip().title()
    doc_type = doc_type_raw if doc_type_raw in {"Quotation", "Invoice"} else "Quotation"

    return ExtractedQuote(
        document_id=str(first.get("document_id", Path(filename).stem)).strip(),
        document_type=doc_type,  # type: ignore[arg-type]
        vendor_name=str(first.get("vendor_name", "Unknown Vendor")).strip(),
        vendor_brn=_clean_opt_str(first.get("vendor_brn")),
        po_number=_clean_opt_str(first.get("po_number")),
        currency=str(first.get("currency", "HKD")).strip().upper(),
        issue_date=_clean_opt_str(first.get("issue_date")),
        approval_ref=_clean_opt_str(first.get("approval_ref")),
        subtotal=grand_total,
        grand_total=grand_total,
        line_items=items,
        extraction_source="tabular_parser",
    )


def fallback_parse_pdf_quote(pages: list[dict[str, Any]], filename: str) -> ExtractedQuote:
    """Deterministic fallback parser when running in offline Demo Mode or if LLM is unavailable."""
    full_text = "\n".join(p["text"] for p in pages)

    def _find(pattern: str) -> str | None:
        m = re.search(pattern, full_text, re.IGNORECASE)
        return m.group(1).strip() if m else None

    doc_id = _find(r"Document\s*ID:\s*([A-Za-z0-9\-_]+)") or Path(filename).stem
    issue_date = _find(r"Issue\s*Date:\s*([0-9\-/]+)")
    vendor_name = _find(r"Vendor\s*Name:\s*(.+)") or "Unknown Vendor"
    vendor_brn = _clean_opt_str(_find(r"HK\s*BRN:\s*([^\r\n]+)"))
    if vendor_brn and not re.fullmatch(r"\d{8}", vendor_brn):
        if "NOT PROVIDED" in vendor_brn.upper():
            vendor_brn = None
    po_number = _clean_opt_str(_find(r"PO\s*Reference:\s*([A-Za-z0-9\-]+)"))
    approval_ref = _clean_opt_str(_find(r"Pre-Approval\s*Ref:\s*([A-Za-z0-9\-/]+)"))

    items: list[QuoteLineItem] = []
    for p in pages:
        for table in p["tables"]:
            for row in table:
                cells = [str(c).strip() if c is not None else "" for c in row]
                if len(cells) >= 7 and cells[0].isdigit():
                    items.append(
                        QuoteLineItem(
                            line_no=int(cells[0]),
                            po_number=po_number,
                            item_code=cells[1],
                            description=cells[2],
                            unit=cells[3] or "unit",
                            quantity=_to_float(cells[4]),
                            unit_price=_to_float(cells[5]),
                            line_total=_to_float(cells[6]),
                        )
                    )

    # Secondary regex line-item scan if pdfplumber didn't detect bordered table grids
    if not items:
        line_pattern = re.compile(
            r"^(\d+)\s+([A-Z]{2,5}-\d{2,4})\s+(.+?)\s+(ton|unit|lot|m3|man-day|pcs)\s+([\d,.]+)\s+([\d,.]+)\s+([\d,.]+)$",
            re.IGNORECASE | re.MULTILINE,
        )
        for m in line_pattern.finditer(full_text):
            items.append(
                QuoteLineItem(
                    line_no=int(m.group(1)),
                    po_number=po_number,
                    item_code=m.group(2).strip(),
                    description=m.group(3).strip(),
                    unit=m.group(4).strip(),
                    quantity=_to_float(m.group(5)),
                    unit_price=_to_float(m.group(6)),
                    line_total=_to_float(m.group(7)),
                )
            )

    grand_total = round(sum(i.line_total for i in items), 2)
    doc_type = "Invoice" if "INVOICE" in full_text.upper() else "Quotation"

    return ExtractedQuote(
        document_id=doc_id,
        document_type=doc_type,  # type: ignore[arg-type]
        vendor_name=vendor_name.strip(),
        vendor_brn=vendor_brn,
        po_number=po_number,
        currency="HKD",
        issue_date=issue_date,
        approval_ref=approval_ref,
        subtotal=grand_total,
        grand_total=grand_total,
        line_items=items,
        extraction_source="deterministic_fallback",
    )
