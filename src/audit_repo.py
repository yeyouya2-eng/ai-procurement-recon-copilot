"""SQLite repository for master PO inspection and Human-in-the-Loop audit trail logs."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

from src.config import DB_PATH
from src.models import ReconSummary


def load_master_budgets_df(db_path: Path = DB_PATH) -> pd.DataFrame:
    conn = sqlite3.connect(db_path)
    try:
        return pd.read_sql_query("SELECT * FROM master_po_budgets ORDER BY po_number, item_code", conn)
    finally:
        conn.close()


REQUIRED_BUDGET_COLS = [
    "po_number",
    "item_code",
    "description",
    "budget_qty",
    "budget_unit_price",
]


def import_master_budgets_df(
    df: pd.DataFrame,
    replace_existing: bool = False,
    db_path: Path = DB_PATH,
) -> int:
    """Import or upsert a company's custom Master PO / Historical Budget table into SQLite."""
    norm = df.copy()
    norm.columns = [str(c).strip().lower().replace(" ", "_") for c in norm.columns]
    missing = [c for c in REQUIRED_BUDGET_COLS if c not in norm.columns]
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(missing)}")

    rows_to_insert = []
    for _, r in norm.iterrows():
        qty = float(r["budget_qty"])
        up = float(r["budget_unit_price"])
        line_total = float(r["budget_line_total"]) if "budget_line_total" in norm.columns and pd.notna(r.get("budget_line_total")) else round(qty * up, 2)
        hist_up = float(r["historical_avg_unit_price"]) if "historical_avg_unit_price" in norm.columns and pd.notna(r.get("historical_avg_unit_price")) else up
        rows_to_insert.append(
            (
                str(r["po_number"]).strip(),
                str(r.get("project_name", "Custom Uploaded Project")).strip() or "Custom Uploaded Project",
                str(r.get("department", "Procurement")).strip() or "Procurement",
                str(r.get("approved_vendor", "Approved Vendor")).strip() or "Approved Vendor",
                str(r["item_code"]).strip(),
                str(r["description"]).strip(),
                str(r.get("unit", "unit")).strip() or "unit",
                qty,
                up,
                line_total,
                hist_up,
                str(r.get("currency", "HKD")).strip().upper() or "HKD",
            )
        )

    conn = sqlite3.connect(db_path)
    try:
        if replace_existing:
            conn.execute("DELETE FROM master_po_budgets")
        conn.executemany(
            """
            INSERT OR REPLACE INTO master_po_budgets (
                po_number, project_name, department, approved_vendor, item_code,
                description, unit, budget_qty, budget_unit_price, budget_line_total,
                historical_avg_unit_price, currency
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )
        conn.commit()
        return len(rows_to_insert)
    finally:
        conn.close()


def load_audit_logs_df(db_path: Path = DB_PATH) -> pd.DataFrame:
    conn = sqlite3.connect(db_path)
    try:
        return pd.read_sql_query("SELECT * FROM audit_logs ORDER BY created_at DESC", conn)
    finally:
        conn.close()


def record_audit_decision(
    summary: ReconSummary,
    decision: str,
    reviewer: str,
    review_note: str,
    line_decisions: list[dict] | None = None,
    db_path: Path = DB_PATH,
) -> str:
    """Persist Human-in-the-Loop sign-off / rejection / escalation to SQLite audit_logs."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_id = f"LOG-{datetime.now().strftime('%Y%m%d%H%M%S')}-{summary.batch_id[-4:]}"

    if line_decisions:
        parts = []
        for ld in line_decisions:
            note_suffix = f" ({ld['line_note']})" if str(ld.get("line_note", "")).strip() else ""
            parts.append(f"{ld['finding_id']}[{ld['item_code']}:{ld['rule_code']}]->{ld['decision']}{note_suffix}")
        findings_summary = "; ".join(parts)
    else:
        flagged = [f"[{f.severity}] {f.item_code}: {f.rule_code}" for f in summary.findings if f.severity != "PASS"]
        findings_summary = "; ".join(flagged) if flagged else "All lines matched within tolerance."

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO audit_logs (
                log_id, batch_id, document_name, vendor_name, po_number,
                total_quoted, total_budget, variance_amount, max_severity,
                findings_summary, decision, reviewer, review_note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                log_id,
                summary.batch_id,
                summary.document_name,
                summary.vendor_name,
                summary.po_number,
                summary.total_quoted,
                summary.total_budget,
                summary.total_variance,
                summary.max_severity,
                findings_summary,
                decision.upper(),
                reviewer.strip() or "BA Reviewer",
                review_note.strip() or "No additional comment.",
                now_str,
            ),
        )
        conn.commit()
        return log_id
    finally:
        conn.close()
