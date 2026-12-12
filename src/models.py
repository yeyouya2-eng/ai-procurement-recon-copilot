"""Pydantic data contracts for Module A (Reconciliation) and Module B (Compliance RAG)."""

from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class QuoteLineItem(BaseModel):
    line_no: int = Field(..., description="1-based line number")
    po_number: Optional[str] = Field(None, description="Purchase Order reference on this line if present")
    item_code: str = Field(..., description="Standardized SKU or cost item code, e.g., MAT-101")
    description: str = Field(..., description="Item or service description")
    unit: str = Field("unit", description="Unit of measure (ton, unit, lot, m3, man-day)")
    quantity: float = Field(..., description="Quoted quantity")
    unit_price: float = Field(..., description="Quoted unit price in document currency")
    line_total: float = Field(..., description="Quoted line total amount")


class ExtractedQuote(BaseModel):
    document_id: str = Field(..., description="Quotation or invoice number")
    document_type: Literal["Quotation", "Invoice", "Unknown"] = "Quotation"
    vendor_name: str = Field(..., description="Supplier / Subcontractor legal name")
    vendor_brn: Optional[str] = Field(None, description="Hong Kong Business Registration Number (8 digits) if shown")
    po_number: Optional[str] = Field(None, description="Header Purchase Order number, e.g., PO-2026-1001")
    currency: str = Field("HKD", description="3-letter currency code")
    issue_date: Optional[str] = Field(None, description="Document issue date (YYYY-MM-DD preferred)")
    approval_ref: Optional[str] = Field(None, description="Pre-approval reference ID if present")
    subtotal: Optional[float] = Field(None, description="Subtotal before tax/discount")
    grand_total: Optional[float] = Field(None, description="Final payable/quoted total")
    line_items: List[QuoteLineItem] = Field(default_factory=list)
    extraction_source: str = Field("unknown", description="LLM provider or fallback parser used")


class ReconFinding(BaseModel):
    finding_id: str
    po_number: str
    item_code: str
    description: str
    rule_code: str
    severity: Literal["HIGH", "MEDIUM", "LOW", "PASS"]
    quoted_amount: float
    budget_amount: float
    variance_amount: float
    variance_pct: float
    hist_price_var_pct: Optional[float] = None
    explanation: str
    sop_clause_ref: str


class ReconSummary(BaseModel):
    batch_id: str
    document_name: str
    vendor_name: str
    po_number: str
    currency: str
    total_quoted: float
    total_budget: float
    total_variance: float
    total_variance_pct: float
    max_severity: Literal["HIGH", "MEDIUM", "LOW", "PASS"]
    requires_human_review: bool
    findings: List[ReconFinding]


class CitationItem(BaseModel):
    doc_name: str
    page_number: int
    clause_id: str
    quote: str = Field(..., description="Verbatim excerpt from the SOP page")


class RagAnswer(BaseModel):
    answer: str
    is_grounded: bool
    refused: bool
    citations: List[CitationItem] = Field(default_factory=list)
    retrieved_chunks_count: int = 0
    provider_used: str = "demo"
