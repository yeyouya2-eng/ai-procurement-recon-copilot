"""Automated RAG evaluation script measuring Retrieval Hit@3, Citation Accuracy, Refusal Rate, and Hallucination Rate."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.config import EVAL_DATASET_PATH, AppConfig
from src.llm_client import LLMClient
from src.rag_engine import HybridSopRag


def run_evaluation(provider_override: str | None = None) -> dict:
    config = AppConfig.load(override_provider=provider_override)
    llm = LLMClient(config)
    rag = HybridSopRag()

    cases = json.loads(EVAL_DATASET_PATH.read_text(encoding="utf-8"))
    results = []

    answerable_total = 0
    retrieval_hits = 0
    citation_exact_matches = 0
    keyword_passes = 0
    refusable_total = 0
    correct_refusals = 0
    hallucinations = 0

    for case in cases:
        ans, retrieved = rag.ask(case["question"], llm_client=llm, top_k=3)
        should_refuse = bool(case["should_refuse"])

        if should_refuse:
            refusable_total += 1
            if ans.refused:
                correct_refusals += 1
                passed = True
            else:
                hallucinations += 1
                passed = False
            results.append(
                {
                    "id": case["id"],
                    "type": "Out-of-Scope (Refusal)",
                    "passed": passed,
                    "refused": ans.refused,
                    "top_score": retrieved[0]["score"] if retrieved else 0.0,
                }
            )
        else:
            answerable_total += 1
            retrieved_clauses = [r["clause_id"] for r in retrieved]
            hit = case["expected_clause"] in retrieved_clauses
            if hit:
                retrieval_hits += 1

            cited_clauses = [c.clause_id for c in ans.citations]
            cited_pages = [c.page_number for c in ans.citations]
            cite_ok = (case["expected_clause"] in cited_clauses) and (case["expected_page"] in cited_pages)
            if cite_ok:
                citation_exact_matches += 1

            ans_lower = ans.answer.lower()
            kw_ok = any(kw.lower() in ans_lower for kw in case["expected_keywords"])
            if kw_ok:
                keyword_passes += 1

            if ans.refused or (not ans.citations):
                hallucinations += 1

            results.append(
                {
                    "id": case["id"],
                    "type": "In-Scope",
                    "passed": hit and cite_ok and kw_ok and not ans.refused,
                    "expected": f"{case['expected_clause']} (p.{case['expected_page']})",
                    "cited": [f"{c.clause_id} (p.{c.page_number})" for c in ans.citations],
                    "top_score": retrieved[0]["score"] if retrieved else 0.0,
                }
            )

    total = len(cases)
    summary = {
        "provider_mode": config.provider if config.active_api_key() else "demo_extractive",
        "total_cases": total,
        "answerable_cases": answerable_total,
        "refusable_cases": refusable_total,
        "retrieval_hit_at_3_pct": round(100.0 * retrieval_hits / answerable_total, 1) if answerable_total else 0.0,
        "citation_clause_page_accuracy_pct": round(100.0 * citation_exact_matches / answerable_total, 1) if answerable_total else 0.0,
        "answer_keyword_pass_pct": round(100.0 * keyword_passes / answerable_total, 1) if answerable_total else 0.0,
        "out_of_scope_refusal_accuracy_pct": round(100.0 * correct_refusals / refusable_total, 1) if refusable_total else 0.0,
        "hallucination_rate_pct": round(100.0 * hallucinations / total, 1) if total else 0.0,
        "details": results,
    }
    return summary


if __name__ == "__main__":
    report = run_evaluation()
    print(json.dumps(report, indent=2, ensure_ascii=False))
