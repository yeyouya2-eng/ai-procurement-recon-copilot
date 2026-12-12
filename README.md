<div align="center">

# 🛡️ Enterprise AI Procurement Reconciliation & Compliance Copilot

**LLM Structured Extraction · Deterministic SQL/Python Rules · 3-Quote Bid Comparison · Anti-Splitting Fraud Detection · HITL Audit Ledger · Evaluated v1→v2 SOP RAG**

[![Live Demo](https://img.shields.io/badge/🚀%20Live%20Demo-Open%20Web%20App-00C853?style=for-the-badge)](https://ai-procurement-recon-copilot.onrender.com)
[![Python 3.10](https://img.shields.io/badge/Python-3.10-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Gemini API](https://img.shields.io/badge/Gemini-3.5%20Flash%20Lite-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://ai.google.dev/)
[![SQLite](https://img.shields.io/badge/SQLite-Audit%20%26%20Fraud%20DB-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![n8n & Dify](https://img.shields.io/badge/Workflows-n8n%20%7C%20Dify-EA4B71?style=for-the-badge)](./workflows)

**🌐 Live Interactive App:** [https://ai-procurement-recon-copilot.onrender.com](https://ai-procurement-recon-copilot.onrender.com)  
<sub>*(Hosted on Render Free Tier — first visit wakes in ~30–50s; supports both live Gemini API and zero-cost Offline Demo Mode.)*</sub>

</div>

---

> **Built for Hong Kong Procurement, Finance Operations & Risk Analytics.**  
> **Core Engineering Principle:** LLMs extract messy supplier PDFs, explain cited SOP clauses, and draft vendor/CFO memos — **deterministic Python/SQL handles every dollar calculation, split-order fraud scan, and 3-bid comparison**, and **humans sign off every exception**.

### 📊 Verified 25-Case A/B Evaluation Benchmark (`gemini-3.5-flash-lite`)

Through error analysis on **v1 Baseline** retrieval, numeric procurement tier queries (e.g., *"HK$35,000 purchase"* matching *"HK$10,001 to HK$50,000"*) suffered a lexical blind spot (`90.0%` Hit@3). Introducing **v2 Numeric-Tier & Domain Synonym Query Enrichment** eliminated false refusals while preserving `0.0%` hallucination:

| Evaluation Metric (20 In-Scope + 5 Out-of-Scope Traps) | v1 Baseline | v2 Enriched | Delta |
| :--- | :---: | :---: | :---: |
| **Retrieval Hit@3** | `90.0%` (18/20) | **`100.0%`** (20/20) | **+10.0 pp** |
| **Exact Clause + Page Citation Accuracy** | `90.0%` (18/20) | **`100.0%`** (20/20) | **+10.0 pp** |
| **In-Scope False Refusal Rate** | `10.0%` | **`0.0%`** | **-10.0 pp** |
| **Out-of-Scope Refusal Accuracy** | `100.0%` (5/5) | **`100.0%`** (5/5) | **0.0 pp** |
| **Hallucination / Fabricated Policy Rate** | `0.0%` | **`0.0%`** | **0.0 pp** |

---

## 🌟 4 Flagship Capabilities

| Tab | Feature | Business Value |
| :--- | :--- | :--- |
| **1. Quote Recon, HITL & AI Memo** | Gemini `Pydantic` JSON extraction + dual-benchmark SQL rules (`vs_budget_pct` & `vs_hist_price_pct`) + **Cross-Order Anti-Splitting Fraud Check** (`SOP Clause 5.3`) + line-by-line/bulk HITL + **1-click Vendor Rejection Email / CFO Escalation Brief** | Catches HK$101.9K overruns, missing HK BRN, arithmetic mismatches, and split-order threshold circumvention (`HK$29K + HK$32K > HK$50K`), turning findings directly into ready-to-send corporate emails |
| **2. 3-Quote Bid Comparison** | Multi-vendor competitive bidding engine comparing competing supplier quotes side-by-side against Master PO budgets with Altair grouped charts & **Missing Scope Item** detection | Flags incomplete lowball bids and non-compliant suppliers automatically; identifies the optimal compliant bidder (**HK$109,100 saved** vs highest tender on `PO-2026-1001`) |
| **3. Anti-Hallucination SOP Q&A** | Clause-aware PDF chunking + Hybrid `BM25 + TF-IDF` + live **v1 vs v2 Retriever Toggle** + mandatory verbatim page citations & coverage refusal guardrail | Lets reviewers verify complex clauses live without flipping 50-page SOPs; refuses unsupported questions before LLM generation |
| **4. Executive BI, Audit & A/B Eval Lab** | Live Altair **Executive Risk & Cost Avoidance Dashboard** + SQLite Audit Ledger (CSV export) + **Custom ERP Master PO CSV/Excel Uploader** + **25-Case v1 vs v2 Eval Lab** | Demonstrates Maker-Checker governance, 7-year HK audit traceability, and verifiable AI iteration ROI |

---

## 🖼️ Interface Walkthrough

![Reconciliation Dashboard](assets/01_recon_dashboard.jpg)
![HITL Line-by-Line Approval](assets/02_hitl_line_approval.jpg)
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

    A["📄 Single or Multi-Vendor Quotes<br/>(PDF · CSV · XLSX)"]:::intake --> B["🤖 Gemini JSON Extraction<br/>(Pydantic + Fallback)"]:::ai
    B --> C["⚙️ Deterministic SQL/Python Engine<br/>Budget · Hist Price · 3-Bid · Anti-Splitting"]:::rules
    C -->|"<= 5% Tolerance"| D["✅ PASS / LOW"]:::ok
    C -->|"> 5% / Missing Scope / Split Fraud"| E["🛑 Line-by-Line & Bulk HITL<br/>+ AI Vendor/CFO Email Drafter"]:::hitl
    D --> F["🗄️ SQLite Audit Ledger<br/>& Executive BI Dashboard"]:::ok
    E --> F

    G["📘 Enterprise SOP PDF"]:::intake --> H["🔎 v2 Enriched Hybrid RAG<br/>(Numeric Tiers + BM25 + TF-IDF)"]:::rules
    H -->|"Low Coverage"| I["🛡️ Guardrail Refusal"]:::hitl
    H -->|"Grounded Match"| J["📌 Verbatim Clause & Page<br/>(100% Hit@3 on 25-Case Eval)"]:::ai
```

---

## 🚀 Quick Start, Deployment & Low-Code Blueprints

<details>
<summary><b>💻 Run Locally (60 Seconds)</b></summary>

```bash
python -m venv .venv
.venv\Scripts\activate            # PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env            # Optional: set GEMINI_API_KEY (works offline in demo mode too)
python scripts/seed_demo_data.py  # Seeds SQLite DB, 3-bid pack, split-fraud sample & SOP PDF
python scripts/verify_e2e.py      # Runs 8 automated regression checks
python scripts/run_eval.py        # Runs 25-case v1 vs v2 A/B RAG benchmark
streamlit run app.py
```

</details>

<details>
<summary><b>🔌 Low-Code Automation Blueprints (n8n & Dify)</b></summary>

- [`workflows/n8n_recon_workflow.json`](./workflows/n8n_recon_workflow.json): Importable n8n workflow (Webhook -> PDF Extract -> Gemini JSON -> Deterministic Rules -> HITL Email Escalation).
- [`workflows/dify_sop_rag.yml`](./workflows/dify_sop_rag.yml): Dify RAG workflow DSL with retrieval score branch and explicit refusal template.

</details>

<details>
<summary><b>📁 Repository Structure</b></summary>

```text
ai-procurement-recon-copilot/
├── app.py                        # 4-Tab Streamlit interactive app + Altair BI & A/B Eval UI
├── Dockerfile                    # Universal container for Render / cloud deployment
├── assets/                       # UI walkthrough screenshots
├── data/
│   ├── procurement.db            # SQLite (master_po_budgets + audit_logs)
│   ├── eval_dataset.json         # 25-case RAG benchmark (20 in-scope + 5 refusal traps)
│   ├── eval_ab_report.json       # Verified live-Gemini v1 vs v2 A/B benchmark snapshot
│   └── samples/                  # Single quotes, 3-bid tender pack, split-fraud CSV & 5-page SOP PDF
├── src/
│   ├── config.py                 # .env & cloud environment loader
│   ├── models.py                 # Pydantic contracts (Quotes, Findings, Citations)
│   ├── doc_parser.py             # pdfplumber & CSV/Excel parsers + deterministic fallback
│   ├── llm_client.py             # Gemini/DeepSeek/OpenAI adapter + retry + AI email/memo drafter
│   ├── recon_engine.py           # Budget, Hist Price, Anti-Splitting Fraud & 3-Bid Comparison engine
│   ├── audit_repo.py             # SQLite Master PO CSV uploader & HITL audit repository
│   └── rag_engine.py             # Clause-aware chunking + v1/v2 Hybrid BM25/TF-IDF RAG
├── scripts/
│   ├── seed_demo_data.py         # Generates DB, sample quotes, 3-bid pack & SOP PDF
│   ├── run_eval.py               # 25-case v1 vs v2 A/B automated RAG evaluation
│   └── verify_e2e.py             # 8-point end-to-end automated regression test suite
└── workflows/                    # Importable n8n JSON & Dify YAML workflow exports
```

</details>

---

<div align="center">
<sub>Built by <b>Yongyi YE</b> · MSc Data Analytics & Business Economics (Distinction), HKBU · Microsoft PL-300 Certified</sub>
</div>
