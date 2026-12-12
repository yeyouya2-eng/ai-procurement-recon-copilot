"""Streamlit web application for Enterprise AI Quote Reconciliation & Anti-Hallucination SOP Copilot."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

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
from src.rag_engine import HybridSopRag
from src.recon_engine import RECON_SQL_QUERY, ReconRules, fetch_master_po_rows, reconcile_quote
from scripts.run_eval import run_evaluation
from scripts.seed_demo_data import main as seed_demo_main

st.set_page_config(
    page_title="HK AI Procurement & Compliance Copilot",
    page_icon="🛡️",
    layout="wide",
)

if not DB_PATH.exists():
    seed_demo_main()


def _severity_badge(sev: str) -> str:
    colors = {
        "HIGH": "🔴 HIGH",
        "MEDIUM": "🟠 MEDIUM",
        "LOW": "🟡 LOW",
        "PASS": "🟢 PASS",
    }
    return colors.get(sev, sev)


# --- Sidebar Configuration ---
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
        active_rules = ReconRules(
            brn_threshold_hkd=float(brn_thresh),
            approval_threshold_hkd=float(appr_thresh),
            low_tol_pct=float(low_tol),
            high_tol_pct=float(max(high_tol, low_tol + 1.0)),
        )

    st.divider()
    st.markdown(
        "**Architecture Highlights**\n"
        "- **Module A**: LLM JSON extraction + deterministic Python/SQL reconciliation + Human-in-the-Loop audit trail\n"
        "- **Module B**: Clause-aware Hybrid RAG (BM25 + TF-IDF) with mandatory page citations & refusal guardrail\n"
        "- **Low-Code Export**: Ready-to-import `n8n` & `Dify` workflow files in `workflows/`"
    )

st.title("🛡️ Enterprise AI Quote Reconciliation & Compliance Copilot")
st.caption(
    "Hong Kong Procurement & Finance Operations Prototype | "
    "Structured Extraction -> Deterministic SQL/Python Rules -> Human-in-the-Loop Audit + Citation-Enforced SOP RAG"
)

tab_recon, tab_rag, tab_audit = st.tabs(
    [
        "📊 Module A: Quote Reconciliation & HITL",
        "📚 Module B: Anti-Hallucination SOP Q&A",
        "🧾 Audit Trail, Master DB & RAG Eval",
    ]
)

# ==============================================================================
# TAB 1: MODULE A - RECONCILIATION + HUMAN-IN-THE-LOOP
# ==============================================================================
with tab_recon:
    st.subheader("1. Upload Vendor Quotation / Invoice (PDF, CSV, XLSX) or Load HK Sample")
    col_up, col_sample = st.columns([2, 1])

    with col_up:
        uploaded_quote = st.file_uploader(
            "Upload Quotation / Invoice",
            type=["pdf", "csv", "xlsx", "xls"],
            key="quote_uploader",
        )
    with col_sample:
        sample_choice = st.selectbox(
            "Or select built-in sample case",
            options=[
                "None",
                "sample_quote_anomaly_PO1001.pdf (High Risk: +24.5% spike, missing BRN & approval)",
                "sample_quote_batch_PO1003.csv (Medium/High: Arithmetic error +7.8% price)",
                "sample_quote_pass_PO1002.pdf (Clean Pass)",
            ],
        )

    run_recon_btn = st.button("🚀 Run Extraction & Reconciliation", type="primary")

    if run_recon_btn:
        file_bytes: bytes | None = None
        filename: str = ""

        if uploaded_quote is not None:
            file_bytes = uploaded_quote.getvalue()
            filename = uploaded_quote.name
        elif sample_choice != "None":
            sample_fname = sample_choice.split(" ")[0]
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

    if "last_summary" in st.session_state:
        extracted = st.session_state["last_extracted"]
        summary = st.session_state["last_summary"]
        warn_msg = st.session_state.get("last_warn")

        if warn_msg:
            st.warning(warn_msg)

        # KPI Metrics Row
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

        # Structured Extraction & Master SQL Transparency
        with st.expander("🔍 Inspect Extracted Structured Fields & Master PO SQL Query", expanded=False):
            c_left, c_right = st.columns(2)
            with c_left:
                st.markdown("**Extracted JSON Payload**")
                st.json(extracted.model_dump())
            with c_right:
                st.markdown("**Deterministic SQL Master Lookup**")
                st.code(RECON_SQL_QUERY.strip(), language="sql")
                master_rows = fetch_master_po_rows(summary.po_number)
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
        st.dataframe(findings_df[display_cols], use_container_width=True, hide_index=True)

        # Direct Module A -> Module B RAG linkage for flagged anomalies
        flagged_items = [f for f in summary.findings if f.severity in {"HIGH", "MEDIUM"}]
        if flagged_items:
            if st.button("📖 Lookup SOP Handling Policy for Flagged Exceptions (via RAG)"):
                rag_linked = HybridSopRag()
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

            if "linked_sop_ans" in st.session_state:
                lans = st.session_state["linked_sop_ans"]
                if lans.refused:
                    st.warning(f"**SOP Remediation Guidance (`{lans.provider_used}`)**\n\n{lans.answer}")
                else:
                    st.info(f"**SOP Remediation Guidance (`{lans.provider_used}`)**\n\n{lans.answer}")
                for cit in lans.citations:
                    st.caption(f"📌 {cit.clause_id} (Page {cit.page_number}, `{cit.doc_name}`): \"{cit.quote}\"")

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
            # Smart default by severity
            if sev in {"PASS", "LOW"}:
                return "APPROVED"
            if sev == "MEDIUM":
                return "ESCALATED"
            return "REJECTED"

        bulk_preset = st.radio(
            "Quick Preset / Bulk Action (you can still override any individual row below)",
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
                "line_note": st.column_config.TextColumn(
                    "Per-Line Rationale (Optional)",
                    width="medium",
                ),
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
            st.success(
                f"Audit log persisted! Log ID: `{log_id}` | Overall Outcome: `{overall_decision}` (check Tab 3)."
            )


# ==============================================================================
# TAB 2: MODULE B - ANTI-HALLUCINATION SOP COMPLIANCE Q&A
# ==============================================================================
with tab_rag:
    st.subheader("Enterprise Procurement & Finance Compliance Assistant (Citation-Enforced)")

    sop_upload = st.file_uploader(
        "Optional: Upload custom SOP PDF/TXT/MD (defaults to built-in HK Procurement SOP 2026)",
        type=["pdf", "txt", "md"],
        key="sop_uploader",
    )

    temp_paths: list[Path] = []
    if sop_upload is not None:
        tmp_dir = Path(tempfile.mkdtemp())
        tmp_file = tmp_dir / sop_upload.name
        tmp_file.write_bytes(sop_upload.getvalue())
        temp_paths = [tmp_file]
        rag_engine = HybridSopRag(sop_paths=temp_paths)
        st.caption(f"Loaded custom SOP: `{sop_upload.name}` ({len(rag_engine.chunks)} indexed clauses).")
    else:
        rag_engine = HybridSopRag()
        st.caption(
            f"Loaded built-in SOP: `HK_Procurement_Compliance_SOP_2026.pdf` "
            f"({len(rag_engine.chunks)} indexed clauses across 5 pages)."
        )

    preset_q = st.selectbox(
        "Quick Demo Questions (including an out-of-scope refusal test)",
        options=[
            "Custom question...",
            "What happens if a quotation exceeds HK$50,000 without an Approval Ref or BRN?",
            "How are unit price spikes over 15% and unmatched PO item codes handled?",
            "Can we split an HK$80,000 order into two smaller quotes to skip Finance Controller approval?",
            "[Out-of-Scope Test] What is the company policy for maternity leave and office Wi-Fi?",
        ],
    )

    default_q = "" if preset_q == "Custom question..." else preset_q.replace("[Out-of-Scope Test] ", "")
    user_q = st.text_input("Ask a Compliance / SOP Question", value=default_q)
    ask_btn = st.button("🔎 Search SOP & Generate Grounded Answer", type="primary")

    if ask_btn and user_q.strip():
        with st.spinner("Retrieving SOP clauses & verifying citations..."):
            ans, retrieved = rag_engine.ask(user_q.strip(), llm_client=llm_client, top_k=3)

        if ans.refused:
            st.warning(f"🛡️ **Guardrail Refusal Triggered** (`{ans.provider_used}`)\n\n{ans.answer}")
        else:
            st.success(f"✅ **Grounded Policy Answer** (`{ans.provider_used}`)")
            st.markdown(ans.answer)

        if ans.citations:
            st.markdown("#### 📌 Mandatory Verbatim Citations")
            for idx, cit in enumerate(ans.citations, start=1):
                st.info(
                    f"**Citation {idx} — {cit.clause_id} | Page {cit.page_number}** (`{cit.doc_name}`)\n\n"
                    f"> \"{cit.quote}\""
                )

        with st.expander("Inspect Hybrid Retrieval Scores (BM25 + TF-IDF)", expanded=False):
            if retrieved:
                st.dataframe(
                    pd.DataFrame(retrieved)[["clause_id", "page_number", "score", "bm25_sat", "tfidf_cos", "text"]],
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.write("No matching chunks above minimum similarity floor.")


# ==============================================================================
# TAB 3: AUDIT TRAIL, MASTER PO DB & AUTOMATED EVAL
# ==============================================================================
with tab_audit:
    col_a, col_b = st.columns([3, 2])

    with col_a:
        st.subheader("🧾 Human-in-the-Loop Audit Ledger (SQLite)")
        audit_df = load_audit_logs_df()
        st.dataframe(audit_df, use_container_width=True, hide_index=True)
        csv_bytes = audit_df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="⬇️ Export Audit Trail CSV",
            data=csv_bytes,
            file_name="procurement_audit_logs.csv",
            mime="text/csv",
        )

    with col_b:
        st.subheader("🧪 Automated RAG Evaluation (18 Test Cases)")
        st.caption("Measures Retrieval Hit@3, Page+Clause Citation Accuracy, Out-of-Scope Refusal, and Hallucination Rate.")
        if st.button("▶️ Run 18-Case RAG Eval Suite"):
            with st.spinner("Running automated evaluation..."):
                eval_report = run_evaluation(provider_override=config.provider)
            st.session_state["eval_report"] = eval_report

        if "eval_report" in st.session_state:
            rep = st.session_state["eval_report"]
            e1, e2 = st.columns(2)
            e1.metric("Retrieval Hit@3", f"{rep['retrieval_hit_at_3_pct']}%")
            e2.metric("Citation Clause+Page Acc", f"{rep['citation_clause_page_accuracy_pct']}%")
            e3, e4 = st.columns(2)
            e3.metric("Out-of-Scope Refusal Acc", f"{rep['out_of_scope_refusal_accuracy_pct']}%")
            e4.metric("Hallucination Rate", f"{rep['hallucination_rate_pct']}%")
            with st.expander("Detailed Case-by-Case Eval Results"):
                st.dataframe(pd.DataFrame(rep["details"]), use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("🗄️ Master PO & Historical Price Ledger (`master_po_budgets`)")
    st.caption(
        "Pre-seeded with 3 HK demo POs for instant walkthrough, and supports uploading any company's own ERP Master PO / Historical Price table (CSV or Excel)."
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
        replace_mode = st.checkbox("Replace existing rows", value=False)
        if custom_budget_file is not None and st.button("📥 Import to SQLite Master DB"):
            try:
                if custom_budget_file.name.lower().endswith((".xlsx", ".xls")):
                    up_df = pd.read_excel(custom_budget_file)
                else:
                    up_df = pd.read_csv(custom_budget_file)
                count = import_master_budgets_df(up_df, replace_existing=replace_mode)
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
