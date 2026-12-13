"""Automated RAG A/B evaluation comparing v1 Lexical Baseline vs v2 Interval-Aware retrieval across 25 cases."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.config import DATA_DIR, EVAL_DATASET_PATH, AppConfig
from src.llm_client import LLMClient
from src.rag_engine import HybridSopRag

AB_REPORT_PATH = DATA_DIR / "eval_ab_report.json"


def run_evaluation(
    provider_override: str | None = None,
    enable_v2_enrichment: bool = True,
) -> dict:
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
    false_refusals = 0
    hallucinations = 0
    live_llm_calls = 0
    fallback_calls = 0
    guardrail_pre_refusals = 0

    for case in cases:
        ans, retrieved = rag.ask(
            case["question"],
            llm_client=llm,
            top_k=3,
            enable_v2_enrichment=enable_v2_enrichment,
        )
        p_used = ans.provider_used
        if "extractive_fallback" in p_used:
            fallback_calls += 1
        elif p_used == "guardrail_refusal":
            guardrail_pre_refusals += 1
        elif p_used.startswith(("gemini:", "deepseek:", "openai:")):
            live_llm_calls += 1
            time.sleep(0.35)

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
                    "category": case.get("category", "Out-of-Scope"),
                    "type": "Out-of-Scope (Refusal)",
                    "passed": passed,
                    "refused": ans.refused,
                    "provider": p_used,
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

            if ans.refused:
                false_refusals += 1
            elif not ans.citations:
                hallucinations += 1

            results.append(
                {
                    "id": case["id"],
                    "category": case.get("category", "In-Scope"),
                    "type": "In-Scope",
                    "passed": hit and cite_ok and kw_ok and not ans.refused,
                    "expected": f"{case['expected_clause']} (p.{case['expected_page']})",
                    "cited": [f"{c.clause_id} (p.{c.page_number})" for c in ans.citations],
                    "provider": p_used,
                    "top_score": retrieved[0]["score"] if retrieved else 0.0,
                }
            )

    total = len(cases)
    return {
        "version": "v2_interval_aware" if enable_v2_enrichment else "v1_lexical_baseline",
        "provider_mode": config.provider if config.active_api_key() else "demo_extractive",
        "total_cases": total,
        "answerable_cases": answerable_total,
        "refusable_cases": refusable_total,
        "live_llm_calls": live_llm_calls,
        "fallback_calls": fallback_calls,
        "guardrail_pre_refusals": guardrail_pre_refusals,
        "retrieval_hit_at_3_pct": round(100.0 * retrieval_hits / answerable_total, 1) if answerable_total else 0.0,
        "citation_clause_page_accuracy_pct": round(100.0 * citation_exact_matches / answerable_total, 1) if answerable_total else 0.0,
        "answer_keyword_pass_pct": round(100.0 * keyword_passes / answerable_total, 1) if answerable_total else 0.0,
        "out_of_scope_refusal_accuracy_pct": round(100.0 * correct_refusals / refusable_total, 1) if refusable_total else 0.0,
        "false_refusal_rate_pct": round(100.0 * false_refusals / answerable_total, 1) if answerable_total else 0.0,
        "hallucination_rate_pct": round(100.0 * hallucinations / total, 1) if total else 0.0,
        "details": results,
    }


def run_ab_evaluation(provider_override: str | None = None, save_snapshot: bool = True) -> dict:
    """Run both v1 Lexical Baseline and v2 Interval-Aware RAG pipelines on the 25-case benchmark."""
    v1 = run_evaluation(provider_override=provider_override, enable_v2_enrichment=False)
    v2 = run_evaluation(provider_override=provider_override, enable_v2_enrichment=True)
    report = {
        "provider_mode": v2["provider_mode"],
        "total_cases": v2["total_cases"],
        "v1_baseline": v1,
        "v2_enriched": v2,
        "delta": {
            "retrieval_hit_at_3_pp": round(v2["retrieval_hit_at_3_pct"] - v1["retrieval_hit_at_3_pct"], 1),
            "citation_accuracy_pp": round(
                v2["citation_clause_page_accuracy_pct"] - v1["citation_clause_page_accuracy_pct"], 1
            ),
            "refusal_accuracy_pp": round(
                v2["out_of_scope_refusal_accuracy_pct"] - v1["out_of_scope_refusal_accuracy_pct"], 1
            ),
            "hallucination_pp": round(v2["hallucination_rate_pct"] - v1["hallucination_rate_pct"], 1),
        },
    }
    if save_snapshot:
        AB_REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else None
    ab = run_ab_evaluation(provider_override=mode, save_snapshot=True)
    print(
        json.dumps(
            {
                "provider_mode": ab["provider_mode"],
                "total_cases": ab["total_cases"],
                "v1_summary": {k: v for k, v in ab["v1_baseline"].items() if k != "details"},
                "v2_summary": {k: v for k, v in ab["v2_enriched"].items() if k != "details"},
                "delta": ab["delta"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
