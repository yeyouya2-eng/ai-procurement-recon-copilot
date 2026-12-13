<div align="center">

# 🛡️ Enterprise AI Procurement Reconciliation & Compliance Copilot

**LLM Structured Extraction · Deterministic SQL/Python Rules · 3-Quote Bid Comparison · Anti-Splitting Fraud Check · HITL Audit Ledger · Verbatim-Verified SOP RAG**

[![Live Demo](https://img.shields.io/badge/🚀%20Live%20Demo-Open%20Web%20App-00C853?style=for-the-badge)](https://ai-procurement-recon-copilot.onrender.com)
[![Python 3.10](https://img.shields.io/badge/Python-3.10-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Gemini API](https://img.shields.io/badge/Gemini-3.5%20Flash%20Lite-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://ai.google.dev/)
[![SQLite](https://img.shields.io/badge/SQLite-Audit%20%26%20Fraud%20DB-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Blueprints](https://img.shields.io/badge/Blueprints-n8n%20%7C%20Dify-EA4B71?style=for-the-badge)](./workflows)

**🌐 Live Interactive App:** [https://ai-procurement-recon-copilot.onrender.com](https://ai-procurement-recon-copilot.onrender.com)  
<sub>*(Hosted on Render Free Tier — first visit wakes in ~30–50s; supports both live Gemini API and zero-cost Offline Demo Mode.)*</sub>

</div>

---

> **Built for Hong Kong Procurement, Finance Operations & Risk Analytics.**  
> **Core Engineering Principle:** LLMs extract messy supplier PDFs, summarize cited SOP clauses, and draft vendor/CFO memos — **deterministic Python/SQL handles every dollar calculation, split-order fraud scan, and 3-bid comparison**, **programmatic substring checks verify every citation**, and **humans sign off every exception**.

### 📊 25-Case RAG A/B Evaluation (`gemini-3.5-flash-lite` + Programmatic Citation Verifier)

Evaluated on a 25-case benchmark (20 policy questions + 5 domain-adjacent out-of-scope traps such as *Net 30/60 payment credit terms* and *HK$180 taxi reimbursement without PO*).  
- **v1 Lexical Baseline (`BM25 + TF-IDF`)** missed numeric threshold queries (e.g., *"HK$6,800 purchase"* against *"up to HK$10,000"*).  
- **v2 Interval-Aware Retriever** parses `(min, max)` currency intervals generically from any uploaded SOP document at index time—with **zero hardcoded policy phrases**—and enforces programmatic verbatim quote verification against retrieved source chunks:

| Evaluation Metric (25-Case Synthetic SOP Benchmark) | v1 Lexical Baseline | v2 Interval-Aware | Delta |
| :--- | :---: | :---: | :---: |
| **Retrieval Hit@3 (20 In-Scope Cases)** | `95.0%` (19/20) | **`100.0%`** (20/20) | **+5.0 pp** |
| **Verified Clause + Page Citation Accuracy** | `95.0%` (19/20) | **`100.0%`** (20/20) | **+5.0 pp** |
| **In-Scope False Refusal Rate** | `5.0%` | **`0.0%`** | **-5.0 pp** |
| **Domain-Adjacent Out-of-Scope Refusal (5 Traps)** | `100.0%` (5/5) | **`100.0%`** (5/5) | **0.0 pp** |
| **Unverified / Fabricated Citation Rate** | `0.0%` | **`0.0%`** | **0.0 pp** |

<sub>*Scope & Limitations:* Evaluated on a self-authored 25-case test suite over a 5-page synthetic HK procurement SOP. Pure semantic paraphrases sharing neither lexical stems nor numeric bounds remain a boundary of non-embedding retrieval and would benefit from dense vector hybridizing in larger corpora.</sub>

---

## 🌟 4 Core Capabilities

| Tab | Feature | Business & Control Logic |
| :--- | :--- | :--- |
| **1. Quote Recon, HITL & AI Memo** | Gemini `Pydantic` JSON extraction + dual-benchmark SQL rules (`vs_budget_pct` & `vs_hist_price_pct`) + **SOP Clause 2.4 (`>HK$250K` CFO/Tender Gate)** + **7-Day Cross-Order Anti-Splitting Check** (`Clause 5.3`) + line-by-line/bulk HITL + **AI Vendor Rejection / CFO Escalation Memo** | Catches price spikes (`>15%`), missing 8-digit HK BRN, arithmetic mismatches, missing executive countersignatures, and split-order threshold circumvention (`HK$29K + HK$32K > HK$50K`) |
| **2. 3-Quote Bid Comparison** | Multi-vendor competitive bidding engine comparing competing supplier quotes side-by-side against Master PO budgets with Altair grouped charts & **Missing Scope Item** detection | Automatically flags incomplete lowball bids (omitted PO line items) and non-compliant suppliers on simulated HK tender packs (`HK$109.1K` bid spread across 3 competing vendors) |
| **3. Anti-Hallucination SOP Q&A** | Cached clause-aware PDF chunking (`@st.cache_resource`) + generic index-time currency interval extraction + live **v1 vs v2 Toggle** + **programmatic verbatim quote verification** | Blocks unverified citations in code rather than trusting prompt instructions alone; refuses unsupported questions cleanly |
| **4. Executive BI, Audit & A/B Eval Lab** | Live Altair **Executive Risk & Variance Exposure Dashboard** + SQLite Audit Ledger (CSV export) + **Custom ERP Master PO CSV/Excel Uploader** + **25-Case v1 vs v2 Eval Lab** | Demonstrates Maker-Checker governance, audit trail export, and transparent live-LLM vs fallback telemetry |

---

## 🏗️ System Architecture

```mermaid
flowchart LR
    classDef intake fill:#EEF2FF,stroke:#4F46E5,color:#1E1B4B
    classDef ai fill:#EFF6FF,stroke:#2563EB,color:#1E3A8A
    classDef rules fill:#FEF3C7,stroke:#D97706,color:#78350F
    classDef hitl fill:#FEE2E2,stroke:#DC2626,color:#7F1D1D
    classDef ok fill:#DCFCE7,stroke:#16A34A,color:#14532D

    A["📄 Single or Multi-Vendor Quotes<br/>(PDF · CSV · XLSX)"]:::intake --> B["🤖 Gemini JSON Extraction<br/>(Pydantic + Fallback)"]:::ai
    B --> C["⚙️ Deterministic SQL/Python Engine<br/>Budget · Hist Price · 3-Bid · Anti-Splitting"]:::rules
    C -->|"<= 5% Tolerance"| D["✅ PASS / LOW"]:::ok
    C -->|"> 5% / Missing Scope / Split Fraud"| E["🛑 Line-by-Line & Bulk HITL<br/>+ Grounded Vendor/CFO Memo"]:::hitl
    D --> F["🗄️ SQLite Audit Ledger<br/>& Executive BI Dashboard"]:::ok
    E --> F

    G["📘 Any Enterprise SOP PDF"]:::intake --> H["🔎 v2 Lexical + Interval-Rule RAG<br/>(BM25 + TF-IDF + Parsed $ Bounds)"]:::rules
    H -->|"Low Coverage"| I["🛡️ Pre-LLM Refusal"]:::hitl
    H -->|"Candidate Chunks"| J["📌 Gemini + Verbatim Substring Verifier<br/>(Blocks Unverified Citations)"]:::ai
```

---

## 🖼️ Live 4-Tab Interface Walkthrough

### 1. Single-Quote Extraction, Variance & Anti-Splitting Audit (Tab 1)
![Tab 1 Quote Reconciliation](assets/01_tab1_quote_recon.jpg)

### 2. Multi-Vendor 3-Quote Competitive Bid Comparison (Tab 2)
![Tab 2 3-Quote Bid Comparison](assets/02_tab2_3bid_comparison.jpg)

### 3. Citation-Enforced Anti-Hallucination SOP Q&A (Tab 3)
![Tab 3 SOP Compliance Q&A](assets/03_tab3_sop_rag_qa.jpg)

### 4. Executive BI Risk Dashboard & 25-Case A/B Eval Lab (Tab 4)
![Tab 4 Executive BI Dashboard](assets/04_tab4_executive_bi.jpg)

---

## 🚀 Quick Start, Deployment Notes & Workflow Blueprints

<details>
<summary><b>💻 Run Locally (60 Seconds)</b></summary>

```bash
python -m venv .venv
.venv\Scripts\activate            # PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt   # Pinned tested versions
copy .env.example .env            # Optional: set GEMINI_API_KEY (works offline in demo mode too)
python scripts/seed_demo_data.py  # Seeds SQLite DB with relative timestamps & sample HK docs
python scripts/verify_e2e.py      # Runs 10 automated regression checks
python scripts/run_eval.py        # Runs 25-case v1 vs v2 A/B RAG benchmark
streamlit run app.py
```

</details>

<details>
<summary><b>⚠️ Known Demo Deployment Constraints (Production Readiness Notes)</b></summary>

- **Ephemeral Container Storage:** On Render Free Tier, local SQLite (`data/procurement.db`) is shared across demo visitors and resets when the container restarts. Production deployments replace SQLite with managed PostgreSQL + row-level RBAC authentication.
- **Free-Tier Cold Start:** Render free instances sleep after 15 minutes of inactivity (~30–50s wake-up on first request). SOP indexing is cached in memory via `@st.cache_resource` for fast subsequent interactions.
- **Low-Code Reference Blueprints (`workflows/`):** `n8n_recon_workflow.json` and `dify_sop_rag.yml` are provided as architectural reference blueprints illustrating how the Python pipeline maps onto low-code orchestration nodes.

</details>

---

<div align="center">
<sub>Built by <b>Yongyi YE</b> · MSc Data Analytics & Business Economics (Distinction), HKBU · Microsoft PL-300 Certified</sub>
</div>
