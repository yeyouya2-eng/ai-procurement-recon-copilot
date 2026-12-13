"""Streamlit web application for Enterprise AI Quote Reconciliation, 3-Bid Comparison & Compliance Copilot."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from scripts.run_eval import AB_REPORT_PATH, run_ab_evaluation
from scripts.seed_demo_data import main as seed_demo_main
from src.audit_repo import (
    import_master_budgets_df,
    load_audit_logs_df,
    load_master_budgets_df,
    record_audit_decision,
)
from src.config import DB_PATH, SAMPLES_DIR, AppConfig
from src.doc_parser import (
    extract_pdf_pages,
    format_pages_for_llm,
    parse_tabular_quote,
)
from src.llm_client import LLMClient
from src.rag_engine import HybridSopRag, extract_query_amounts
from src.recon_engine import (
    RECON_SQL_QUERY,
    SPLIT_ORDER_SQL_QUERY,
    ReconRules,
    compare_vendor_bids,
    fetch_master_po_rows,
    reconcile_quote,
)

st.set_page_config(
    page_title="HK AI Procurement & Compliance Copilot",
    page_icon="🛡️",
    layout="wide",
)

IS_PUBLIC_CLOUD = bool(os.getenv("RENDER") or os.getenv("STREAMLIT_SHARING_MODE"))

if not DB_PATH.exists():
    seed_demo_main()


@st.cache_resource
def get_cached_default_rag() -> HybridSopRag:
    """Cache the default SOP PDF chunks and BM25/TF-IDF index across Streamlit reruns."""
    return HybridSopRag()


def _md_safe(text: str) -> str:
    """Escape literal dollar signs so Streamlit Markdown does not parse HK$ amounts as LaTeX math."""
    return str(text).replace("$", "\\$")


def _severity_badge(sev: str) -> str:
    colors = {
        "HIGH": "🔴 HIGH",
        "MEDIUM": "🟠 MEDIUM",
        "LOW": "🟡 LOW",
        "PASS": "🟢 PASS",
    }
    return colors.get(sev, sev)


# ==============================================================================
# SIDEBAR CONFIGURATION
# ==============================================================================
with st.sidebar:
    st.title("⚙️ Runtime Config")
    provider_choice = st.selectbox(
        "LLM Provider",
        options=["gemini", "deepseek", "openai", "demo"],
        index=0,
        help="Select 'demo' for 100% offline deterministic fallback without an API key.",
    )
    user_api_key = st.text_input(
        "API Key (optional if in .env / Secrets)",
        type="password",
        placeholder="Paste Gemini / DeepSeek key...",
    )
    config = AppConfig.load(
        override_provider=provider_choice,
        override_api_key=user_api_key if user_api_key else None,
    )
    llm_client = LLMClient(config)

    if config.provider == "demo" or not config.active_api_key():
        st.info("Mode: **Offline Deterministic Demo** (zero API cost; add key to enable live LLM).")
    else:
        st.success(f"Mode: **Live {config.provider.upper()}** connected.")

    with st.expander("📐 Company Rule Thresholds", expanded=False):
        st.caption(
            "Variance % checks the strictest (max) gap across: Quote vs PO Budget, Quote Unit Price vs Historical Avg Price, and Quote Qty vs PO Qty."
        )
        brn_thresh = st.number_input("BRN Mandatory Above (HKD)", min_value=0.0, value=5000.0, step=1000.0)
        appr_thresh = st.number_input("Pre-Approval Ref Above (HKD)", min_value=0.0, value=50000.0, step=5000.0)
        cfo_thresh = st.number_input("CFO & Tender Committee Above (HKD)", min_value=0.0, value=250000.0, step=25000.0)
        low_tol = st.slider(
            "Auto-Pass Tolerance (<= %)",
            min_value=1.0,
            max_value=15.0,
            value=5.0,
            step=0.5,
            help="Max variance (vs PO Budget & Historical Price) <= this % is PASS/LOW.",
        )
        high_tol = st.slider(
            "High-Risk Escalation (> %)",
            min_value=5.0,
            max_value=40.0,
            value=15.0,
            step=1.0,
            help="Strictly GREATER than this % triggers HIGH risk; between Tolerance and this % is MEDIUM.",
        )
        split_days = st.slider(
            "Anti-Splitting Lookback Window (Days)",
            min_value=1,
            max_value=30,
            value=7,
            step=1,
            help="Cumulative window (e.g. 7-day weekly or 30-day monthly audit cycle) to detect split-order threshold circumvention.",
        )
        active_rules = ReconRules(
            brn_threshold_hkd=float(brn_thresh),
            approval_threshold_hkd=float(appr_thresh),
            cfo_threshold_hkd=float(max(cfo_thresh, appr_thresh)),
            low_tol_pct=float(low_tol),
            high_tol_pct=float(max(high_tol, low_tol + 1.0)),
            split_window_days=int(split_days),
        )

    st.divider()
    st.markdown(
        "**Flagship Capabilities**\n"
        "- **Tab 1**: Single-Quote Recon, Anti-Splitting Fraud Check, HITL & AI Email Drafter\n"
        "- **Tab 2**: Multi-Vendor 3-Quote Competitive Bid Comparison\n"
        "- **Tab 3**: Citation-Enforced SOP RAG (v1 vs v2 Numeric Tier Toggle)\n"
        "- **Tab 4**: Executive BI Dashboard, Audit Ledger & 25-Case A/B Eval Lab"
    )

st.title("🛡️ Enterprise AI Procurement Reconciliation & Compliance Copilot")
st.caption(
    "Hong Kong Finance, Procurement & Risk Analytics Platform | "
    "Gemini Structured Extraction · Deterministic SQL Rules · Anti-Splitting & 3-Bid Comparison · HITL Audit · v1/v2 Evaluated RAG"
)

tab_recon, tab_bids, tab_rag, tab_bi = st.tabs(
    [
        "📄 Quote Recon, HITL & AI Memo",
        "⚖️ 3-Quote Bid Comparison",
        "📚 Anti-Hallucination SOP Q&A",
        "📈 Executive BI, Audit & A/B Eval Lab",
    ]
)

# ==============================================================================
# TAB 1: SINGLE-QUOTE RECONCILIATION, SPLIT-ORDER FRAUD, HITL & AI EMAIL DRAFTER
# ==============================================================================
with tab_recon:
    st.subheader("1. Upload Vendor Quotation / Invoice (PDF, CSV, XLSX) or Load HK Demo Case")
    col_up, col_sample = st.columns([2, 1])

    with col_up:
        uploaded_quote = st.file_uploader(
            "Upload Quotation / Invoice",
            type=["pdf", "csv", "xlsx", "xls"],
            key="quote_uploader",
        )
    with col_sample:
        sample_map = {
            "None": None,
            "PO1001 · High Risk PDF (+24.5% spike)": "sample_quote_anomaly_PO1001.pdf",
            "PO1004 · Split-Order Fraud CSV": "sample_quote_split_fraud_PO1004.csv",
            "PO1003 · Arithmetic Error CSV": "sample_quote_batch_PO1003.csv",
            "PO1002 · Clean Pass PDF": "sample_quote_pass_PO1002.pdf",
        }
        sample_choice = st.selectbox("Or select built-in HK test case", options=list(sample_map.keys()))

    run_recon_btn = st.button("🚀 Run Extraction, Fraud & Budget Reconciliation", type="primary")

    if run_recon_btn:
        file_bytes: bytes | None = None
        filename: str = ""

        if uploaded_quote is not None:
            file_bytes = uploaded_quote.getvalue()
            filename = uploaded_quote.name
        elif sample_map[sample_choice] is not None:
            sample_fname = str(sample_map[sample_choice])
            sample_path = SAMPLES_DIR / sample_fname
            file_bytes = sample_path.read_bytes()
            filename = sample_fname
        else:
            st.warning("Please upload a file or choose a built-in sample case first.")

        if file_bytes is not None:
            ext = Path(filename).suffix.lower()
            warn_msg = None
            with st.spinner(f"Parsing & reconciling `{filename}`..."):
                if ext == ".pdf":
                    pages = extract_pdf_pages(file_bytes)
                    formatted = format_pages_for_llm(pages)
                    extracted, warn_msg = llm_client.extract_quote(formatted, pages, filename)
                else:
                    extracted = parse_tabular_quote(file_bytes, filename)

                summary = reconcile_quote(extracted, document_name=filename, rules=active_rules)

            st.session_state["last_extracted"] = extracted
            st.session_state["last_summary"] = summary
            st.session_state["last_warn"] = warn_msg
            st.session_state.pop("linked_sop_ans", None)
            st.session_state.pop("drafted_memo", None)

    if "last_summary" in st.session_state:
        extracted = st.session_state["last_extracted"]
        summary = st.session_state["last_summary"]
        warn_msg = st.session_state.get("last_warn")

        if warn_msg:
            st.warning(warn_msg)

        master_rows = fetch_master_po_rows(summary.po_number)
        project_label = master_rows[0]["project_name"] if master_rows else "Unregistered PO Project"
        dept_label = master_rows[0]["department"] if master_rows else "N/A"
        st.info(
            _md_safe(
                f"🏢 **Vendor:** `{summary.vendor_name}` &nbsp;|&nbsp; "
                f"📋 **PO & Project:** `{summary.po_number}` — {project_label} ({dept_label}) &nbsp;|&nbsp; "
                f"📎 **Document:** `{summary.document_name}`"
            )
        )

        # Highlight split-order fraud prominently if triggered
        if any(f.rule_code == "SPLIT_ORDER_FRAUD" for f in summary.findings):
            st.error(
                _md_safe(
                    "🚨 **ANTI-SPLITTING FRAUD ALERT (SOP Clause 5.3):** Although this single quote is below "
                    f"HK${active_rules.approval_threshold_hkd:,.0f}, cumulative {active_rules.split_window_days}-day submissions from "
                    f"**{summary.vendor_name}** breach the approval threshold without Finance Controller sign-off!"
                )
            )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Max Risk Level", _severity_badge(summary.max_severity))
        m2.metric("Quoted Total (HKD)", f"{summary.total_quoted:,.2f}")
        m3.metric("Master PO Budget (HKD)", f"{summary.total_budget:,.2f}")
        m4.metric(
            "Total Variance",
            f"{summary.total_variance:+,.2f} HKD",
            delta=f"{summary.total_variance_pct:+.1f}%",
            delta_color="inverse",
        )

        with st.expander("🔍 Inspect Extracted Structured Fields & Deterministic SQL Queries", expanded=False):
            c_left, c_right = st.columns(2)
            with c_left:
                st.markdown("**Extracted JSON Payload**")
                st.json(extracted.model_dump())
            with c_right:
                st.markdown("**SQL Master PO Lookup & Anti-Splitting Fraud Query**")
                st.code(RECON_SQL_QUERY.strip() + "\n\n-- Anti-Splitting Check:\n" + SPLIT_ORDER_SQL_QUERY.strip(), language="sql")
                if master_rows:
                    st.dataframe(pd.DataFrame(master_rows), use_container_width=True)
                else:
                    st.error(f"No rows found in `master_po_budgets` for PO `{summary.po_number}`.")

        st.subheader("2. Line-by-Line & Compliance Reconciliation Findings")
        findings_df = pd.DataFrame([f.model_dump() for f in summary.findings])
        findings_df["severity_badge"] = findings_df["severity"].map(_severity_badge)
        findings_df = findings_df.rename(
            columns={
                "variance_pct": "vs_budget_pct",
                "hist_price_var_pct": "vs_hist_price_pct",
            }
        )
        display_cols = [
            "finding_id",
            "severity_badge",
            "item_code",
            "rule_code",
            "quoted_amount",
            "budget_amount",
            "variance_amount",
            "vs_budget_pct",
            "vs_hist_price_pct",
            "sop_clause_ref",
            "explanation",
        ]
        st.dataframe(
            findings_df[display_cols],
            use_container_width=True,
            hide_index=True,
            column_config={
                "explanation": st.column_config.TextColumn("explanation", width="large"),
            },
        )
        with st.expander("📝 Read Full Untruncated Explanations", expanded=False):
            for f in summary.findings:
                st.markdown(
                    _md_safe(
                        f"- **{_severity_badge(f.severity)} `{f.finding_id}` (`{f.item_code}` · {f.rule_code} · {f.sop_clause_ref})**: "
                        f"{f.explanation}"
                    )
                )

        # Action Bar: RAG Policy Lookup + AI Business Email Drafters
        flagged_items = [f for f in summary.findings if f.severity in {"HIGH", "MEDIUM"}]
        if flagged_items:
            col_act1, col_act2, col_act3 = st.columns(3)
            with col_act1:
                if st.button("📖 Lookup SOP Policy (via RAG)", use_container_width=True):
                    rag_linked = get_cached_default_rag()
                    clause_refs = [f.sop_clause_ref for f in flagged_items]
                    auto_query = (
                        "Summarize the exact SOP handling actions, approval level, and SLA required for these flagged items: "
                        + "; ".join(f"{f.item_code} {f.rule_code} ({f.sop_clause_ref})" for f in flagged_items)
                    )
                    with st.spinner("Retrieving exact SOP clauses & generating remediation guidance..."):
                        linked_ans, _ = rag_linked.lookup_for_findings(
                            clause_refs=clause_refs,
                            question=auto_query,
                            llm_client=llm_client,
                        )
                    st.session_state["linked_sop_ans"] = linked_ans
            with col_act2:
                if st.button("✉️ Draft Vendor Rejection Email", use_container_width=True):
                    with st.spinner("Drafting grounded vendor revision email..."):
                        memo_txt, memo_src = llm_client.draft_business_memo(summary, memo_type="vendor_rejection")
                    st.session_state["drafted_memo"] = ("Vendor Rejection & Revision Email", memo_txt, memo_src)
            with col_act3:
                if st.button("📨 Draft CFO Escalation Brief", use_container_width=True):
                    with st.spinner("Drafting Finance Controller / CFO escalation brief..."):
                        memo_txt, memo_src = llm_client.draft_business_memo(summary, memo_type="cfo_escalation")
                    st.session_state["drafted_memo"] = ("CFO / Finance Controller Escalation Brief", memo_txt, memo_src)

            if "linked_sop_ans" in st.session_state:
                lans = st.session_state["linked_sop_ans"]
                st.info(_md_safe(f"**SOP Remediation Guidance (`{lans.provider_used}`)**\n\n{lans.answer}"))
                for cit in lans.citations:
                    st.caption(_md_safe(f"📌 {cit.clause_id} (Page {cit.page_number}, `{cit.doc_name}`): \"{cit.quote}\""))

            if "drafted_memo" in st.session_state:
                m_title, m_body, m_src = st.session_state["drafted_memo"]
                st.success(f"**{m_title}** (`{m_src}` — grounded strictly in deterministic HKD figures)")
                st.text_area("Ready-to-Send Email / Memo (Copy or Edit)", value=m_body, height=240)

        st.subheader("3. Human-in-the-Loop (HITL) Line-by-Line & Bulk Sign-off")
        if summary.requires_human_review:
            st.error(
                f"Action Required per SOP: Max severity is **{summary.max_severity}**. "
                "Review each line item below (or apply a bulk action) before recording to the audit trail."
            )
        else:
            st.success("All rules passed within +/- tolerance. Confirm line decisions or bulk approve below.")

        def _default_line_decision(sev: str, preset: str) -> str:
            if preset == "Bulk: APPROVE ALL":
                return "APPROVED"
            if preset == "Bulk: REJECT ALL":
                return "REJECTED"
            if preset == "Bulk: ESCALATE ALL":
                return "ESCALATED"
            if sev in {"PASS", "LOW"}:
                return "APPROVED"
            if sev == "MEDIUM":
                return "ESCALATED"
            return "REJECTED"

        bulk_preset = st.radio(
            "Quick Preset / Bulk Action (override any individual row below)",
            options=[
                "Smart Default (PASS/LOW→Approve, MEDIUM→Escalate, HIGH→Reject)",
                "Bulk: APPROVE ALL",
                "Bulk: REJECT ALL",
                "Bulk: ESCALATE ALL",
            ],
            horizontal=True,
            key=f"bulk_preset_{summary.batch_id}",
        )

        review_rows = [
            {
                "finding_id": f.finding_id,
                "severity": _severity_badge(f.severity),
                "item_code": f.item_code,
                "rule_code": f.rule_code,
                "variance_hkd": f.variance_amount,
                "sop_clause": f.sop_clause_ref,
                "decision": _default_line_decision(f.severity, bulk_preset),
                "line_note": "",
            }
            for f in summary.findings
        ]

        edited_df = st.data_editor(
            pd.DataFrame(review_rows),
            use_container_width=True,
            hide_index=True,
            disabled=["finding_id", "severity", "item_code", "rule_code", "variance_hkd", "sop_clause"],
            column_config={
                "decision": st.column_config.SelectboxColumn(
                    "Line Decision",
                    options=["APPROVED", "REJECTED", "ESCALATED"],
                    required=True,
                ),
                "line_note": st.column_config.TextColumn("Per-Line Rationale (Optional)", width="medium"),
            },
            key=f"line_editor_{summary.batch_id}_{bulk_preset}",
        )

        decisions_set = set(edited_df["decision"].tolist())
        if "REJECTED" in decisions_set:
            overall_decision = "REJECTED"
        elif "ESCALATED" in decisions_set:
            overall_decision = "ESCALATED"
        else:
            overall_decision = "APPROVED"

        st.caption(
            f"Computed Document-Level Outcome: **`{overall_decision}`** "
            f"(Approved: {(edited_df['decision'] == 'APPROVED').sum()} | "
            f"Escalated: {(edited_df['decision'] == 'ESCALATED').sum()} | "
            f"Rejected: {(edited_df['decision'] == 'REJECTED').sum()})"
        )

        col_r1, col_r2 = st.columns(2)
        with col_r1:
            reviewer_name = st.text_input("Reviewer Name & Role", value="Yongyi YE (BA / QA Reviewer)")
        with col_r2:
            review_note = st.text_input(
                "Overall Audit Summary Note",
                placeholder="e.g., Approved SRV-101; escalated MAT-102 qty; rejected missing BRN & MAT-101 spike.",
            )

        if st.button("✅ Record Line-by-Line Decisions to SQLite Audit Log", type="primary"):
            log_id = record_audit_decision(
                summary=summary,
                decision=overall_decision,
                reviewer=reviewer_name,
                review_note=review_note,
                line_decisions=edited_df.to_dict(orient="records"),
            )
            st.success(f"Audit log persisted! Log ID: `{log_id}` | Overall Outcome: `{overall_decision}` (check Tab 4).")


# ==============================================================================
# TAB 2: MULTI-VENDOR 3-QUOTE COMPETITIVE BID COMPARISON
# ==============================================================================
with tab_bids:
    st.subheader("⚖️ Multi-Vendor Competitive Bidding Evaluation (SOP Clause 2.3 Three-Quote Rule)")
    st.caption(
        "Compare multiple competing subcontractor quotations side-by-side against the Master PO budget, "
        "automatically detecting scope omissions, compliance disqualifications, and optimal compliant award."
    )

    col_b1, col_b2 = st.columns([2, 1])
    with col_b1:
        multi_files = st.file_uploader(
            "Upload 2+ Competing Vendor Quotations (CSV / XLSX / PDF)",
            type=["csv", "xlsx", "xls", "pdf"],
            accept_multiple_files=True,
            key="multi_bid_uploader",
        )
    with col_b2:
        use_demo_pack = st.button("📦 Load 3-Quote HK Tender Pack (PO-2026-1001)", type="primary", use_container_width=True)

    run_custom_bids = st.button("⚖️ Compare Uploaded Bids") if multi_files else False

    if use_demo_pack or run_custom_bids:
        bid_quotes = []
        with st.spinner("Parsing & benchmarking competing vendor bids..."):
            if use_demo_pack:
                demo_files = [
                    "bid_vendorA_harbour_PO1001.csv",
                    "bid_vendorB_kowloon_PO1001.csv",
                    "bid_vendorC_victoria_PO1001.csv",
                ]
                for fn in demo_files:
                    p = SAMPLES_DIR / fn
                    if p.exists():
                        bid_quotes.append((fn, parse_tabular_quote(p, fn)))
            else:
                for uf in multi_files:
                    raw = uf.getvalue()
                    if uf.name.lower().endswith(".pdf"):
                        pgs = extract_pdf_pages(raw)
                        q, _ = llm_client.extract_quote(format_pages_for_llm(pgs), pgs, uf.name)
                    else:
                        q = parse_tabular_quote(raw, uf.name)
                    bid_quotes.append((uf.name, q))

        if bid_quotes:
            st.session_state["bid_comparison"] = compare_vendor_bids(bid_quotes, rules=active_rules)

    if "bid_comparison" in st.session_state:
        comp = st.session_state["bid_comparison"]
        sc_df = pd.DataFrame(comp["scorecard"])
        mat_df = pd.DataFrame(comp["item_matrix"])
        comp_po = comp.get("po_number", "")
        comp_master = fetch_master_po_rows(comp_po)
        comp_proj = comp_master[0]["project_name"] if comp_master else "Custom Tender"

        winner = comp["recommended_vendor"] or "None (All Flagged)"
        if comp["recommended_vendor"]:
            st.success(f"🏆 **Recommended Compliant Award (`{comp_po}` · {comp_proj}):** {winner}")
        else:
            st.error(f"🛑 **Recommended Award (`{comp_po}` · {comp_proj}):** None — all submitted bids failed compliance or scope checks.")

        k1, k2, k3 = st.columns(3)
        compliant_df = sc_df[sc_df["compliance_status"] == "COMPLIANT"]
        lowest_val = float(compliant_df["total_quoted_hkd"].min()) if not compliant_df.empty else 0.0
        k1.metric("Lowest Compliant Bid", f"HK${lowest_val:,.0f}" if lowest_val else "N/A")
        k2.metric("Spread vs Highest Bid", f"HK${comp['potential_savings_vs_highest']:,.0f}")
        disq_cnt = int((sc_df["compliance_status"] != "COMPLIANT").sum())
        k3.metric("Disqualified / Held Bids", f"{disq_cnt} / {len(sc_df)}")
        if lowest_val > active_rules.cfo_threshold_hkd:
            st.info(
                _md_safe(
                    f"ℹ️ **Governance Gate (SOP Clause 2.4):** Lowest compliant bid (HK${lowest_val:,.0f}) exceeds "
                    f"HK${active_rules.cfo_threshold_hkd:,.0f}; submit recommended award to Tender Committee & CFO for countersignature."
                )
            )

        st.markdown("#### 📋 Vendor Compliance & Cost Ranking Scorecard")
        st.dataframe(
            sc_df[
                [
                    "recommendation",
                    "vendor_name",
                    "total_quoted_hkd",
                    "master_budget_hkd",
                    "vs_budget_pct",
                    "high_flags",
                    "missing_scope_items",
                    "key_issues",
                ]
            ],
            use_container_width=True,
            hide_index=True,
            column_config={
                "key_issues": st.column_config.TextColumn("key_issues", width="large"),
            },
        )

        if not mat_df.empty:
            st.markdown("#### 📊 Line-Item Price Comparison vs Master PO Budget (HKD)")
            chart = (
                alt.Chart(mat_df)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                .encode(
                    x=alt.X("item_code:N", title="PO Item Code"),
                    y=alt.Y("line_total:Q", title="Line Total (HKD)"),
                    color=alt.Color("entity:N", title="Bidder / Benchmark"),
                    xOffset="entity:N",
                    tooltip=["item_code", "description", "entity", "unit_price", "line_total"],
                )
                .properties(height=360)
            )
            st.altair_chart(chart, use_container_width=True)


# ==============================================================================
# TAB 3: ANTI-HALLUCINATION SOP COMPLIANCE Q&A (V1 VS V2 TOGGLE)
# ==============================================================================
with tab_rag:
    st.subheader("📚 Enterprise Procurement & Finance Compliance Assistant (Citation-Enforced)")

    col_sop1, col_sop2 = st.columns([2, 1])
    with col_sop1:
        sop_upload = st.file_uploader(
            "Optional: Upload custom SOP PDF/TXT/MD (defaults to HK Procurement SOP 2026)",
            type=["pdf", "txt", "md"],
            key="sop_uploader",
        )
    with col_sop2:
        rag_mode = st.radio(
            "Retriever Strategy (Compare v1 vs v2 Live)",
            options=["v2 Interval-Aware (Document Range Index)", "v1 Lexical Baseline (BM25 + TF-IDF)"],
            index=0,
        )
        use_v2 = rag_mode.startswith("v2")

    if sop_upload is not None:
        tmp_dir = Path(tempfile.mkdtemp())
        tmp_file = tmp_dir / sop_upload.name
        tmp_file.write_bytes(sop_upload.getvalue())
        rag_engine = HybridSopRag(sop_paths=[tmp_file])
        st.caption(f"Loaded custom SOP: `{sop_upload.name}` ({len(rag_engine.chunks)} indexed clauses).")
    else:
        rag_engine = get_cached_default_rag()
        st.caption(
            f"Loaded cached SOP: `HK_Procurement_Compliance_SOP_2026.pdf` "
            f"({len(rag_engine.chunks)} indexed clauses across 5 pages)."
        )

    selected_q = st.selectbox(
        "Ask a Compliance / SOP Question (pick a demo question or type your own and press Enter)",
        options=[
            "How many quotes and approvals are required for a HK$35,000 purchase?",
            "Who needs to approve a small purchase of HK$6,800 and how many quotes are required?",
            "What happens if a quotation exceeds HK$50,000 without an Approval Ref or BRN?",
            "Is dividing a single procurement into multiple smaller quotes under HK$50,000 allowed?",
            "What are our standard supplier payment credit terms — Net 30 or Net 60 days?",
        ],
        index=0,
        accept_new_options=True,
        placeholder="Type your own compliance question or select a sample...",
    )
    user_q = (selected_q or "").strip()
    ask_btn = st.button("🔎 Search SOP & Generate Grounded Answer", type="primary")

    if ask_btn and user_q:
        with st.spinner("Retrieving SOP clauses & verifying citations..."):
            ans, retrieved = rag_engine.ask(
                user_q,
                llm_client=llm_client,
                top_k=3,
                enable_v2_enrichment=use_v2,
            )

        if use_v2:
            detected_amts = extract_query_amounts(user_q)
            if detected_amts:
                fmt_amts = ", ".join(f"HK${a:,.0f}" for a in detected_amts)
                st.caption(
                    f"✨ **v2 Interval Matcher active:** Detected query amount(s) `{fmt_amts}` matched against document-extracted `(min, max)` clause bounds."
                )

        if ans.refused:
            st.warning(_md_safe(f"🛡️ **Guardrail Refusal Triggered** (`{ans.provider_used}`)\n\n{ans.answer}"))
        else:
            st.success(f"✅ **Grounded Policy Answer** (`{ans.provider_used}`)")
            st.markdown(_md_safe(ans.answer))

        if ans.citations:
            st.markdown("#### 📌 Mandatory Verbatim Citations")
            for idx, cit in enumerate(ans.citations, start=1):
                st.info(
                    _md_safe(
                        f"**Citation {idx} — {cit.clause_id} | Page {cit.page_number}** (`{cit.doc_name}`)\n\n"
                        f"> \"{cit.quote}\""
                    )
                )

        with st.expander("Inspect Hybrid Retrieval Scores (BM25 + TF-IDF + Interval Boost)", expanded=False):
            if retrieved:
                cols_show = [
                    c
                    for c in ["clause_id", "page_number", "score", "bm25_sat", "tfidf_cos", "range_boost", "token_coverage", "currency_ranges", "text"]
                    if c in retrieved[0]
                ]
                st.dataframe(pd.DataFrame(retrieved)[cols_show], use_container_width=True, hide_index=True)
            else:
                st.write("No matching chunks above minimum similarity floor.")


# ==============================================================================
# TAB 4: EXECUTIVE BI DASHBOARD, AUDIT TRAIL, MASTER PO DB & V1 VS V2 EVAL LAB
# ==============================================================================
with tab_bi:
    audit_df = load_audit_logs_df()

    st.subheader("📈 Executive Risk & Cost Avoidance Dashboard (All Audited Projects)")
    st.caption(
        "Aggregated company-wide view across ALL reviewed POs and vendors stored in the SQLite Audit Ledger "
        "(whereas Tab 1 inspects a single quote and Tab 2 compares competing bids for one PO)."
    )
    total_audited = float(audit_df["total_quoted"].sum()) if not audit_df.empty else 0.0
    prevented_overcharge = (
        float(
            audit_df.loc[
                audit_df["decision"].isin(["REJECTED", "ESCALATED"]) & (audit_df["variance_amount"] > 0),
                "variance_amount",
            ].sum()
        )
        if not audit_df.empty
        else 0.0
    )
    high_rate = (
        round(100.0 * (audit_df["max_severity"] == "HIGH").sum() / len(audit_df), 1)
        if not audit_df.empty
        else 0.0
    )

    b1, b2, b3, b4 = st.columns(4)
    b1.metric("Total Audited Spend", f"HK${total_audited:,.0f}")
    b2.metric("Prevented / Held Overcharge", f"HK${prevented_overcharge:,.0f}")
    b3.metric("High-Risk Interception Share", f"{high_rate}%")
    b4.metric("Total HITL Audit Decisions", f"{len(audit_df)}")

    if not audit_df.empty:
        ch_l, ch_r = st.columns(2)
        with ch_l:
            sev_counts = audit_df.groupby(["max_severity", "decision"]).size().reset_index(name="count")
            c_sev = (
                alt.Chart(sev_counts)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                .encode(
                    x=alt.X("max_severity:N", title="Max Risk Severity", sort=["HIGH", "MEDIUM", "LOW", "PASS"]),
                    y=alt.Y("count:Q", title="Reviewed Documents"),
                    color=alt.Color("decision:N", title="HITL Decision"),
                    tooltip=["max_severity", "decision", "count"],
                )
                .properties(title="Audit Outcomes by Risk Tier", height=260)
            )
            st.altair_chart(c_sev, use_container_width=True)
        with ch_r:
            vendor_var = audit_df.groupby("vendor_name", as_index=False)["variance_amount"].sum()
            c_var = (
                alt.Chart(vendor_var)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                .encode(
                    x=alt.X("variance_amount:Q", title="Total Over-Budget Amount (Quoted - Budget, HKD)"),
                    y=alt.Y("vendor_name:N", sort="-x", title="Vendor"),
                    color=alt.condition(
                        alt.datum.variance_amount > 0, alt.value("#EF4444"), alt.value("#10B981")
                    ),
                    tooltip=["vendor_name", "variance_amount"],
                )
                .properties(title="Over-Budget Variance by Vendor (Quoted - Budget, HKD)", height=260)
            )
            st.altair_chart(c_var, use_container_width=True)

    st.divider()
    st.subheader("🧪 25-Case RAG A/B Evaluation Lab: v1 Lexical Baseline vs v2 Interval-Aware")
    st.caption(
        "Compares pure lexical hybrid retrieval (v1) against v2 Document-Driven Numeric Interval Matching & Programmatic Verbatim Citation Verification "
        "across 20 in-scope compliance cases + 5 domain-adjacent out-of-scope refusal traps."
    )

    if "eval_ab_report" not in st.session_state and AB_REPORT_PATH.exists():
        st.session_state["eval_ab_report"] = json.loads(AB_REPORT_PATH.read_text(encoding="utf-8"))

    with st.expander("⚙️ Developer Live Re-run (triggers ~45 LLM API calls — recommended locally)", expanded=False):
        if IS_PUBLIC_CLOUD and not user_api_key:
            st.info(
                "On the shared public demo, batch re-running ~45 API calls is locked to protect free-tier quota. "
                "Paste your own API key in the sidebar (or run `python scripts/run_eval.py` locally) to trigger a live batch re-run."
            )
        else:
            st.caption("Triggers 25-case v1 vs v2 A/B evaluation (~44 LLM calls).")
            if st.button("▶️ Re-run Live 25-Case v1 vs v2 A/B Eval Suite"):
                with st.spinner("Running 25-case A/B evaluation..."):
                    st.session_state["eval_ab_report"] = run_ab_evaluation(
                        provider_override=config.provider, save_snapshot=not IS_PUBLIC_CLOUD
                    )

    if "eval_ab_report" in st.session_state:
        ab = st.session_state["eval_ab_report"]
        v1 = ab["v1_baseline"]
        v2 = ab["v2_enriched"]
        delta = ab["delta"]

        st.caption(
            f"Snapshot Telemetry — Provider: `{ab.get('provider_mode', 'gemini')}` | "
            f"v2 Live LLM Calls: `{v2.get('live_llm_calls', 'N/A')}` | "
            f"Fallback Calls: `{v2.get('fallback_calls', 0)}` | "
            f"Pre-LLM Guardrail Refusals: `{v2.get('guardrail_pre_refusals', 'N/A')}`"
        )

        e1, e2, e3, e4 = st.columns(4)
        e1.metric(
            "v2 Retrieval Hit@3",
            f"{v2['retrieval_hit_at_3_pct']}%",
            delta=f"{delta['retrieval_hit_at_3_pp']:+.1f} pp vs v1",
        )
        e2.metric(
            "v2 Clause+Page Citation Acc",
            f"{v2['citation_clause_page_accuracy_pct']}%",
            delta=f"{delta['citation_accuracy_pp']:+.1f} pp vs v1",
        )
        e3.metric(
            "v2 Out-of-Scope Refusal",
            f"{v2['out_of_scope_refusal_accuracy_pct']}%",
            delta=f"{delta['refusal_accuracy_pp']:+.1f} pp vs v1",
        )
        e4.metric(
            "v2 Hallucination Rate",
            f"{v2['hallucination_rate_pct']}%",
            delta=f"{delta['hallucination_pp']:+.1f} pp vs v1",
            delta_color="inverse",
        )

        ab_chart_df = pd.DataFrame(
            [
                {"Metric": "Retrieval Hit@3", "Version": "v1 Baseline", "Score (%)": v1["retrieval_hit_at_3_pct"]},
                {"Metric": "Retrieval Hit@3", "Version": "v2 Enriched", "Score (%)": v2["retrieval_hit_at_3_pct"]},
                {"Metric": "Clause+Page Citation", "Version": "v1 Baseline", "Score (%)": v1["citation_clause_page_accuracy_pct"]},
                {"Metric": "Clause+Page Citation", "Version": "v2 Enriched", "Score (%)": v2["citation_clause_page_accuracy_pct"]},
                {"Metric": "Out-of-Scope Refusal", "Version": "v1 Baseline", "Score (%)": v1["out_of_scope_refusal_accuracy_pct"]},
                {"Metric": "Out-of-Scope Refusal", "Version": "v2 Enriched", "Score (%)": v2["out_of_scope_refusal_accuracy_pct"]},
            ]
        )
        ab_chart = (
            alt.Chart(ab_chart_df)
            .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
            .encode(
                x=alt.X("Metric:N", title="Evaluation Dimension"),
                y=alt.Y("Score (%):Q", scale=alt.Scale(domain=[0, 100])),
                color=alt.Color("Version:N", scale=alt.Scale(range=["#94A3B8", "#2563EB"])),
                xOffset="Version:N",
                tooltip=["Metric", "Version", "Score (%)"],
            )
            .properties(height=280)
        )
        st.altair_chart(ab_chart, use_container_width=True)

        with st.expander("Inspect Case-by-Case v1 vs v2 Comparison (25 Cases)", expanded=False):
            c_v1, c_v2 = st.columns(2)
            with c_v1:
                st.markdown("**v1 Baseline Details**")
                st.dataframe(pd.DataFrame(v1["details"]), use_container_width=True, hide_index=True)
            with c_v2:
                st.markdown("**v2 Enriched Details**")
                st.dataframe(pd.DataFrame(v2["details"]), use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("🧾 Human-in-the-Loop Audit Ledger (SQLite)")
    st.caption(
        "Note: On free cloud containers (Render ephemeral disk), SQLite resets on container restarts; production deployments bind to managed PostgreSQL."
    )
    st.dataframe(audit_df, use_container_width=True, hide_index=True)
    csv_bytes = audit_df.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        label="⬇️ Export Audit Trail CSV",
        data=csv_bytes,
        file_name="procurement_audit_logs.csv",
        mime="text/csv",
    )

    st.divider()
    st.subheader("🗄️ Master PO & Historical Price Ledger (`master_po_budgets`)")
    st.caption(
        "Pre-seeded with 4 HK demo POs for instant walkthrough, and supports uploading any company's own ERP Master PO / Historical Price table (CSV or Excel)."
    )

    master_df = load_master_budgets_df()
    col_u1, col_u2, col_u3 = st.columns([2, 1, 1])
    with col_u1:
        custom_budget_file = st.file_uploader(
            "Upload Custom Master PO / Historical Budget Table (CSV / XLSX)",
            type=["csv", "xlsx", "xls"],
            key="master_po_uploader",
        )
    with col_u2:
        replace_mode = st.checkbox(
            "Replace existing rows",
            value=False,
            disabled=IS_PUBLIC_CLOUD,
            help="Append-only on shared public cloud demo so built-in PO1001–PO1004 remain intact for other visitors.",
        )
        if custom_budget_file is not None and st.button("📥 Import to SQLite Master DB"):
            try:
                if custom_budget_file.name.lower().endswith((".xlsx", ".xls")):
                    up_df = pd.read_excel(custom_budget_file)
                else:
                    up_df = pd.read_csv(custom_budget_file)
                count = import_master_budgets_df(up_df, replace_existing=replace_mode and not IS_PUBLIC_CLOUD)
                st.success(f"Imported {count} Master PO rows into SQLite!")
                st.rerun()
            except Exception as exc:
                st.error(f"Import failed: {exc}")
    with col_u3:
        template_csv = master_df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "⬇️ Download Master PO Template CSV",
            data=template_csv,
            file_name="master_po_budget_template.csv",
            mime="text/csv",
        )
        if st.button("🔄 Reset to Default HK Demo DB"):
            seed_demo_main()
            st.success("Reset to default demo data.")
            st.rerun()

    st.dataframe(master_df, use_container_width=True, hide_index=True)
