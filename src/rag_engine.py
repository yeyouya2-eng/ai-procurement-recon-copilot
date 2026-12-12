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

    def retrieve(self, query: str, top_k: int = 3) -> list[dict[str, Any]]:
        if not self.chunks or self._bm25 is None or self._tfidf_matrix is None:
            return []

        q_tokens = _tokenize(query)
        if not q_tokens:
            return []

        bm25_raw = np.array(self._bm25.get_scores(q_tokens), dtype=float)
        # Saturating normalization keeps irrelevant queries near 0 instead of inflating max to 1.0
        bm25_sat = np.where(bm25_raw > 0, bm25_raw / (bm25_raw + 4.0), 0.0)

        q_vec = self._vectorizer.transform([query])
        tfidf_scores = cosine_similarity(q_vec, self._tfidf_matrix).flatten()

        combined = 0.50 * bm25_sat + 0.50 * tfidf_scores
        top_indices = np.argsort(combined)[::-1][:top_k]

        results: list[dict[str, Any]] = []
        q_unique = set(q_tokens)
        for idx in top_indices:
            score = float(combined[idx])
            if score <= 0.01:
                continue
            chunk_tokens = set(self._tokenized_corpus[int(idx)])
            matched = q_unique & chunk_tokens
            coverage = len(matched) / len(q_unique) if q_unique else 0.0

            item = dict(self.chunks[int(idx)])
            item["score"] = round(score, 4)
            item["bm25_sat"] = round(float(bm25_sat[int(idx)]), 4)
            item["tfidf_cos"] = round(float(tfidf_scores[int(idx)]), 4)
            item["matched_tokens"] = len(matched)
            item["query_token_count"] = len(q_unique)
            item["token_coverage"] = round(coverage, 4)
            results.append(item)
        return results

    def ask(
        self,
        question: str,
        llm_client: LLMClient,
        top_k: int = 3,
        min_score_threshold: float = 0.18,
    ) -> tuple[RagAnswer, list[dict[str, Any]]]:
        retrieved = self.retrieve(question, top_k=top_k)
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
