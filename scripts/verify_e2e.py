"""End-to-end verification script for Module A (PDF + CSV parsing, reconciliation, audit log) and Module B."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.audit_repo import load_audit_logs_df, record_audit_decision
from src.config import SAMPLES_DIR, AppConfig
from src.doc_parser import extract_pdf_pages, format_pages_for_llm, parse_tabular_quote
from src.llm_client import LLMClient
from src.recon_engine import reconcile_quote


def main() -> None:
    cfg = AppConfig.load(override_provider="demo")
    llm = LLMClient(cfg)

    # 1. Clean PDF quote
    pass_pdf = SAMPLES_DIR / "sample_quote_pass_PO1002.pdf"
    pages_pass = extract_pdf_pages(pass_pdf)
    q_pass, _ = llm.extract_quote(format_pages_for_llm(pages_pass), pages_pass, pass_pdf.name)
    res_pass = reconcile_quote(q_pass, pass_pdf.name)
    assert res_pass.max_severity in {"PASS", "LOW"}, f"Expected PASS/LOW, got {res_pass.max_severity}"
    assert not res_pass.requires_human_review
    print(f"[OK] {pass_pdf.name}: severity={res_pass.max_severity}, total={res_pass.total_quoted}")

    # 2. High-risk PDF quote
    anom_pdf = SAMPLES_DIR / "sample_quote_anomaly_PO1001.pdf"
    pages_anom = extract_pdf_pages(anom_pdf)
    q_anom, _ = llm.extract_quote(format_pages_for_llm(pages_anom), pages_anom, anom_pdf.name)
    res_anom = reconcile_quote(q_anom, anom_pdf.name)
    assert res_anom.max_severity == "HIGH", f"Expected HIGH, got {res_anom.max_severity}"
    assert res_anom.requires_human_review
    rule_codes = {f.rule_code for f in res_anom.findings}
    assert "MISSING_COMPLIANCE_FIELD" in rule_codes
    assert "UNIT_PRICE_SPIKE" in rule_codes
    assert "UNMATCHED_PO_ITEM" in rule_codes
    assert "QTY_MISMATCH" in rule_codes
    print(f"[OK] {anom_pdf.name}: severity={res_anom.max_severity}, rules={sorted(rule_codes)}")

    # 3. CSV tabular quote with arithmetic error
    csv_path = SAMPLES_DIR / "sample_quote_batch_PO1003.csv"
    q_csv = parse_tabular_quote(csv_path, csv_path.name)
    res_csv = reconcile_quote(q_csv, csv_path.name)
    assert res_csv.max_severity == "HIGH"
    csv_rules = {f.rule_code for f in res_csv.findings}
    assert "ARITHMETIC_ERROR" in csv_rules
    assert "UNIT_PRICE_VARIANCE" in csv_rules
    print(f"[OK] {csv_path.name}: severity={res_csv.max_severity}, rules={sorted(csv_rules)}")

    # 4. Human-in-the-loop Audit persistence (verify and remove synthetic test row)
    import sqlite3
    from src.config import DB_PATH

    before_count = len(load_audit_logs_df())
    log_id = record_audit_decision(
        summary=res_anom,
        decision="REJECTED",
        reviewer="Automated E2E Verifier",
        review_note="Smoke test audit persistence.",
    )
    after_count = len(load_audit_logs_df())
    assert after_count == before_count + 1
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM audit_logs WHERE log_id = ?", (log_id,))
    conn.commit()
    conn.close()
    print(f"[OK] Audit log persisted & cleaned: {log_id} (rows: {before_count} -> {after_count} -> {before_count})")

    # 5. Custom Master PO CSV import & configurable ReconRules check
    import pandas as pd
    from src.audit_repo import import_master_budgets_df, load_master_budgets_df
    from src.recon_engine import ReconRules

    custom_df = pd.DataFrame(
        [
            {
                "po_number": "PO-TEST-999",
                "item_code": "TST-1",
                "description": "Custom Test Item",
                "budget_qty": 10.0,
                "budget_unit_price": 100.0,
                "historical_avg_unit_price": 95.0,
            }
        ]
    )
    inserted = import_master_budgets_df(custom_df, replace_existing=False)
    assert inserted == 1
    assert "PO-TEST-999" in set(load_master_budgets_df()["po_number"])
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM master_po_budgets WHERE po_number = ?", ("PO-TEST-999",))
    conn.commit()
    conn.close()
    strict_res = reconcile_quote(q_pass, pass_pdf.name, rules=ReconRules(low_tol_pct=0.5, high_tol_pct=1.0))
    assert strict_res.max_severity == "HIGH", f"Expected HIGH under strict custom threshold, got {strict_res.max_severity}"
    print("[OK] Custom Master PO import & dynamic ReconRules threshold verified!")

    # 6. Cross-order Anti-Splitting Fraud detection (PO-2026-1004)
    split_csv = SAMPLES_DIR / "sample_quote_split_fraud_PO1004.csv"
    q_split = parse_tabular_quote(split_csv, split_csv.name)
    res_split = reconcile_quote(q_split, split_csv.name)
    split_rules = {f.rule_code for f in res_split.findings}
    assert res_split.max_severity == "HIGH", f"Expected HIGH for split fraud, got {res_split.max_severity}"
    assert "SPLIT_ORDER_FRAUD" in split_rules, f"Missing SPLIT_ORDER_FRAUD in {split_rules}"
    print(f"[OK] Anti-Splitting Fraud verified: {split_csv.name} -> {sorted(split_rules)}")

    # 7. Multi-Vendor 3-Quote Competitive Bid Comparison (PO-2026-1001)
    from src.recon_engine import compare_vendor_bids

    bid_pack = []
    for fn in [
        "bid_vendorA_harbour_PO1001.csv",
        "bid_vendorB_kowloon_PO1001.csv",
        "bid_vendorC_victoria_PO1001.csv",
    ]:
        p = SAMPLES_DIR / fn
        bid_pack.append((fn, parse_tabular_quote(p, fn)))
    comp = compare_vendor_bids(bid_pack)
    assert comp["recommended_vendor"] == "Kowloon Civil & Steel Works Ltd", f"Unexpected winner: {comp}"
    victoria_row = next(r for r in comp["scorecard"] if "Victoria" in r["vendor_name"])
    assert victoria_row["missing_scope_items"] == 1
    print(
        f"[OK] 3-Quote Bid Comparison verified: Winner={comp['recommended_vendor']}, "
        f"Savings vs highest=HK${comp['potential_savings_vs_highest']:,.2f}"
    )

    # 8. AI Business Memo Drafter (offline template check)
    memo_txt, memo_src = llm.draft_business_memo(res_anom, memo_type="vendor_rejection")
    assert "Subject:" in memo_txt and "PO-2026-1001" in memo_txt
    print(f"[OK] Business Memo Drafter verified ({memo_src})")

    # 9. Clause 2.4 (>HK$250k Executive CFO / Tender Committee Sign-off) check
    from src.models import ExtractedQuote, QuoteLineItem

    q_exec = ExtractedQuote(
        document_id="QT-EXEC-01",
        vendor_name="Harbour Steel & Engineering Co.",
        vendor_brn="71234568",
        po_number="PO-2026-1001",
        issue_date="2027-05-20",
        approval_ref="APR-DEPT-001",  # Missing TC-/CFO- prefix despite >250k
        line_items=[
            QuoteLineItem(
                line_no=1,
                item_code="MAT-101",
                description="High-Yield Deformed Steel Bar Grade 500B",
                unit="ton",
                quantity=40.0,
                unit_price=6200.0,
                line_total=248000.0,
            ),
            QuoteLineItem(
                line_no=2,
                item_code="SRV-101",
                description="Site Safety Scaffolding Inspection",
                unit="lot",
                quantity=1.0,
                unit_price=18000.0,
                line_total=18000.0,
            ),
        ],
    )
    res_exec = reconcile_quote(q_exec, "exec_test.pdf")
    exec_rules = {f.rule_code for f in res_exec.findings}
    assert "EXECUTIVE_SIGN_OFF_REQUIRED" in exec_rules, f"Expected Clause 2.4 check, got {exec_rules}"
    print("[OK] SOP Clause 2.4 (>HK$250k CFO/Tender Committee gate) verified!")

    # 10. Programmatic Verbatim Citation Verifier & Unseen Custom SOP Interval Extraction
    from src.llm_client import verify_citations_against_chunks
    from src.models import CitationItem
    from src.rag_engine import HybridSopRag, extract_currency_ranges

    unseen_ranges = extract_currency_ranges(
        "Orders from USD 5,000 to USD 25,000 need lead approval; contracts exceeding $25k require director sign-off."
    )
    assert (5000.0, 25000.0) in unseen_ranges and any(lo > 25000 for lo, _ in unseen_ranges), f"Bad ranges: {unseen_ranges}"
    rag = HybridSopRag()
    sample_chunk = rag.chunks[0]
    fake_cit = CitationItem(
        doc_name=sample_chunk["doc_name"],
        page_number=sample_chunk["page_number"],
        clause_id=sample_chunk["clause_id"],
        quote="Fabricated quote text that does not appear anywhere in the SOP.",
    )
    assert len(verify_citations_against_chunks([fake_cit], [sample_chunk])) == 0
    print("[OK] Generic interval extractor & programmatic citation guardrail verified!")


if __name__ == "__main__":
    main()
