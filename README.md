<div align="center">

# 🛡️ Enterprise AI Quote Reconciliation & Compliance Copilot

**LLM Structured Extraction · Deterministic SQL/Python Reconciliation · Human-in-the-Loop Audit Trail · Anti-Hallucination SOP RAG**

[![Live Demo](https://img.shields.io/badge/🚀%20Live%20Demo-Open%20Web%20App-00C853?style=for-the-badge)](https://ai-procurement-recon-copilot.onrender.com)
[![Streamlit](https://img.shields.io/badge/Streamlit-Web%20App-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](https://ai-procurement-recon-copilot.onrender.com)
[![Python 3.10](https://img.shields.io/badge/Python-3.10-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Gemini API](https://img.shields.io/badge/Gemini-3.5%20Flash%20Lite-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://ai.google.dev/)
[![SQLite](https://img.shields.io/badge/SQLite-Audit%20Ledger-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![n8n & Dify](https://img.shields.io/badge/Workflows-n8n%20%7C%20Dify-EA4B71?style=for-the-badge)](./workflows)

**🌐 Live Interactive App:** [https://ai-procurement-recon-copilot.onrender.com](https://ai-procurement-recon-copilot.onrender.com)  
<sub>*(Hosted on Render Free Tier — first load may take ~30–50s to wake up from idle; works both with live Gemini API and offline Demo mode.)*</sub>

</div>

---

> **Built for Hong Kong Procurement, Finance Operations & Risk Analytics.**  
> **Core Principle:** LLMs extract unstructured documents and explain policy clauses — **deterministic Python/SQL handles every dollar calculation**, and **humans sign off every flagged exception**.

### 📊 Verified Benchmark Scorecard (18-Case Automated RAG Eval on `gemini-3.5-flash-lite`)

| Metric | Result | Scope |
| :--- | :---: | :--- |
| **Retrieval Hit@3** | **93.3%** | 14 / 15 in-scope compliance clauses retrieved in Top 3 |
| **Exact Clause + Page Citation** | **93.3%** | Exact `Clause X.Y` + PDF page number verified |
| **Out-of-Scope Refusal Rate** | **100.0%** | 3 / 3 adversarial trap questions safely refused |
| **Fabricated Policy Answers** | **0.0%** | Missed range query (`HK$35,000`) refused safely instead of hallucinating |

---

## 🖼️ Live Interface Walkthrough

### 1. Automated Extraction & Dual-Benchmark Reconciliation (Module A)
Uploads vendor quotations/invoices (**PDF, CSV, XLSX**), parses fields into `Pydantic` JSON via Gemini, and reconciles line-by-line against **Master PO Budgets** and **Historical Unit Prices** with live configurable company thresholds.

![Reconciliation Dashboard](assets/01_recon_dashboard.jpg)

---

### 2. Line-by-Line & Bulk Human-in-the-Loop Sign-off
Blocks auto-approval on `MEDIUM`/`HIGH` risks. Reviewers apply **Smart Defaults / Bulk Actions** or override **every individual line item** (`APPROVED` / `REJECTED` / `ESCALATED` + rationale) and pull exact SOP remediation clauses with one click.

![HITL Line-by-Line Approval](assets/02_hitl_line_approval.jpg)

---

### 3. SQLite Audit Ledger, Custom Master PO Upload & Live RAG Eval
Persists immutable line-level review logs (CSV exportable for 7-year compliance audits), supports uploading any company's own ERP **Master PO / Historical Price CSV**, and runs the **18-case RAG evaluation suite** live in-app.

![Audit Trail and RAG Evaluation](assets/03_audit_and_eval.jpg)

---

## 🏗️ System Architecture

```mermaid
flowchart LR
    classDef intake fill:#EEF2FF,stroke:#4F46E5,color:#1E1B4B
    classDef ai fill:#EFF6FF,stroke:#2563EB,color:#1E3A8A
    classDef rules fill:#FEF3C7,stroke:#D97706,color:#78350F
    classDef hitl fill:#FEE2E2,stroke:#DC2626,color:#7F1D1D
    classDef ok fill:#DCFCE7,stroke:#16A34A,color:#14532D

    A["📄 Vendor Quote / Invoice<br/>(PDF · CSV · XLSX)"]:::intake --> B["🤖 Gemini JSON Extraction<br/>(Pydantic Schema)"]:::ai
    B --> C["⚙️ Python + SQLite Rules<br/>vs PO Budget & Hist Price"]:::rules
    C -->|"<= 5% Tolerance"| D["✅ PASS / LOW"]:::ok
    C -->|"> 5% or Missing BRN / Approval"| E["🛑 HITL Line-by-Line Gate<br/>(Approve · Reject · Escalate)"]:::hitl
    D --> F["🗄️ SQLite Audit Ledger<br/>(+ CSV Export)"]:::ok
    E --> F

    G["📘 Enterprise SOP PDF"]:::intake --> H["🔎 Hybrid RAG<br/>(BM25 + TF-IDF)"]:::rules
    H -->|"Low Coverage"| I["🛡️ Guardrail Refusal"]:::hitl
    H -->|"Grounded Match"| J["📌 Verbatim Clause & Page<br/>Answer"]:::ai
```

---

## ⚡ Why This Architecture Works in Real Enterprises

| Component | What It Does | Why It Matters |
| :--- | :--- | :--- |
| **LLM Extraction (`src/llm_client.py`)** | Parses messy supplier PDFs into strict JSON (`Pydantic`) with offline fallback | Handles layout variety without brittle regex; zero crash if API spikes |
| **Deterministic Engine (`src/recon_engine.py`)** | Checks HK 8-digit BRN, >HK$50k pre-approval, line arithmetic, unmatched PO codes, `vs_budget_pct` & `vs_hist_price_pct` | **Zero LLM arithmetic hallucination**; company thresholds editable live in UI |
| **HITL Audit Trail (`src/audit_repo.py`)** | Line-by-line & bulk sign-off persisted to SQLite + CSV export | Enforces **Maker-Checker** governance & 7-year HK audit trail |
| **Anti-Hallucination RAG (`src/rag_engine.py`)** | Clause-aware PDF chunking + Hybrid BM25/TF-IDF + coverage refusal guardrail | Lightweight (<50 MB, Streamlit Cloud friendly) & exact on numeric thresholds |
| **Low-Code Exports (`workflows/`)** | Ready-to-import `n8n` JSON & `Dify` YAML blueprints | Mirrors the Python pipeline for no-code/low-code AI Operations teams |

---

## 🚀 Quick Start & Deployment

<details>
<summary><b>💻 Run Locally (60 Seconds)</b></summary>

```bash
# 1. Create virtual environment & install lightweight dependencies
python -m venv .venv
.venv\Scripts\activate            # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Configure API key (optional — works offline in 'demo' mode too)
copy .env.example .env            # Add GEMINI_API_KEY or DEEPSEEK_API_KEY

# 3. Seed demo SQLite DB & sample HK documents
python scripts/seed_demo_data.py

# 4. Run 18-case automated RAG evaluation
python scripts/run_eval.py

# 5. Launch Streamlit web app
streamlit run app.py
```

</details>

<details>
<summary><b>☁️ Free Public Deployment (Streamlit Community Cloud)</b></summary>

1. Open [share.streamlit.io](https://share.streamlit.io) → **New app** → select `yeyouya2-eng/ai-procurement-recon-copilot` (`main` / `app.py`).
2. Add Secrets under **Advanced settings**:
   ```toml
   LLM_PROVIDER = "gemini"
   GEMINI_API_KEY = "your_key_here"
   GEMINI_MODEL = "gemini-3.5-flash-lite"
   ```
3. Click **Deploy** — live interactive URL ready in ~1 minute.

</details>

<details>
<summary><b>📁 Repository Structure</b></summary>

```text
ai-procurement-recon-copilot/
├── app.py                        # Streamlit 3-tab interactive web app
├── assets/                       # Real UI walkthrough screenshots
├── src/
│   ├── config.py                 # .env & Streamlit Secrets loader
│   ├── models.py                 # Pydantic schemas for Quotes, Findings & Citations
│   ├── doc_parser.py             # pdfplumber & CSV/Excel parsers + deterministic fallback
│   ├── llm_client.py             # Gemini / DeepSeek / OpenAI adapter + retry & refusal guardrails
│   ├── recon_engine.py           # Deterministic SQL + Python reconciliation & configurable rules
│   ├── audit_repo.py             # SQLite Master PO uploader & HITL audit log repository
│   └── rag_engine.py             # Clause-aware chunking + Hybrid BM25/TF-IDF retriever
├── scripts/
│   ├── seed_demo_data.py         # Generates SQLite DB, sample quotes (PDF/CSV) & 5-page SOP PDF
│   ├── run_eval.py               # 18-case automated RAG evaluation benchmark
│   └── verify_e2e.py             # End-to-end automated regression smoke tests
└── workflows/
    ├── n8n_recon_workflow.json   # Importable n8n automation workflow
    └── dify_sop_rag.yml          # Dify citation-enforced RAG workflow DSL
```

</details>

---

<div align="center">
<sub>Built by <b>Yongyi YE</b> · MSc Data Analytics & Business Economics (Distinction), HKBU · Microsoft PL-300 Certified</sub>
</div>
