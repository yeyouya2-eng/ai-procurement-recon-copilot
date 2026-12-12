# Enterprise AI Quote Reconciliation & Compliance Copilot

[![Streamlit App](https://img.shields.io/badge/Demo-Streamlit%20Ready-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/cloud)
[![Python 3.10](https://img.shields.io/badge/Python-3.10-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![SQLite](https://img.shields.io/badge/Database-SQLite-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)

An enterprise-grade **AI Business Analysis, Procurement Operations & Financial Control** copilot designed for Hong Kong commercial, engineering, and financial operations workflows. It combines **LLM structured document extraction** with **deterministic Python/SQL reconciliation rules**, a **Human-in-the-Loop (HITL) audit ledger**, and a **citation-enforced anti-hallucination SOP RAG assistant** with automated evaluation.

---

## Why This Architecture?

In real financial and procurement reconciliation, **LLMs must never perform arithmetic or silently auto-approve exceptions**. This system separates responsibilities cleanly:

```mermaid
flowchart LR
    A["Vendor Quote / Invoice (PDF / CSV / XLSX)"] --> B["pdfplumber / Pandas Parser"]
    B --> C["LLM Structured JSON Extraction (Gemini / DeepSeek / Fallback)"]
    C --> D["Deterministic Python + SQL Rules vs SQLite Master PO"]
    D -->|"PASS / LOW (<=5%)"| E["Eligible for Confirmation"]
    D -->|"MEDIUM (5%-15%) / HIGH (>15% or Missing BRN/Approval)"| F["HITL Exception Gate (Approve / Reject / Escalate)"]
    E --> G["SQLite Audit Trail (audit_logs + CSV Export)"]
    F --> G

    H["Enterprise Procurement SOP PDF"] --> I["Clause-Aware Chunker (Page + Clause ID)"]
    I --> J["Hybrid Retriever (BM25 + TF-IDF)"]
    J -->|"Score < Threshold"| K["Explicit Guardrail Refusal"]
    J -->|"Score >= Threshold"| L["Grounded LLM Answer + Verbatim Page Citations"]
```

---

## Core Modules

### Module A: Structured Extraction + Deterministic Reconciliation + HITL
- **Multi-format Intake**: Supports vendor quotation/invoice PDFs (`pdfplumber` text + table parsing) and CSV/Excel sheets (`pandas` + `openpyxl`).
- **Schema-Validated Extraction**: Extracts `document_id`, `vendor_name`, `vendor_brn`, `po_number`, `approval_ref`, and `line_items` into strict `Pydantic` contracts (`src/models.py`) via Gemini (`gemini-3.5-flash-lite`), DeepSeek, OpenAI-compatible APIs, or offline deterministic fallback.
- **Company-Configurable Rules & Custom Master DB**:
  - Sidebar thresholds (`BRN Mandatory Above`, `Pre-Approval Ref Above`, `Auto-Pass Tolerance <= %`, `High-Risk Escalation > %`) adapt to any enterprise procurement policy live.
  - Supports uploading any company's own ERP Master PO / Historical Price CSV or Excel file directly into SQLite (`master_po_budgets`), alongside 3 pre-seeded Hong Kong demo POs.
- **Deterministic SQL/Python Rule Engine (`src/recon_engine.py`)**:
  - Checks HK BRN presence, Finance Controller Pre-Approval Ref, line arithmetic (`qty * unit_price == line_total`), unmatched PO item codes, and dual variance benchmarks (`vs_budget_pct` and `vs_hist_price_pct`).
  - One-click **Module A -> Module B RAG Linkage** pulls exact triggered SOP clauses and remediation guidance for flagged exceptions.
- **Line-by-Line & Bulk Human-in-the-Loop Audit Trail (`src/audit_repo.py`)**: Reviewers can override each line item individually (`APPROVED` / `REJECTED` / `ESCALATED` + per-line note) or apply bulk presets (`Smart Default`, `Approve/Reject/Escalate All`), persisting full line-level decisions to SQLite `audit_logs` with CSV export.

### Module B: Anti-Hallucination Enterprise SOP RAG + Automated Evaluation
- **Clause-Aware Indexing (`src/rag_engine.py`)**: Automatically splits uploaded SOP PDFs/TXT/MD into clause-level chunks preserving exact `doc_name`, `page_number`, and `clause_id`.
- **Hybrid Retrieval (`BM25` + `TF-IDF` Cosine)**: Lightweight (<50MB memory footprint, ideal for Streamlit Cloud) and strong on exact numeric thresholds (`HK$50,000`, `15%`, `BRN`) plus semantic phrasing.
- **Mandatory Citation & Refusal Guardrail**: Enforces verbatim excerpts + page/clause numbers, and explicitly refuses out-of-scope queries before LLM generation when lexical/semantic confidence fails coverage thresholds.
- **Verified Benchmark Results (`scripts/run_eval.py` — 18 Test Cases on `gemini-3.5-flash-lite`)**:
  - **Retrieval Hit@3 (15 in-scope cases)**: `93.3%` (14/15)
  - **Exact Clause + Page Citation Accuracy**: `93.3%` (14/15)
  - **Out-of-Scope Refusal Accuracy (3 trap cases)**: `100.0%` (3/3 — zero fabricated policy answers)
  - *Error Analysis*: The single missed in-scope case (`EVAL-04`: `HK$35,000` range query against `HK$10,001–50,000`) was safely refused rather than hallucinated, highlighting numeric-range query expansion as a clear v2 enhancement.

### Low-Code Orchestration Exports (`workflows/`)
- `workflows/n8n_recon_workflow.json`: Importable n8n workflow mirroring the webhook -> PDF extract -> Gemini JSON -> deterministic compliance rule gate -> HITL email escalation pipeline.
- `workflows/dify_sop_rag.yml`: Dify workflow DSL demonstrating hybrid retrieval + confidence branch + refusal template.

---

## Quick Start (Local)

```bash
# 1. Create and activate Python 3.10 virtual environment
python -m venv .venv
.venv\Scripts\activate  # Windows PowerShell: .\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure API key (optional; app also works in Offline Demo Mode)
copy .env.example .env
# Edit .env and set GEMINI_API_KEY or DEEPSEEK_API_KEY

# 4. Seed SQLite master PO DB, sample quotes (PDF/CSV), and SOP PDF
python scripts/seed_demo_data.py

# 5. Run automated RAG evaluation
python scripts/run_eval.py

# 6. Launch Streamlit UI
streamlit run app.py
```

---

## Free Public Deployment (Streamlit Community Cloud)

1. Push this repository to GitHub (ensure `.env` is excluded via `.gitignore`).
2. Go to [share.streamlit.io](https://share.streamlit.io), select your repo, and set Main file path to `app.py`.
3. Under **App Settings -> Secrets**, paste:
   ```toml
   LLM_PROVIDER = "gemini"
   GEMINI_API_KEY = "your_key_here"
   GEMINI_MODEL = "gemini-3.5-flash-lite"
   ```
4. Deploy — your live interactive URL will be ready in ~1 minute.
