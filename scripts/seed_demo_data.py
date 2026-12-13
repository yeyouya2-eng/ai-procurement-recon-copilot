"""Seed realistic HK procurement master DB, sample vendor quotes (PDF/CSV), and Compliance SOP PDF."""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from fpdf import FPDF

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.config import DATA_DIR, DB_PATH, SAMPLES_DIR


def init_sqlite_db(db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE master_po_budgets (
            po_number TEXT NOT NULL,
            project_name TEXT NOT NULL,
            department TEXT NOT NULL,
            approved_vendor TEXT NOT NULL,
            item_code TEXT NOT NULL,
            description TEXT NOT NULL,
            unit TEXT NOT NULL,
            budget_qty REAL NOT NULL,
            budget_unit_price REAL NOT NULL,
            budget_line_total REAL NOT NULL,
            historical_avg_unit_price REAL NOT NULL,
            currency TEXT NOT NULL DEFAULT 'HKD',
            PRIMARY KEY (po_number, item_code)
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE audit_logs (
            log_id TEXT PRIMARY KEY,
            batch_id TEXT NOT NULL,
            document_name TEXT NOT NULL,
            vendor_name TEXT NOT NULL,
            po_number TEXT NOT NULL,
            total_quoted REAL NOT NULL,
            total_budget REAL NOT NULL,
            variance_amount REAL NOT NULL,
            max_severity TEXT NOT NULL,
            findings_summary TEXT NOT NULL,
            decision TEXT NOT NULL,
            reviewer TEXT NOT NULL,
            review_note TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )

    po_rows = [
        # PO-2026-1001: Civil & Structural Subcontract Works (triggers anomalies in sample_quote_anomaly_PO1001.pdf)
        (
            "PO-2026-1001",
            "Kai Tak Depot Expansion Phase II",
            "Engineering & Procurement",
            "Harbour Steel & Engineering Co.",
            "MAT-101",
            "High-Yield Deformed Steel Bar Grade 500B",
            "ton",
            40.0,
            6200.0,
            248000.0,
            6050.0,
            "HKD",
        ),
        (
            "PO-2026-1001",
            "Kai Tak Depot Expansion Phase II",
            "Engineering & Procurement",
            "Harbour Steel & Engineering Co.",
            "MAT-102",
            "Ready-Mix Concrete Grade C40",
            "m3",
            100.0,
            1050.0,
            105000.0,
            1020.0,
            "HKD",
        ),
        (
            "PO-2026-1001",
            "Kai Tak Depot Expansion Phase II",
            "Engineering & Procurement",
            "Harbour Steel & Engineering Co.",
            "SRV-101",
            "Site Safety Scaffolding Inspection",
            "lot",
            1.0,
            18000.0,
            18000.0,
            17500.0,
            "HKD",
        ),
        # PO-2026-1002: Clean Cloud & BI Infrastructure Quote (passes cleanly in sample_quote_pass_PO1002.pdf)
        (
            "PO-2026-1002",
            "HK Finance Analytics Platform Upgrade",
            "IT & Finance Operations",
            "Apex Cloud Solutions HK Ltd",
            "IT-201",
            "Enterprise SQL Warehouse Compute Node (Annual)",
            "unit",
            2.0,
            18000.0,
            36000.0,
            17800.0,
            "HKD",
        ),
        (
            "PO-2026-1002",
            "HK Finance Analytics Platform Upgrade",
            "IT & Finance Operations",
            "Apex Cloud Solutions HK Ltd",
            "IT-202",
            "Power BI Embedded Capacity Setup & Migration",
            "man-day",
            6.0,
            2200.0,
            13200.0,
            2200.0,
            "HKD",
        ),
        # PO-2026-1003: MEP & Fit-out CSV batch (triggers arithmetic error & moderate price variance)
        (
            "PO-2026-1003",
            "Kwun Tong Back-Office Fit-out",
            "Corporate Administration",
            "Pacific MEP & Fit-out Ltd",
            "MEP-301",
            "LED Panel Lighting Fixture 40W",
            "unit",
            50.0,
            320.0,
            16000.0,
            315.0,
            "HKD",
        ),
        (
            "PO-2026-1003",
            "Kwun Tong Back-Office Fit-out",
            "Corporate Administration",
            "Pacific MEP & Fit-out Ltd",
            "MEP-302",
            "Cat6A Structured Cabling & Patch Panel",
            "lot",
            1.0,
            24000.0,
            24000.0,
            23500.0,
            "HKD",
        ),
        # PO-2026-1004: Anti-Splitting Fraud Demo (two quotes < HK$50k within 7 days summing to HK$61k!)
        (
            "PO-2026-1004",
            "Tsim Sha Tsui Office IT Peripherals Refresh",
            "Corporate Operations",
            "Delta Office Supplies HK Ltd",
            "OFF-401",
            "Ergonomic Workstation Monitor Arm & Dock Bundle",
            "set",
            20.0,
            1450.0,
            29000.0,
            1420.0,
            "HKD",
        ),
    ]

    cur.executemany(
        """
        INSERT INTO master_po_budgets (
            po_number, project_name, department, approved_vendor, item_code,
            description, unit, budget_qty, budget_unit_price, budget_line_total,
            historical_avg_unit_price, currency
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        po_rows,
    )

    now = datetime.now()
    ts_d3 = (now - timedelta(days=3)).strftime("%Y-%m-%d 14:22:10")
    ts_d2 = (now - timedelta(days=2)).strftime("%Y-%m-%d 17:05:44")
    ts_d1_am = (now - timedelta(days=1)).strftime("%Y-%m-%d 11:30:02")
    ts_d1_pm = (now - timedelta(days=1)).strftime("%Y-%m-%d 16:40:00")

    seeded_logs = [
        (
            "LOG-SEED-001",
            "BATCH-SEED-A",
            "vendor_quote_nov_cleaning.pdf",
            "Metro Facility Services HK",
            "PO-2026-0988",
            42000.0,
            41500.0,
            500.0,
            "LOW",
            "1.2% minor fuel surcharge within 5% tolerance (Clause 4.1).",
            "APPROVED",
            "Yongyi YE (BA/QA)",
            "Verified against Q4 framework rate card; approved within tolerance.",
            ts_d3,
        ),
        (
            "LOG-SEED-002",
            "BATCH-SEED-B",
            "subcon_cable_variation_v2.csv",
            "Kowloon Cable Works Ltd",
            "PO-2026-0994",
            128500.0,
            98000.0,
            30500.0,
            "HIGH",
            "Unapproved variation order (+31.1% over PO cap) + missing Finance Controller approval ref.",
            "REJECTED",
            "Yongyi YE (BA/QA)",
            "Rejected per SOP Clause 2.3 & 4.2; returned to vendor for revised breakdown.",
            ts_d2,
        ),
        (
            "LOG-SEED-003",
            "BATCH-SEED-C",
            "cloud_backup_renewal_q4.pdf",
            "Apex Cloud Solutions HK Ltd",
            "PO-2026-0999",
            58400.0,
            54000.0,
            4400.0,
            "MEDIUM",
            "+8.1% FX & storage tier increase; BRN verified.",
            "ESCALATED",
            "Yongyi YE (BA/QA)",
            "Escalated to Finance Controller for Clause 2.3 sign-off (>HK$50,000).",
            ts_d1_am,
        ),
        (
            "LOG-SEED-004",
            "BATCH-SEED-D",
            "delta_monitors_batch1.csv",
            "Delta Office Supplies HK Ltd",
            "PO-2026-1004",
            32000.0,
            32000.0,
            0.0,
            "PASS",
            "Batch 1 below HK$50,000 threshold; BRN verified.",
            "APPROVED",
            "Yongyi YE (BA/QA)",
            "Initial workstation batch approved under Clause 2.2.",
            ts_d1_pm,
        ),
    ]

    cur.executemany(
        """
        INSERT INTO audit_logs (
            log_id, batch_id, document_name, vendor_name, po_number,
            total_quoted, total_budget, variance_amount, max_severity,
            findings_summary, decision, reviewer, review_note, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        seeded_logs,
    )

    conn.commit()
    conn.close()


class _SimplePDF(FPDF):
    def footer(self) -> None:
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.cell(0, 10, f"Page {self.page_no()}", align="C")


def _write_quote_pdf(
    out_path: Path,
    title: str,
    doc_id: str,
    vendor_name: str,
    vendor_brn: str | None,
    po_number: str,
    issue_date: str,
    approval_ref: str | None,
    rows: list[tuple[int, str, str, str, float, float, float]],
) -> None:
    pdf = _SimplePDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, title, ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Document ID: {doc_id}    |    Issue Date: {issue_date}", ln=True)
    pdf.cell(0, 6, f"Vendor Name: {vendor_name}", ln=True)
    pdf.cell(0, 6, f"HK BRN: {vendor_brn if vendor_brn else 'NOT PROVIDED'}", ln=True)
    pdf.cell(0, 6, f"PO Reference: {po_number}    |    Currency: HKD", ln=True)
    pdf.cell(0, 6, f"Pre-Approval Ref: {approval_ref if approval_ref else 'N/A'}", ln=True)
    pdf.ln(6)

    # Table header
    col_widths = [10, 22, 66, 16, 18, 26, 30]
    headers = ["#", "Item Code", "Description", "Unit", "Qty", "Unit Price", "Line Total"]
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(235, 240, 247)
    for w, h in zip(col_widths, headers):
        pdf.cell(w, 8, h, border=1, fill=True, align="C")
    pdf.ln()

    pdf.set_font("Helvetica", "", 9)
    grand_total = 0.0
    for idx, code, desc, unit, qty, up, total in rows:
        grand_total += total
        vals = [str(idx), code, desc[:36], unit, f"{qty:,.1f}", f"{up:,.2f}", f"{total:,.2f}"]
        aligns = ["C", "C", "L", "C", "R", "R", "R"]
        for w, val, al in zip(col_widths, vals, aligns):
            pdf.cell(w, 8, val, border=1, align=al)
        pdf.ln()

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, f"Grand Total (HKD): {grand_total:,.2f}", ln=True, align="R")
    pdf.output(str(out_path))


def generate_sample_quotes(samples_dir: Path = SAMPLES_DIR) -> None:
    samples_dir.mkdir(parents=True, exist_ok=True)
    today_str = datetime.now().strftime("%Y-%m-%d")
    yest_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    # 1. Clean passing quotation (PO-2026-1002)
    _write_quote_pdf(
        out_path=samples_dir / "sample_quote_pass_PO1002.pdf",
        title="VENDOR QUOTATION - APEX CLOUD SOLUTIONS HK LTD",
        doc_id="QT-APEX-2026-088",
        vendor_name="Apex Cloud Solutions HK Ltd",
        vendor_brn="71234568",
        po_number="PO-2026-1002",
        issue_date=yest_str,
        approval_ref="APR-IT-2026-041",
        rows=[
            (1, "IT-201", "Enterprise SQL Warehouse Compute Node (Annual)", "unit", 2.0, 18000.0, 36000.0),
            (2, "IT-202", "Power BI Embedded Capacity Setup & Migration", "man-day", 6.0, 2200.0, 13200.0),
        ],
    )

    # 2. High-risk anomalous quotation (PO-2026-1001)
    _write_quote_pdf(
        out_path=samples_dir / "sample_quote_anomaly_PO1001.pdf",
        title="SUBCONTRACTOR QUOTATION - HARBOUR STEEL & ENGINEERING",
        doc_id="QT-HS-2026-519",
        vendor_name="Harbour Steel & Engineering Co.",
        vendor_brn=None,  # Missing BRN compliance defect
        po_number="PO-2026-1001",
        issue_date=today_str,
        approval_ref=None,  # Missing > HK$250,000 CFO / Tender Committee approval ref
        rows=[
            (1, "MAT-101", "High-Yield Deformed Steel Bar Grade 500B", "ton", 40.0, 7720.0, 308800.0),  # +24.5% vs budget
            (2, "MAT-102", "Ready-Mix Concrete Grade C40", "m3", 112.0, 1050.0, 117600.0),  # +12% qty mismatch
            (3, "SRV-101", "Site Safety Scaffolding Inspection", "lot", 1.0, 18000.0, 18000.0),  # exact match
            (4, "SRV-999", "Unapproved Weekend Crane Mobilization Fee", "lot", 1.0, 28500.0, 28500.0),  # unmatched PO item
        ],
    )

    # 3. CSV tabular quote (PO-2026-1003) with arithmetic error + moderate variance
    csv_df = pd.DataFrame(
        [
            {
                "document_id": "INV-PMEP-2026-309",
                "document_type": "Invoice",
                "vendor_name": "Pacific MEP & Fit-out Ltd",
                "vendor_brn": "68901234",
                "po_number": "PO-2026-1003",
                "issue_date": yest_str,
                "approval_ref": "APR-ADM-2026-019",
                "currency": "HKD",
                "line_no": 1,
                "item_code": "MEP-301",
                "description": "LED Panel Lighting Fixture 40W",
                "unit": "unit",
                "quantity": 50.0,
                "unit_price": 345.0,  # +7.8% over 320 budget -> MEDIUM
                "line_total": 17500.0,  # Arithmetic mismatch! 50 * 345 = 17250.0
            },
            {
                "document_id": "INV-PMEP-2026-309",
                "document_type": "Invoice",
                "vendor_name": "Pacific MEP & Fit-out Ltd",
                "vendor_brn": "68901234",
                "po_number": "PO-2026-1003",
                "issue_date": yest_str,
                "approval_ref": "APR-ADM-2026-019",
                "currency": "HKD",
                "line_no": 2,
                "item_code": "MEP-302",
                "description": "Cat6A Structured Cabling & Patch Panel",
                "unit": "lot",
                "quantity": 1.0,
                "unit_price": 24000.0,
                "line_total": 24000.0,
            },
        ]
    )
    csv_df.to_csv(samples_dir / "sample_quote_batch_PO1003.csv", index=False)

    # 4. Split-order fraud sample (PO-2026-1004: HK$29,000 alone <= 50k, but + HK$32,000 recent log = HK$61,000!)
    split_df = pd.DataFrame(
        [
            {
                "document_id": "QT-DELTA-2026-002",
                "document_type": "Quotation",
                "vendor_name": "Delta Office Supplies HK Ltd",
                "vendor_brn": "74561239",
                "po_number": "PO-2026-1004",
                "issue_date": today_str,
                "approval_ref": "",
                "currency": "HKD",
                "line_no": 1,
                "item_code": "OFF-401",
                "description": "Ergonomic Workstation Monitor Arm & Dock Bundle",
                "unit": "set",
                "quantity": 20.0,
                "unit_price": 1450.0,
                "line_total": 29000.0,
            }
        ]
    )
    split_df.to_csv(samples_dir / "sample_quote_split_fraud_PO1004.csv", index=False)

    # 5. Three-Quote Competitive Bidding Pack for PO-2026-1001 (Multi-Vendor Bid Comparison)
    bid_a = pd.DataFrame(
        [
            {"document_id": "BID-A-HS-01", "document_type": "Quotation", "vendor_name": "Harbour Steel & Engineering Co.", "vendor_brn": "", "po_number": "PO-2026-1001", "issue_date": today_str, "approval_ref": "", "currency": "HKD", "line_no": 1, "item_code": "MAT-101", "description": "High-Yield Deformed Steel Bar Grade 500B", "unit": "ton", "quantity": 40.0, "unit_price": 7720.0, "line_total": 308800.0},
            {"document_id": "BID-A-HS-01", "document_type": "Quotation", "vendor_name": "Harbour Steel & Engineering Co.", "vendor_brn": "", "po_number": "PO-2026-1001", "issue_date": today_str, "approval_ref": "", "currency": "HKD", "line_no": 2, "item_code": "MAT-102", "description": "Ready-Mix Concrete Grade C40", "unit": "m3", "quantity": 112.0, "unit_price": 1050.0, "line_total": 117600.0},
            {"document_id": "BID-A-HS-01", "document_type": "Quotation", "vendor_name": "Harbour Steel & Engineering Co.", "vendor_brn": "", "po_number": "PO-2026-1001", "issue_date": today_str, "approval_ref": "", "currency": "HKD", "line_no": 3, "item_code": "SRV-101", "description": "Site Safety Scaffolding Inspection", "unit": "lot", "quantity": 1.0, "unit_price": 18000.0, "line_total": 18000.0},
            {"document_id": "BID-A-HS-01", "document_type": "Quotation", "vendor_name": "Harbour Steel & Engineering Co.", "vendor_brn": "", "po_number": "PO-2026-1001", "issue_date": today_str, "approval_ref": "", "currency": "HKD", "line_no": 4, "item_code": "SRV-999", "description": "Unapproved Weekend Crane Mobilization Fee", "unit": "lot", "quantity": 1.0, "unit_price": 28500.0, "line_total": 28500.0},
        ]
    )
    bid_b = pd.DataFrame(
        [
            {"document_id": "BID-B-KC-02", "document_type": "Quotation", "vendor_name": "Kowloon Civil & Steel Works Ltd", "vendor_brn": "62348910", "po_number": "PO-2026-1001", "issue_date": today_str, "approval_ref": "TC-CFO-2026-108", "currency": "HKD", "line_no": 1, "item_code": "MAT-101", "description": "High-Yield Deformed Steel Bar Grade 500B", "unit": "ton", "quantity": 40.0, "unit_price": 6080.0, "line_total": 243200.0},
            {"document_id": "BID-B-KC-02", "document_type": "Quotation", "vendor_name": "Kowloon Civil & Steel Works Ltd", "vendor_brn": "62348910", "po_number": "PO-2026-1001", "issue_date": today_str, "approval_ref": "TC-CFO-2026-108", "currency": "HKD", "line_no": 2, "item_code": "MAT-102", "description": "Ready-Mix Concrete Grade C40", "unit": "m3", "quantity": 100.0, "unit_price": 1030.0, "line_total": 103000.0},
            {"document_id": "BID-B-KC-02", "document_type": "Quotation", "vendor_name": "Kowloon Civil & Steel Works Ltd", "vendor_brn": "62348910", "po_number": "PO-2026-1001", "issue_date": today_str, "approval_ref": "TC-CFO-2026-108", "currency": "HKD", "line_no": 3, "item_code": "SRV-101", "description": "Site Safety Scaffolding Inspection", "unit": "lot", "quantity": 1.0, "unit_price": 17600.0, "line_total": 17600.0},
        ]
    )
    bid_c = pd.DataFrame(
        [
            {"document_id": "BID-C-VG-03", "document_type": "Quotation", "vendor_name": "Victoria Harbour Builders Ltd", "vendor_brn": "69112233", "po_number": "PO-2026-1001", "issue_date": today_str, "approval_ref": "TC-CFO-2026-109", "currency": "HKD", "line_no": 1, "item_code": "MAT-101", "description": "High-Yield Deformed Steel Bar Grade 500B", "unit": "ton", "quantity": 40.0, "unit_price": 6350.0, "line_total": 254000.0},
            {"document_id": "BID-C-VG-03", "document_type": "Quotation", "vendor_name": "Victoria Harbour Builders Ltd", "vendor_brn": "69112233", "po_number": "PO-2026-1001", "issue_date": today_str, "approval_ref": "TC-CFO-2026-109", "currency": "HKD", "line_no": 2, "item_code": "MAT-102", "description": "Ready-Mix Concrete Grade C40", "unit": "m3", "quantity": 100.0, "unit_price": 1150.0, "line_total": 115000.0},
            # Intentionally omits SRV-101 to demonstrate Missing Scope detection!
        ]
    )
    bid_a.to_csv(samples_dir / "bid_vendorA_harbour_PO1001.csv", index=False)
    bid_b.to_csv(samples_dir / "bid_vendorB_kowloon_PO1001.csv", index=False)
    bid_c.to_csv(samples_dir / "bid_vendorC_victoria_PO1001.csv", index=False)


def generate_sop_pdf(samples_dir: Path = SAMPLES_DIR) -> None:
    samples_dir.mkdir(parents=True, exist_ok=True)
    pdf = _SimplePDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    pages = [
        (
            "Page 1 - Purpose, Scope & Segregation of Duties",
            [
                ("Clause 1.1 Policy Scope", "This Standard Operating Procedure (SOP-FIN-PROC-2026-v3) governs all vendor quotations, subcontractor variation claims, and supplier invoices processed by Hong Kong Operations, Procurement, and Finance teams."),
                ("Clause 1.2 Segregation of Duties (Maker-Checker)", "No employee may both raise a Purchase Order (Maker) and approve the corresponding vendor quotation or invoice payment (Checker). All automated reconciliation exceptions require independent human review by a designated Business Analyst, Procurement Officer, or Finance Controller."),
                ("Clause 1.3 Currency Standard", "All domestic procurement budgets and master PO ledgers are denominated in Hong Kong Dollars (HKD). Foreign currency invoices (USD/RMB/EUR) must be converted using the Corporate Treasury daily spot rate on the invoice issue date."),
            ],
        ),
        (
            "Page 2 - Approval Thresholds & Competitive Bidding",
            [
                ("Clause 2.1 Micro-Purchases (Up to HK$10,000)", "Transactions with a total value of HK$10,000 or below require at least one written quotation and approval by the Department Manager."),
                ("Clause 2.2 Standard Purchases (HK$10,001 to HK$50,000)", "Transactions above HK$10,000 and up to HK$50,000 require at least two comparable vendor quotations and joint sign-off by the Department Manager and Procurement Lead."),
                ("Clause 2.3 Major Purchases (HK$50,001 to HK$250,000)", "Transactions exceeding HK$50,000 and up to HK$250,000 require at least three competitive quotations, a formal Pre-Approval Reference ID (Approval Ref) issued prior to commitment, and sign-off by the Finance Controller."),
                ("Clause 2.4 Executive & Tender Committee (> HK$250,000)", "Any single contract, quotation, or cumulative Purchase Order exceeding HK$250,000 must be reviewed by the Tender Committee and countersigned by the Chief Financial Officer (CFO), bearing an executive Pre-Approval Reference ID prefixed with 'TC-' or 'CFO-' before binding commitment."),
            ],
        ),
        (
            "Page 3 - Mandatory Vendor & Document Compliance Fields",
            [
                ("Clause 3.1 Hong Kong Business Registration Number (BRN)", "Every Hong Kong-registered supplier or subcontractor submitting a quotation or invoice above HK$5,000 must state a valid 8-digit Hong Kong Business Registration Number (BRN) on the document. Documents missing a valid BRN must be flagged as HIGH risk and held from payment."),
                ("Clause 3.2 Mandatory PO & Approval References", "All vendor invoices and quotations tied to budgeted projects must display a valid Purchase Order (PO) number. If the total amount exceeds HK$50,000, a valid Pre-Approval Reference ID (Approval Ref) is mandatory; absence triggers a HIGH compliance alert."),
                ("Clause 3.3 Vendor Bank Detail Changes", "Any invoice requesting remittance to a bank account different from the master vendor registry must undergo out-of-band phone verification with a registered company director, logged in the audit trail before settlement."),
            ],
        ),
        (
            "Page 4 - Line-Item Reconciliation & Variance Tolerances",
            [
                ("Clause 4.1 Price Variance Tolerance (<= 5% Pass)", "During line-by-line reconciliation against the master PO budget and historical average unit price, a unit price or line total variance within +/- 5.0% (inclusive) is classified as PASS or LOW risk and eligible for standard approval."),
                ("Clause 4.2 Moderate Variance (> 5% to 15% Medium Alert)", "A unit price variance, quantity excess, or line total overrun greater than 5.0% and up to 15.0% triggers a MEDIUM alert. The reviewer must record written justification (e.g., raw material index surge or site measurement adjustment) before approving."),
                ("Clause 4.3 Severe Variance (> 15% High Alert)", "Any unit price spike or budget overrun exceeding 15.0% above master budget or historical baseline triggers a HIGH severity alert. Payment is frozen pending formal re-negotiation or CFO/Finance Controller exception sign-off."),
                ("Clause 4.4 Unmatched Line Items & Arithmetic Errors", "Any quoted line item whose item code does not exist in the approved master PO (Unmatched PO Item) is a HIGH severity breach and cannot be auto-approved. Any line where quantity multiplied by unit price differs from the stated line total by more than HK$1.00 triggers an ARITHMETIC_ERROR alert."),
            ],
        ),
        (
            "Page 5 - Exception SLA, Escalation & Audit Retention",
            [
                ("Clause 5.1 Exception Review SLA", "MEDIUM alerts must be resolved within 48 business hours. HIGH severity compliance breaches or price spikes above 15% must be triaged within 24 business hours via Human-in-the-Loop review (Approve with justification, Reject to vendor, or Escalate to Finance Controller)."),
                ("Clause 5.2 Audit Trail & Record Retention", "Every human review decision (decision status, reviewer identity, timestamp, variance amount, and written rationale) must be recorded in an immutable audit log and retained for at least 7 years in accordance with the Hong Kong Companies Ordinance (Cap. 622) and Inland Revenue Ordinance."),
                ("Clause 5.3 Anti-Splitting & Whistleblowing", "Splitting a single procurement into multiple smaller quotations below HK$50,000 to bypass Finance Controller approval is strictly prohibited. Suspected circumvention must be escalated immediately to Internal Audit via the Compliance Hotline."),
            ],
        ),
    ]

    for page_title, clauses in pages:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(0, 10, "HONG KONG ENTERPRISE PROCUREMENT & FINANCE COMPLIANCE SOP", ln=True)
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_text_color(30, 80, 140)
        pdf.cell(0, 8, page_title, ln=True)
        pdf.set_text_color(0, 0, 0)
        pdf.ln(3)

        for heading, body in clauses:
            pdf.set_font("Helvetica", "B", 10)
            pdf.cell(0, 7, heading, ln=True)
            pdf.set_font("Helvetica", "", 10)
            pdf.multi_cell(0, 6, body)
            pdf.ln(3)

    out_sop = samples_dir / "HK_Procurement_Compliance_SOP_2026.pdf"
    try:
        pdf.output(str(out_sop))
    except PermissionError:
        if not out_sop.exists():
            raise


def main() -> None:
    init_sqlite_db()
    generate_sample_quotes()
    generate_sop_pdf()
    print(f"Seeded SQLite DB at: {DB_PATH}")
    print(f"Seeded sample files in: {SAMPLES_DIR}")


if __name__ == "__main__":
    main()
