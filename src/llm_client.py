"""Unified LLM adapter supporting Gemini, DeepSeek, OpenAI-compatible APIs, and offline Demo fallback."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from src.config import AppConfig
from src.doc_parser import fallback_parse_pdf_quote
from src.models import CitationItem, ExtractedQuote, RagAnswer, ReconSummary

EXTRACTION_SYSTEM_PROMPT = """You are a strict financial and procurement data extraction assistant.
Extract the vendor quotation or invoice into valid JSON matching the exact schema below.
Do NOT invent missing numbers or fields. If BRN or approval_ref is missing or says 'NOT PROVIDED' / 'N/A', set it to null.
Return ONLY JSON (no markdown fences):
{
  "document_id": "string",
  "document_type": "Quotation" | "Invoice",
  "vendor_name": "string",
  "vendor_brn": "8-digit string or null",
  "po_number": "string or null",
  "currency": "HKD",
  "issue_date": "YYYY-MM-DD or null",
  "approval_ref": "string or null",
  "subtotal": number or null,
  "grand_total": number or null,
  "line_items": [
    {
      "line_no": integer,
      "po_number": "string or null",
      "item_code": "string",
      "description": "string",
      "unit": "string",
      "quantity": number,
      "unit_price": number,
      "line_total": number
    }
  ]
}"""

RAG_SYSTEM_PROMPT = """You are a strict Hong Kong Enterprise Procurement & Finance Compliance Assistant.
Answer the user's question using ONLY the provided SOP context excerpts.
Rules:
1. Every factual claim MUST be backed by an exact verbatim quote, document name, page_number, and clause_id from the context.
2. If the provided context does NOT contain enough information to answer the question reliably, set "refused": true, "is_grounded": false, and clearly state in "answer" that the SOP documents do not cover this topic (do NOT guess or extrapolate).
3. Return ONLY valid JSON matching this schema:
{
  "answer": "Clear, concise answer grounded in the SOP (or clear refusal message).",
  "is_grounded": true | false,
  "refused": true | false,
  "citations": [
    {
      "doc_name": "string",
      "page_number": integer,
      "clause_id": "string",
      "quote": "exact verbatim sentence or snippet from the context"
    }
  ]
}"""


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _norm_for_quote_check(text: str) -> str:
    """Normalize punctuation and whitespace for deterministic verbatim quote verification."""
    return re.sub(r"[^a-z0-9$%.]+", " ", text.lower()).strip()


def verify_citations_against_chunks(
    citations: list[CitationItem],
    retrieved_chunks: list[dict[str, Any]],
) -> list[CitationItem]:
    """
    Programmatically verify every LLM-returned citation against the retrieved source chunks.
    Drops any citation whose clause_id, page_number, or quote text cannot be grounded in context.
    """
    verified: list[CitationItem] = []
    for cit in citations:
        norm_quote = _norm_for_quote_check(cit.quote)
        if len(norm_quote) < 15:
            continue

        for ch in retrieved_chunks:
            page_ok = int(ch["page_number"]) == int(cit.page_number)
            c_id = str(ch["clause_id"]).lower()
            cit_id = str(cit.clause_id).lower()
            clause_ok = (c_id in cit_id) or (cit_id in c_id)
            if not (page_ok and clause_ok):
                continue

            norm_chunk = _norm_for_quote_check(str(ch["text"]))
            # Allow either direct substring match or ellipsis-separated verbatim spans
            segments = [
                _norm_for_quote_check(seg)
                for seg in re.split(r"\.{3,}|…", cit.quote)
                if len(_norm_for_quote_check(seg)) >= 12
            ]
            exact_sub = norm_quote in norm_chunk
            ellipsis_sub = bool(segments) and all(seg in norm_chunk for seg in segments)

            # Fallback token overlap check (>=85% words present in target chunk) for minor OCR/hyphenation diffs
            q_words = norm_quote.split()
            ch_word_set = set(norm_chunk.split())
            overlap_ratio = sum(1 for w in q_words if w in ch_word_set) / len(q_words) if q_words else 0.0

            if exact_sub or ellipsis_sub or (len(q_words) >= 6 and overlap_ratio >= 0.88):
                # Canonicalize doc_name and clause_id to exact indexed metadata
                verified.append(
                    CitationItem(
                        doc_name=str(ch["doc_name"]),
                        page_number=int(ch["page_number"]),
                        clause_id=str(ch["clause_id"]),
                        quote=cit.quote.strip(),
                    )
                )
                break
    return verified


class LLMClient:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def _has_live_key(self) -> bool:
        return self.config.provider != "demo" and bool(self.config.active_api_key())

    def _call_json(self, system_prompt: str, user_prompt: str) -> tuple[dict[str, Any], str]:
        provider = self.config.provider

        if provider == "gemini":
            from google import genai
            from google.genai import types

            client = genai.Client(
                api_key=self.config.gemini_api_key,
                http_options=types.HttpOptions(timeout=20000),
            )
            candidate_models = [self.config.gemini_model]
            for fallback_m in ("gemini-3.5-flash", "gemini-flash-latest"):
                if fallback_m not in candidate_models:
                    candidate_models.append(fallback_m)

            last_exc: Exception | None = None
            for model_name in candidate_models:
                for attempt in range(2):
                    try:
                        resp = client.models.generate_content(
                            model=model_name,
                            contents=user_prompt,
                            config=types.GenerateContentConfig(
                                system_instruction=system_prompt,
                                temperature=0.0,
                                response_mime_type="application/json",
                            ),
                        )
                        text = resp.text or "{}"
                        return json.loads(_strip_json_fences(text)), f"gemini:{model_name}"
                    except Exception as exc:
                        last_exc = exc
                        err_str = str(exc).upper()
                        retryable = any(
                            tok in err_str
                            for tok in ("503", "504", "429", "UNAVAILABLE", "DEADLINE_EXCEEDED", "TIMEOUT")
                        )
                        if retryable and attempt == 0:
                            time.sleep(1.5)
                            continue
                        break
            assert last_exc is not None
            raise last_exc

        if provider in {"deepseek", "openai"}:
            from openai import OpenAI

            if provider == "deepseek":
                client = OpenAI(
                    api_key=self.config.deepseek_api_key,
                    base_url=self.config.deepseek_base_url,
                )
                model = self.config.deepseek_model
            else:
                client = OpenAI(
                    api_key=self.config.openai_api_key,
                    base_url=self.config.openai_base_url,
                )
                model = self.config.openai_model

            resp = client.chat.completions.create(
                model=model,
                temperature=0.0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            text = resp.choices[0].message.content or "{}"
            return json.loads(_strip_json_fences(text)), f"{provider}:{model}"

        raise RuntimeError(f"Unsupported or demo provider: {provider}")

    def extract_quote(
        self,
        formatted_text: str,
        pages: list[dict[str, Any]],
        filename: str,
    ) -> tuple[ExtractedQuote, str | None]:
        """Extract structured quote via live LLM, with deterministic fallback if demo/offline."""
        if self._has_live_key():
            try:
                user_prompt = f"Filename: {filename}\n\nDocument Content:\n{formatted_text}"
                payload, source_tag = self._call_json(EXTRACTION_SYSTEM_PROMPT, user_prompt)
                payload["extraction_source"] = source_tag
                return ExtractedQuote.model_validate(payload), None
            except Exception as exc:
                fallback = fallback_parse_pdf_quote(pages, filename)
                return fallback, f"Live LLM failed ({exc}); used deterministic fallback parser."

        fallback = fallback_parse_pdf_quote(pages, filename)
        return fallback, None

    def answer_sop(
        self,
        question: str,
        retrieved_chunks: list[dict[str, Any]],
        min_score_threshold: float = 0.18,
    ) -> RagAnswer:
        """Answer SOP query with mandatory citations and explicit refusal on low/missing evidence."""
        top = retrieved_chunks[0] if retrieved_chunks else None
        low_score = top is None or top["score"] < min_score_threshold
        single_word_miss = (
            top is not None
            and top.get("query_token_count", 1) >= 2
            and top.get("matched_tokens", 2) < 2
        )
        low_coverage = top is not None and top.get("token_coverage", 1.0) < 0.25
        if low_score or single_word_miss or low_coverage:
            return RagAnswer(
                answer=(
                    "Insufficient evidence in the loaded SOP documents. "
                    "I cannot verify this policy rule from the uploaded compliance files, so I must decline to answer."
                ),
                is_grounded=False,
                refused=True,
                citations=[],
                retrieved_chunks_count=len(retrieved_chunks),
                provider_used="guardrail_refusal",
            )

        if self._has_live_key():
            context_blocks = []
            for idx, ch in enumerate(retrieved_chunks, start=1):
                context_blocks.append(
                    f"[Source {idx}] doc_name={ch['doc_name']} | page_number={ch['page_number']} | "
                    f"clause_id={ch['clause_id']} | score={ch['score']:.3f}\n"
                    f"Text: {ch['text']}"
                )
            user_prompt = (
                f"Question: {question}\n\n"
                f"SOP Context Excerpts:\n" + "\n\n".join(context_blocks)
            )
            try:
                payload, source_tag = self._call_json(RAG_SYSTEM_PROMPT, user_prompt)
                raw_citations = [CitationItem.model_validate(c) for c in payload.get("citations", [])]
                verified_citations = verify_citations_against_chunks(raw_citations, retrieved_chunks)
                refused = bool(payload.get("refused", False))

                if not refused and not verified_citations:
                    # Programmatic anti-hallucination guardrail: block unverified or empty citations
                    return RagAnswer(
                        answer=(
                            "Guardrail Refusal: The model response could not be verified verbatim against "
                            "the retrieved SOP clauses, so the unverified answer was blocked."
                        ),
                        is_grounded=False,
                        refused=True,
                        citations=[],
                        retrieved_chunks_count=len(retrieved_chunks),
                        provider_used=f"{source_tag}+citation_guardrail_blocked",
                    )

                return RagAnswer(
                    answer=str(payload.get("answer", "")),
                    is_grounded=bool(payload.get("is_grounded", False)) and not refused,
                    refused=refused,
                    citations=[] if refused else verified_citations,
                    retrieved_chunks_count=len(retrieved_chunks),
                    provider_used=source_tag,
                )
            except Exception as exc:
                # Fall through to deterministic extractive answer with explicit note
                ans = self._extractive_fallback_answer(question, retrieved_chunks)
                ans.provider_used = f"extractive_fallback (LLM error: {exc})"
                return ans

        return self._extractive_fallback_answer(question, retrieved_chunks)

    @staticmethod
    def _extractive_fallback_answer(question: str, retrieved_chunks: list[dict[str, Any]]) -> RagAnswer:
        """Offline deterministic grounded synthesis directly quoting top retrieved SOP clauses."""
        top_chunks = retrieved_chunks[:3]
        citations = [
            CitationItem(
                doc_name=c["doc_name"],
                page_number=int(c["page_number"]),
                clause_id=str(c["clause_id"]),
                quote=c["text"],
            )
            for c in top_chunks
        ]
        summary_lines = [
            f"Based on {c['clause_id']} (Page {c['page_number']} of {c['doc_name']}): {c['text']}"
            for c in top_chunks
        ]
        return RagAnswer(
            answer="\n\n".join(summary_lines),
            is_grounded=True,
            refused=False,
            citations=citations,
            retrieved_chunks_count=len(retrieved_chunks),
            provider_used="deterministic_extractive_demo",
        )

    def draft_business_memo(
        self,
        summary: ReconSummary,
        memo_type: str = "vendor_rejection",
    ) -> tuple[str, str]:
        """Draft a grounded Hong Kong corporate email (Vendor Rejection or CFO Escalation Brief)."""
        flagged = [f for f in summary.findings if f.severity in {"HIGH", "MEDIUM"}]
        issues_payload = [
            {
                "finding_id": f.finding_id,
                "severity": f.severity,
                "item_code": f.item_code,
                "rule_code": f.rule_code,
                "quoted_hkd": f.quoted_amount,
                "budget_hkd": f.budget_amount,
                "variance_hkd": f.variance_amount,
                "sop_clause": f.sop_clause_ref,
                "detail": f.explanation,
            }
            for f in flagged
        ]

        if self._has_live_key():
            audience = (
                "the supplier / subcontractor requesting a revised compliant quotation"
                if memo_type == "vendor_rejection"
                else "the Hong Kong Finance Controller / CFO requesting formal exception review and sign-off"
            )
            system_prompt = (
                "You are a Hong Kong Procurement & Finance Business Analyst drafting a concise, professional business email. "
                "Use ONLY the verified HKD amounts, item codes, and SOP clauses provided. Never invent figures. "
                'Return ONLY valid JSON: {"subject": "string", "body": "plain text email body"}'
            )
            user_prompt = (
                f"Audience: {audience}\n"
                f"Document: {summary.document_name} | PO: {summary.po_number} | Vendor: {summary.vendor_name}\n"
                f"Total Quoted: HK${summary.total_quoted:,.2f} | Master PO Budget: HK${summary.total_budget:,.2f} | "
                f"Total Variance: HK${summary.total_variance:+,.2f} ({summary.total_variance_pct:+.1f}%)\n"
                f"Flagged Exceptions:\n{json.dumps(issues_payload, indent=2)}"
            )
            try:
                payload, source_tag = self._call_json(system_prompt, user_prompt)
                email_text = f"Subject: {payload.get('subject', '')}\n\n{payload.get('body', '')}"
                return email_text.strip(), source_tag
            except Exception:
                pass

        # Deterministic professional fallback template
        bullets = "\n".join(
            f"- [{f.severity}] {f.item_code} ({f.rule_code}, {f.sop_clause_ref}): {f.explanation}"
            for f in flagged
        ) or "- All items passed tolerance checks."

        if memo_type == "vendor_rejection":
            text = (
                f"Subject: Action Required — Revision Requested for {summary.document_name} ({summary.po_number})\n\n"
                f"Dear {summary.vendor_name} Team,\n\n"
                f"Thank you for submitting {summary.document_name} under {summary.po_number} "
                f"(Total Quoted: HK${summary.total_quoted:,.2f} vs Master PO Budget: HK${summary.total_budget:,.2f}).\n\n"
                f"Following our automated compliance and line-by-line reconciliation review, we are unable to process this "
                f"submission due to the following flagged discrepancies:\n{bullets}\n\n"
                f"Please submit a revised quotation addressing all items above (including valid 8-digit HK BRN and "
                f"approved PO line items only) within 2 business days.\n\n"
                f"Best regards,\nProcurement & Finance Operations (Hong Kong)"
            )
        else:
            text = (
                f"Subject: [ESCALATION — {summary.max_severity}] Exception Review Required for {summary.po_number} ({summary.vendor_name})\n\n"
                f"Dear Finance Controller / CFO,\n\n"
                f"Per HK Procurement Compliance SOP (Clause 5.1 — 24h High-Risk SLA), we are escalating {summary.document_name} "
                f"from {summary.vendor_name} under {summary.po_number} for formal exception review.\n\n"
                f"Financial Impact Summary:\n"
                f"- Quoted Total: HK${summary.total_quoted:,.2f}\n"
                f"- Master PO Budget: HK${summary.total_budget:,.2f}\n"
                f"- Net Variance: HK${summary.total_variance:+,.2f} ({summary.total_variance_pct:+.1f}%)\n\n"
                f"Triggered Exceptions:\n{bullets}\n\n"
                f"Recommendation: Hold payment / commitment pending vendor clarification or formal executive sign-off.\n\n"
                f"Best regards,\nBusiness Analysis & Procurement Risk Team"
            )
        return text, "deterministic_template"
