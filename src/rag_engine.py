"""Clause-aware SOP chunking and Hybrid (BM25 + TF-IDF) anti-hallucination RAG engine."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from src.config import SAMPLES_DIR
from src.doc_parser import extract_pdf_pages
from src.llm_client import LLMClient
from src.models import RagAnswer

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "what", "which", "who", "whom", "when", "where", "why", "how",
    "do", "does", "did", "can", "could", "should", "would", "may", "might", "must",
    "in", "on", "at", "to", "for", "of", "from", "by", "with", "about", "as",
    "and", "or", "not", "if", "that", "this", "these", "those", "it", "its",
    "we", "our", "you", "your", "i", "me", "my", "any", "all",
}


def _stem_token(tok: str) -> str:
    for suffix in ("ing", "ations", "ation", "ments", "ment", "ies", "es", "s", "ed"):
        if len(tok) > len(suffix) + 3 and tok.endswith(suffix):
            return tok[: -len(suffix)]
    return tok


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*", text.lower())
    return [_stem_token(t) for t in tokens if t not in STOPWORDS and len(t) > 1]


def enrich_query_v2(query: str) -> str:
    """v2 Query Enrichment: normalize HKD numeric amounts into SOP procurement tiers & domain synonyms."""
    additions: list[str] = []
    q_low = query.lower()

    # 1. Numeric tier normalization for HKD / $ amounts (solves lexical blind spot on range clauses)
    money_matches = re.findall(r"(?:hk\$|hkd\s*|\$)\s*([\d,]+(?:\.\d+)?)\s*(k)?", q_low)
    for num_str, k_suffix in money_matches:
        try:
            amt = float(num_str.replace(",", ""))
            if k_suffix == "k":
                amt *= 1000.0
        except ValueError:
            continue
        if amt <= 10000:
            additions.append("micro-purchases hk$10,000 below department manager one written quotation")
        elif amt <= 50000:
            additions.append("standard purchases hk$10,001 hk$50,000 two comparable vendor quotations procurement lead")
        elif amt <= 250000:
            additions.append("major purchases hk$50,001 hk$250,000 three competitive quotations finance controller pre-approval")
        else:
            additions.append("executive tender committee exceeding hk$250,000 chief financial officer cfo")

    # 2. Targeted procurement synonym bridges (only triggered by genuine domain terms)
    if any(w in q_low for w in ("split", "divide", "break up")) and any(
        w in q_low for w in ("order", "quote", "quotation", "invoice", "purchase", "po")
    ):
        additions.append("anti-splitting splitting prohibited internal audit circumvention")
    if any(w in q_low for w in ("sla", "deadline", "turnaround", "how fast", "how many hours")) and any(
        w in q_low for w in ("alert", "exception", "high", "medium", "review", "triage", "breach")
    ):
        additions.append("exception review sla 48 business hours 24 business hours triaged resolved")
    if any(w in q_low for w in ("tax id", "business license", "company registration")):
        additions.append("hong kong business registration number brn 8-digit")

    if not additions:
        return query
    return query + " " + " ".join(additions)


def chunk_sop_pdf(pdf_path: Path) -> list[dict[str, Any]]:
    """Split an SOP PDF into clause-level chunks preserving exact page_number and clause_id."""
    pages = extract_pdf_pages(pdf_path)
    chunks: list[dict[str, Any]] = []
    doc_name = pdf_path.name

    for page in pages:
        page_num = int(page["page_number"])
        raw_text = page["text"]
        if not raw_text:
            continue

        # Split by 'Clause X.Y ...' headings if present
        parts = re.split(r"(?=Clause\s+\d+\.\d+)", raw_text)
        clause_idx = 0
        for part in parts:
            cleaned = re.sub(r"\s+", " ", part).strip()
            if not cleaned or len(cleaned) < 40:
                continue
            # Skip bare page banner without clause content
            if cleaned.startswith("HONG KONG ENTERPRISE PROCUREMENT") and "Clause " not in cleaned:
                continue

            clause_match = re.search(r"(Clause\s+\d+\.\d+)", cleaned)
            if clause_match:
                clause_id = clause_match.group(1)
            else:
                clause_idx += 1
                clause_id = f"Page-{page_num}-Sec-{clause_idx}"

            chunks.append(
                {
                    "chunk_id": f"{doc_name}::p{page_num}::{clause_id}",
                    "doc_name": doc_name,
                    "page_number": page_num,
                    "clause_id": clause_id,
                    "text": cleaned,
                }
            )
    return chunks


class HybridSopRag:
    """Lightweight Hybrid BM25 + TF-IDF retriever with strict citation & refusal guardrails."""

    def __init__(self, sop_paths: list[Path] | None = None) -> None:
        if sop_paths is None:
            default_sop = SAMPLES_DIR / "HK_Procurement_Compliance_SOP_2026.pdf"
            sop_paths = [default_sop] if default_sop.exists() else []

        self.chunks: list[dict[str, Any]] = []
        for p in sop_paths:
            if p.suffix.lower() == ".pdf":
                self.chunks.extend(chunk_sop_pdf(p))
            else:
                text = p.read_text(encoding="utf-8", errors="ignore")
                for idx, para in enumerate(text.split("\n\n"), start=1):
                    cleaned = para.strip()
                    if len(cleaned) >= 30:
                        self.chunks.append(
                            {
                                "chunk_id": f"{p.name}::sec{idx}",
                                "doc_name": p.name,
                                "page_number": 1,
                                "clause_id": f"Section-{idx}",
                                "text": cleaned,
                            }
                        )

        self._tokenized_corpus = [_tokenize(c["text"]) for c in self.chunks]
        self._bm25 = BM25Okapi(self._tokenized_corpus) if self.chunks else None
        self._vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        self._tfidf_matrix = (
            self._vectorizer.fit_transform([c["text"] for c in self.chunks]) if self.chunks else None
        )

    def retrieve(self, query: str, top_k: int = 3, enable_v2_enrichment: bool = True) -> list[dict[str, Any]]:
        if not self.chunks or self._bm25 is None or self._tfidf_matrix is None:
            return []

        effective_query = enrich_query_v2(query) if enable_v2_enrichment else query
        q_tokens = _tokenize(effective_query)
        orig_q_tokens = _tokenize(query)
        if not q_tokens:
            return []

        bm25_raw = np.array(self._bm25.get_scores(q_tokens), dtype=float)
        # Saturating normalization keeps irrelevant queries near 0 instead of inflating max to 1.0
        bm25_sat = np.where(bm25_raw > 0, bm25_raw / (bm25_raw + 4.0), 0.0)

        q_vec = self._vectorizer.transform([effective_query])
        tfidf_scores = cosine_similarity(q_vec, self._tfidf_matrix).flatten()

        combined = 0.50 * bm25_sat + 0.50 * tfidf_scores
        top_indices = np.argsort(combined)[::-1][:top_k]

        results: list[dict[str, Any]] = []
        q_unique = set(q_tokens)
        orig_unique = set(orig_q_tokens) or q_unique
        for idx in top_indices:
            score = float(combined[idx])
            if score <= 0.01:
                continue
            chunk_tokens = set(self._tokenized_corpus[int(idx)])
            matched = q_unique & chunk_tokens
            coverage = len(matched) / len(q_unique) if q_unique else 0.0
            # Keep original query token count visible for strict refusal on un-enriched traps
            orig_matched = orig_unique & chunk_tokens

            item = dict(self.chunks[int(idx)])
            item["score"] = round(score, 4)
            item["bm25_sat"] = round(float(bm25_sat[int(idx)]), 4)
            item["tfidf_cos"] = round(float(tfidf_scores[int(idx)]), 4)
            item["matched_tokens"] = len(matched)
            item["query_token_count"] = len(q_unique)
            item["token_coverage"] = round(
                max(coverage, len(orig_matched) / len(orig_unique) if orig_unique else 0.0), 4
            )
            item["retriever_version"] = "v2_enriched" if enable_v2_enrichment else "v1_baseline"
            results.append(item)
        return results

    def ask(
        self,
        question: str,
        llm_client: LLMClient,
        top_k: int = 3,
        min_score_threshold: float = 0.18,
        enable_v2_enrichment: bool = True,
    ) -> tuple[RagAnswer, list[dict[str, Any]]]:
        retrieved = self.retrieve(question, top_k=top_k, enable_v2_enrichment=enable_v2_enrichment)
        answer = llm_client.answer_sop(
            question=question,
            retrieved_chunks=retrieved,
            min_score_threshold=min_score_threshold,
        )
        return answer, retrieved

    def lookup_for_findings(
        self,
        clause_refs: list[str],
        question: str,
        llm_client: LLMClient,
    ) -> tuple[RagAnswer, list[dict[str, Any]]]:
        """Directly resolve exact SOP clauses triggered by Module A reconciliation rules."""
        target_ids: list[str] = []
        for ref in clause_refs:
            for m in re.findall(r"Clause\s+\d+\.\d+", ref):
                if m not in target_ids:
                    target_ids.append(m)
        if "Clause 5.1" not in target_ids:
            target_ids.append("Clause 5.1")

        matched_chunks: list[dict[str, Any]] = []
        for ch in self.chunks:
            if ch["clause_id"] in target_ids:
                item = dict(ch)
                item["score"] = 1.0
                item["bm25_sat"] = 1.0
                item["tfidf_cos"] = 1.0
                item["matched_tokens"] = 3
                item["query_token_count"] = 3
                item["token_coverage"] = 1.0
                matched_chunks.append(item)

        if not matched_chunks:
            return self.ask(question, llm_client=llm_client, top_k=3)

        answer = llm_client.answer_sop(
            question=question,
            retrieved_chunks=matched_chunks[:6],
            min_score_threshold=0.0,
        )
        return answer, matched_chunks[:6]
