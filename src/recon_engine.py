"""Deterministic Python + SQL reconciliation engine against master PO budgets."""

from __future__ import annotations

import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from src.config import DB_PATH
from src.models import ExtractedQuote, ReconFinding, ReconSummary

SEVERITY_ORDER = {"PASS": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}


@dataclass
class ReconRules:
    """Company-configurable reconciliation & compliance thresholds."""

    brn_threshold_hkd: float = 5000.0
    approval_threshold_hkd: float = 50000.0
    cfo_threshold_hkd: float = 250000.0
    low_tol_pct: float = 5.0
    high_tol_pct: float = 15.0
    arithmetic_tol_hkd: float = 1.0
    split_window_days: int = 7

RECON_SQL_QUERY = """
SELECT
    po_number,
    project_name,
    department,
    approved_vendor,
    item_code,
    description,
    unit,
    budget_qty,
    budget_unit_price,
    budget_line_total,
    historical_avg_unit_price,
    currency
FROM master_po_budgets
WHERE po_number = ?
ORDER BY item_code
"""


def _max_sev(a: str, b: str) -> str:
    return a if SEVERITY_ORDER[a] >= SEVERITY_ORDER[b] else b


def fetch_master_po_rows(po_number: str, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    if not po_number:
        return []
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(RECON_SQL_QUERY, (po_number.strip(),)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


SPLIT_ORDER_SQL_QUERY = """
SELECT log_id, po_number, document_name, total_quoted, created_at
FROM audit_logs
WHERE LOWER(vendor_name) = LOWER(?)
  AND UPPER(decision) != 'REJECTED'
  AND datetime(created_at) >= datetime(?, ?)
  AND datetime(created_at) <= datetime(?, '+1 day')
ORDER BY created_at DESC
"""


def fetch_recent_vendor_orders(
    vendor_name: str,
    reference_date: str | None = None,
    window_days: int = 7,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Query recent non-rejected quotes within N days of the quote issue_date (or current date)."""
    if not vendor_name or not db_path.exists():
        return []
    anchor = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if reference_date and re.fullmatch(r"\d{4}-\d{2}-\d{2}", reference_date.strip()):
        anchor = f"{reference_date.strip()} 23:59:59"
    offset_expr = f"-{max(1, int(window_days))} days"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(SPLIT_ORDER_SQL_QUERY, (vendor_name.strip(), anchor, offset_expr, anchor)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def reconcile_quote(
    quote: ExtractedQuote,
    document_name: str,
    db_path: Path = DB_PATH,
    rules: ReconRules | None = None,
    competitive_bidding: bool = False,
) -> ReconSummary:
    """Execute deterministic compliance, split-order fraud, and line-by-line budget reconciliation."""
    rules = rules or ReconRules()
    findings: list[ReconFinding] = []
    po_num = (quote.po_number or "").strip()
    master_rows = fetch_master_po_rows(po_num, db_path=db_path)
    master_by_code = {row["item_code"]: row for row in master_rows}

    total_quoted = round(sum(item.line_total for item in quote.line_items), 2)
    total_budget = round(sum(float(row["budget_line_total"]) for row in master_rows), 2)
    batch_id = f"BATCH-{uuid.uuid4().hex[:8].upper()}"

    # --- 1. Document-level Compliance Checks (SOP Clauses 2.3, 3.1, 3.2, 3.3) ---
    if not po_num:
        findings.append(
            ReconFinding(
                finding_id=f"FND-{len(findings)+1:03d}",
                po_number="MISSING",
                item_code="DOC-HEADER",
                description="Missing Purchase Order Reference",
                rule_code="MISSING_COMPLIANCE_FIELD",
                severity="HIGH",
                quoted_amount=total_quoted,
                budget_amount=0.0,
                variance_amount=total_quoted,
                variance_pct=100.0,
                explanation="Document lacks a valid PO reference number; cannot tie to master budget.",
                sop_clause_ref="Clause 3.2",
            )
        )
    elif not master_rows:
        findings.append(
            ReconFinding(
                finding_id=f"FND-{len(findings)+1:03d}",
                po_number=po_num,
                item_code="DOC-HEADER",
                description="PO Number Not Found in Master Ledger",
                rule_code="UNMATCHED_PO_NUMBER",
                severity="HIGH",
                quoted_amount=total_quoted,
                budget_amount=0.0,
                variance_amount=total_quoted,
                variance_pct=100.0,
                explanation=f"PO '{po_num}' does not exist in master_po_budgets SQLite ledger.",
                sop_clause_ref="Clause 3.2",
            )
        )

    if total_quoted > rules.brn_threshold_hkd and (
        not quote.vendor_brn or not quote.vendor_brn.isdigit() or len(quote.vendor_brn) != 8
    ):
        findings.append(
            ReconFinding(
                finding_id=f"FND-{len(findings)+1:03d}",
                po_number=po_num or "MISSING",
                item_code="DOC-BRN",
                description="Missing or Invalid HK Business Registration Number",
                rule_code="MISSING_COMPLIANCE_FIELD",
                severity="HIGH",
                quoted_amount=total_quoted,
                budget_amount=total_budget,
                variance_amount=0.0,
                variance_pct=0.0,
                explanation=(
                    f"Total exceeds HK${rules.brn_threshold_hkd:,.0f} ({total_quoted:,.2f}) "
                    "without a valid 8-digit HK BRN."
                ),
                sop_clause_ref="Clause 3.1",
            )
        )

    if total_quoted > rules.cfo_threshold_hkd:
        if not quote.approval_ref:
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=po_num or "MISSING",
                    item_code="DOC-APPROVAL",
                    description=f"Missing Tender Committee & CFO Approval Ref (> HK${rules.cfo_threshold_hkd:,.0f})",
                    rule_code="MISSING_COMPLIANCE_FIELD",
                    severity="HIGH",
                    quoted_amount=total_quoted,
                    budget_amount=total_budget,
                    variance_amount=0.0,
                    variance_pct=0.0,
                    explanation=(
                        f"Transaction ({total_quoted:,.2f} HKD) exceeds HK${rules.cfo_threshold_hkd:,.0f} "
                        "Executive threshold without Tender Committee & CFO Pre-Approval Ref."
                    ),
                    sop_clause_ref="Clause 2.4 & Clause 3.2",
                )
            )
        elif not competitive_bidding and not quote.approval_ref.upper().startswith(("TC-", "CFO-")):
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=po_num or "MISSING",
                    item_code="DOC-CFO-GATE",
                    description=f"Executive CFO & Tender Committee Countersignature Required (> HK${rules.cfo_threshold_hkd:,.0f})",
                    rule_code="EXECUTIVE_SIGN_OFF_REQUIRED",
                    severity="MEDIUM",
                    quoted_amount=total_quoted,
                    budget_amount=total_budget,
                    variance_amount=0.0,
                    variance_pct=0.0,
                    explanation=(
                        f"Total ({total_quoted:,.2f} HKD) exceeds HK${rules.cfo_threshold_hkd:,.0f}; "
                        f"ref '{quote.approval_ref}' lacks 'TC-'/'CFO-' executive countersignature prefix."
                    ),
                    sop_clause_ref="Clause 2.4",
                )
            )
    elif total_quoted > rules.approval_threshold_hkd and not quote.approval_ref:
        findings.append(
            ReconFinding(
                finding_id=f"FND-{len(findings)+1:03d}",
                po_number=po_num or "MISSING",
                item_code="DOC-APPROVAL",
                description=f"Missing Pre-Approval Reference (> HK${rules.approval_threshold_hkd:,.0f})",
                rule_code="MISSING_COMPLIANCE_FIELD",
                severity="HIGH",
                quoted_amount=total_quoted,
                budget_amount=total_budget,
                variance_amount=0.0,
                variance_pct=0.0,
                explanation=(
                    f"Transaction ({total_quoted:,.2f} HKD) exceeds HK${rules.approval_threshold_hkd:,.0f} "
                    "threshold without Finance Controller Approval Ref."
                ),
                sop_clause_ref="Clause 2.3 & Clause 3.2",
            )
        )

    if master_rows and not competitive_bidding:
        approved_vendor = master_rows[0]["approved_vendor"]
        if approved_vendor.lower() not in quote.vendor_name.lower() and quote.vendor_name.lower() not in approved_vendor.lower():
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=po_num,
                    item_code="DOC-VENDOR",
                    description="Vendor Name Mismatch vs Approved PO Vendor",
                    rule_code="VENDOR_MISMATCH",
                    severity="MEDIUM",
                    quoted_amount=total_quoted,
                    budget_amount=total_budget,
                    variance_amount=0.0,
                    variance_pct=0.0,
                    explanation=f"Quoted vendor '{quote.vendor_name}' differs from PO approved vendor '{approved_vendor}'.",
                    sop_clause_ref="Clause 3.3",
                )
            )

    # --- 1b. Cross-Order Anti-Splitting Fraud Check (SOP Clause 5.3) ---
    if not competitive_bidding and total_quoted <= rules.approval_threshold_hkd and not quote.approval_ref:
        recent_orders = fetch_recent_vendor_orders(
            quote.vendor_name,
            reference_date=quote.issue_date,
            window_days=rules.split_window_days,
            db_path=db_path,
        )
        prior_sum = round(sum(float(r["total_quoted"]) for r in recent_orders), 2)
        cumulative_total = round(prior_sum + total_quoted, 2)
        if recent_orders and cumulative_total > rules.approval_threshold_hkd:
            prior_ids = ", ".join(str(r["log_id"]) for r in recent_orders[:3])
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=po_num or "MISSING",
                    item_code="DOC-SPLIT",
                    description="Suspected Split-Order Circumvention (Anti-Splitting Breach)",
                    rule_code="SPLIT_ORDER_FRAUD",
                    severity="HIGH",
                    quoted_amount=cumulative_total,
                    budget_amount=rules.approval_threshold_hkd,
                    variance_amount=round(cumulative_total - rules.approval_threshold_hkd, 2),
                    variance_pct=round(
                        ((cumulative_total - rules.approval_threshold_hkd) / rules.approval_threshold_hkd) * 100.0, 2
                    ),
                    explanation=(
                        f"Single quote ({total_quoted:,.2f} HKD) sits below HK${rules.approval_threshold_hkd:,.0f}, "
                        f"but cumulative {rules.split_window_days}-day total with prior order(s) [{prior_ids}] ({prior_sum:,.2f} HKD) "
                        f"reaches {cumulative_total:,.2f} HKD without Finance Controller Approval Ref."
                    ),
                    sop_clause_ref="Clause 5.3 & Clause 2.3",
                )
            )

    # --- 2. Line-by-Line Deterministic Reconciliation (SOP Clauses 4.1 - 4.4) ---
    for item in quote.line_items:
        line_po = (item.po_number or po_num or "MISSING").strip()
        expected_calc = round(item.quantity * item.unit_price, 2)
        if abs(expected_calc - item.line_total) > rules.arithmetic_tol_hkd:
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=line_po,
                    item_code=item.item_code,
                    description=item.description,
                    rule_code="ARITHMETIC_ERROR",
                    severity="HIGH",
                    quoted_amount=item.line_total,
                    budget_amount=expected_calc,
                    variance_amount=round(item.line_total - expected_calc, 2),
                    variance_pct=round(((item.line_total - expected_calc) / expected_calc) * 100.0, 2)
                    if expected_calc
                    else 0.0,
                    explanation=(
                        f"Line arithmetic mismatch: {item.quantity:,.2f} x {item.unit_price:,.2f} = "
                        f"{expected_calc:,.2f}, but document states {item.line_total:,.2f}."
                    ),
                    sop_clause_ref="Clause 4.4",
                )
            )

        master = master_by_code.get(item.item_code)
        if not master:
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=line_po,
                    item_code=item.item_code,
                    description=item.description,
                    rule_code="UNMATCHED_PO_ITEM",
                    severity="HIGH",
                    quoted_amount=item.line_total,
                    budget_amount=0.0,
                    variance_amount=item.line_total,
                    variance_pct=100.0,
                    explanation=f"Item '{item.item_code}' is not in approved master PO '{line_po}'.",
                    sop_clause_ref="Clause 4.4",
                )
            )
            continue

        budget_line = float(master["budget_line_total"])
        budget_up = float(master["budget_unit_price"])
        hist_up = float(master["historical_avg_unit_price"])
        budget_qty = float(master["budget_qty"])

        line_var = round(item.line_total - budget_line, 2)
        line_var_pct = round((line_var / budget_line) * 100.0, 2) if budget_line else 0.0
        up_var_pct = round(((item.unit_price - budget_up) / budget_up) * 100.0, 2) if budget_up else 0.0
        hist_var_pct = round(((item.unit_price - hist_up) / hist_up) * 100.0, 2) if hist_up else 0.0
        qty_var_pct = round(((item.quantity - budget_qty) / budget_qty) * 100.0, 2) if budget_qty else 0.0

        worst_pct = max(line_var_pct, up_var_pct, hist_var_pct, qty_var_pct)

        if worst_pct > rules.high_tol_pct:
            rule_code = "UNIT_PRICE_SPIKE" if max(up_var_pct, hist_var_pct) > rules.high_tol_pct else "AMOUNT_OVER_BUDGET"
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=line_po,
                    item_code=item.item_code,
                    description=item.description,
                    rule_code=rule_code,
                    severity="HIGH",
                    quoted_amount=item.line_total,
                    budget_amount=budget_line,
                    variance_amount=line_var,
                    variance_pct=line_var_pct,
                    hist_price_var_pct=hist_var_pct,
                    explanation=(
                        f"Severe overrun (>{rules.high_tol_pct:g}%): Unit price {item.unit_price:,.2f} vs budget {budget_up:,.2f} "
                        f"({up_var_pct:+.1f}%) and historical avg {hist_up:,.2f} ({hist_var_pct:+.1f}%); "
                        f"line total variance {line_var:+,.2f} HKD ({line_var_pct:+.1f}%)."
                    ),
                    sop_clause_ref="Clause 4.3",
                )
            )
        elif worst_pct > rules.low_tol_pct:
            rule_code = "QTY_MISMATCH" if qty_var_pct > rules.low_tol_pct else "UNIT_PRICE_VARIANCE"
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=line_po,
                    item_code=item.item_code,
                    description=item.description,
                    rule_code=rule_code,
                    severity="MEDIUM",
                    quoted_amount=item.line_total,
                    budget_amount=budget_line,
                    variance_amount=line_var,
                    variance_pct=line_var_pct,
                    hist_price_var_pct=hist_var_pct,
                    explanation=(
                        f"Moderate variance ({rules.low_tol_pct:g}%-{rules.high_tol_pct:g}%): Qty {item.quantity:g} vs PO {budget_qty:g} ({qty_var_pct:+.1f}%), "
                        f"Unit Price {item.unit_price:,.2f} vs PO {budget_up:,.2f} ({up_var_pct:+.1f}%) & Hist {hist_up:,.2f} ({hist_var_pct:+.1f}%)."
                    ),
                    sop_clause_ref="Clause 4.2",
                )
            )
        elif worst_pct > 0.0:
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=line_po,
                    item_code=item.item_code,
                    description=item.description,
                    rule_code="WITHIN_TOLERANCE",
                    severity="LOW",
                    quoted_amount=item.line_total,
                    budget_amount=budget_line,
                    variance_amount=line_var,
                    variance_pct=line_var_pct,
                    hist_price_var_pct=hist_var_pct,
                    explanation=(
                        f"Minor variance (Budget {line_var_pct:+.1f}%, Hist Price {hist_var_pct:+.1f}%) "
                        f"within <= {rules.low_tol_pct:g}% SOP tolerance."
                    ),
                    sop_clause_ref="Clause 4.1",
                )
            )
        else:
            findings.append(
                ReconFinding(
                    finding_id=f"FND-{len(findings)+1:03d}",
                    po_number=line_po,
                    item_code=item.item_code,
                    description=item.description,
                    rule_code="MATCHED_OK",
                    severity="PASS",
                    quoted_amount=item.line_total,
                    budget_amount=budget_line,
                    variance_amount=line_var,
                    variance_pct=line_var_pct,
                    hist_price_var_pct=hist_var_pct,
                    explanation="Exact or favorable match against both master PO budget and historical avg price.",
                    sop_clause_ref="Clause 4.1",
                )
            )

    # Check omitted mandatory PO scope items (crucial in multi-vendor competitive bidding)
    if competitive_bidding and master_by_code:
        quoted_codes = {item.item_code for item in quote.line_items}
        for req_code, master in master_by_code.items():
            if req_code not in quoted_codes:
                findings.append(
                    ReconFinding(
                        finding_id=f"FND-{len(findings)+1:03d}",
                        po_number=po_num,
                        item_code=req_code,
                        description=f"Omitted Required PO Scope: {master['description']}",
                        rule_code="MISSING_SCOPE_ITEM",
                        severity="HIGH",
                        quoted_amount=0.0,
                        budget_amount=float(master["budget_line_total"]),
                        variance_amount=-float(master["budget_line_total"]),
                        variance_pct=-100.0,
                        explanation=f"Bidder omitted mandatory PO item '{req_code}' (budget HK${float(master['budget_line_total']):,.2f}); bid is incomplete.",
                        sop_clause_ref="Clause 2.3 & Clause 4.4",
                    )
                )

    max_sev = "PASS"
    for f in findings:
        max_sev = _max_sev(max_sev, f.severity)

    total_var = round(total_quoted - total_budget, 2)
    total_var_pct = round((total_var / total_budget) * 100.0, 2) if total_budget else 100.0

    return ReconSummary(
        batch_id=batch_id,
        document_name=document_name,
        vendor_name=quote.vendor_name,
        po_number=po_num or "MISSING",
        currency=quote.currency,
        total_quoted=total_quoted,
        total_budget=total_budget,
        total_variance=total_var,
        total_variance_pct=total_var_pct,
        max_severity=max_sev,  # type: ignore[arg-type]
        requires_human_review=max_sev in {"MEDIUM", "HIGH"},
        findings=findings,
    )


def compare_vendor_bids(
    quotes: list[tuple[str, ExtractedQuote]],
    db_path: Path = DB_PATH,
    rules: ReconRules | None = None,
) -> dict[str, Any]:
    """Compare multiple competing vendor bids against the same Master PO budget."""
    rules = rules or ReconRules()
    if not quotes:
        return {"scorecard": [], "item_matrix": [], "summaries": [], "recommended_vendor": None}

    summaries: list[ReconSummary] = []
    scorecard: list[dict[str, Any]] = []
    item_matrix: list[dict[str, Any]] = []

    target_po = next((q.po_number for _, q in quotes if q.po_number), "")
    master_rows = fetch_master_po_rows(target_po or "", db_path=db_path)

    for m in master_rows:
        item_matrix.append(
            {
                "item_code": m["item_code"],
                "description": m["description"],
                "entity": "Master PO Budget",
                "unit_price": float(m["budget_unit_price"]),
                "line_total": float(m["budget_line_total"]),
            }
        )

    for fname, q in quotes:
        res = reconcile_quote(q, document_name=fname, db_path=db_path, rules=rules, competitive_bidding=True)
        summaries.append(res)

        high_cnt = sum(1 for f in res.findings if f.severity == "HIGH")
        med_cnt = sum(1 for f in res.findings if f.severity == "MEDIUM")
        missing_scope = sum(1 for f in res.findings if f.rule_code == "MISSING_SCOPE_ITEM")
        compliant = high_cnt == 0 and missing_scope == 0

        scorecard.append(
            {
                "vendor_name": q.vendor_name,
                "document": fname,
                "po_number": res.po_number,
                "total_quoted_hkd": res.total_quoted,
                "master_budget_hkd": res.total_budget,
                "vs_budget_hkd": res.total_variance,
                "vs_budget_pct": res.total_variance_pct,
                "high_flags": high_cnt,
                "medium_flags": med_cnt,
                "missing_scope_items": missing_scope,
                "compliance_status": "COMPLIANT" if compliant else "DISQUALIFIED / HOLD",
                "key_issues": "; ".join(
                    f"{f.item_code}:{f.rule_code}" for f in res.findings if f.severity in {"HIGH", "MEDIUM"}
                )
                or "None — all items within SOP tolerance",
            }
        )

        for item in q.line_items:
            item_matrix.append(
                {
                    "item_code": item.item_code,
                    "description": item.description,
                    "entity": q.vendor_name,
                    "unit_price": float(item.unit_price),
                    "line_total": float(item.line_total),
                }
            )

    compliant_rows = [r for r in scorecard if r["compliance_status"] == "COMPLIANT"]
    recommended = min(compliant_rows, key=lambda r: r["total_quoted_hkd"]) if compliant_rows else None
    for r in scorecard:
        if recommended and r["vendor_name"] == recommended["vendor_name"]:
            r["recommendation"] = "🏆 RECOMMENDED WINNER"
        elif r["compliance_status"] == "COMPLIANT":
            r["recommendation"] = "✅ Compliant Runner-up"
        else:
            r["recommendation"] = "🛑 Blocked (Compliance/Scope Breach)"

    # Sort compliant lowest first, then non-compliant
    scorecard.sort(key=lambda r: (0 if r["compliance_status"] == "COMPLIANT" else 1, r["total_quoted_hkd"]))

    return {
        "po_number": target_po,
        "scorecard": scorecard,
        "item_matrix": item_matrix,
        "summaries": summaries,
        "recommended_vendor": recommended["vendor_name"] if recommended else None,
        "potential_savings_vs_highest": round(
            max(r["total_quoted_hkd"] for r in scorecard) - recommended["total_quoted_hkd"], 2
        )
        if recommended and len(scorecard) > 1
        else 0.0,
    }
