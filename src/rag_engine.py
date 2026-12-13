"""Clause-aware SOP chunking and Hybrid (BM25 + TF-IDF + Generic Numeric Interval) RAG engine."""

from __future__ import annotations

import math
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

_CURRENCY_PREFIX = r"(?:hk\$|hkd\s*|us\$|usd\s*|\$)"
_AMOUNT_CORE = r"([\d,]+(?:\.\d+)?)(?:([km])\b)?"


def _parse_amount(num_str: str, suffix: str = "") -> float:
    val = float(num_str.replace(",", ""))
    s = (suffix or "").lower()
    if s == "k":
        val *= 1_000.0
    elif s == "m":
        val *= 1_000_000.0
    return val


def extract_query_amounts(text: str) -> list[float]:
    """Extract explicit currency amounts (e.g. HK$35,000, $120k, exceeding HK$50,000) from a user query."""
    pat = re.compile(
        rf"(exceeding|exceeds|above|over|more\s+than|greater\s+than|>)?\s*{_CURRENCY_PREFIX}\s*{_AMOUNT_CORE}"
    )
    amounts: list[float] = []
    for m in pat.finditer(text.lower()):
        qualifier = (m.group(1) or "").strip()
        try:
            val = _parse_amount(m.group(2), m.group(3) or "")
            if qualifier:
                val += 0.01
            amounts.append(val)
        except ValueError:
            continue
    return amounts


def extract_currency_ranges(text: str) -> list[tuple[float, float]]:
    """
    Generic document-driven numeric interval extractor.
    Parses currency bounds (min_val, max_val) directly from any SOP clause text at index time
    without hardcoding document-specific phrases.
    """
    t = text.lower()
    ranges: list[tuple[float, float]] = []
    consumed_spans: list[tuple[int, int]] = []

    def _overlaps(span: tuple[int, int]) -> bool:
        return any(not (span[1] <= s[0] or span[0] >= s[1]) for s in consumed_spans)

    # 1. Two-sided intervals: e.g. "above HK$10,000 and up to HK$50,000", "between $10k and $50k", "HK$10,001 to HK$50,000"
    two_sided_pat = re.compile(
        rf"(between|from|above|exceeding|over|greater\s+than|>)?\s*"
        rf"{_CURRENCY_PREFIX}\s*{_AMOUNT_CORE}\s*"
        rf"(?:and\s+up\s+to|up\s+to|and|to|through|\-|–)\s*"
        rf"(?:up\s+to\s*)?{_CURRENCY_PREFIX}\s*{_AMOUNT_CORE}"
    )
    for m in two_sided_pat.finditer(t):
        prefix_kw = (m.group(1) or "").strip()
        lo = _parse_amount(m.group(2), m.group(3) or "")
        hi = _parse_amount(m.group(4), m.group(5) or "")
        if hi >= lo:
            if prefix_kw in {"above", "exceeding", "over", ">"} or "greater" in prefix_kw:
                lo = lo + 0.01
            ranges.append((lo, hi))
            consumed_spans.append(m.span())

    # 2. Upper-bounded intervals: "up to HK$10,000", "below HK$50,000", "HK$10,000 or below"
    upper_pat1 = re.compile(
        rf"(?:up\s+to|not\s+exceeding|below|under|at\s+most|<=)\s*{_CURRENCY_PREFIX}\s*{_AMOUNT_CORE}"
    )
    for m in upper_pat1.finditer(t):
        if not _overlaps(m.span()):
            hi = _parse_amount(m.group(1), m.group(2) or "")
            ranges.append((0.0, hi))
            consumed_spans.append(m.span())

    upper_pat2 = re.compile(
        rf"{_CURRENCY_PREFIX}\s*{_AMOUNT_CORE}\s*(?:or\s+below|or\s+less|and\s+below|or\s+under)"
    )
    for m in upper_pat2.finditer(t):
        if not _overlaps(m.span()):
            hi = _parse_amount(m.group(1), m.group(2) or "")
            ranges.append((0.0, hi))
            consumed_spans.append(m.span())

    # 3. Lower-bounded open intervals: "exceeding/exceeds HK$250,000", "above HK$5,000", "over HK$50,000"
    lower_pat = re.compile(
        rf"(?:exceeding|exceeds|above|over|more\s+than|greater\s+than|>)\s*{_CURRENCY_PREFIX}\s*{_AMOUNT_CORE}"
    )
    for m in lower_pat.finditer(t):
        if not _overlaps(m.span()):
            lo = _parse_amount(m.group(1), m.group(2) or "")
            ranges.append((lo + 0.01, math.inf))
            consumed_spans.append(m.span())

    # Deduplicate while preserving order
    deduped: list[tuple[float, float]] = []
    for r in ranges:
        if r not in deduped:
            deduped.append(r)
    return deduped


def _stem_token(tok: str) -> str:
    for suffix in ("ing", "ations", "ation", "ments", "ment", "ies", "es", "s", "ed"):
        if len(tok) > len(suffix) + 3 and tok.endswith(suffix):
            return tok[: -len(suffix)]
    return tok


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*", text.lower())
    return [_stem_token(t) for t in tokens if t not in STOPWORDS and len(t) > 1]


def chunk_sop_pdf(pdf_path: Path) -> list[dict[str, Any]]:
    """Split an SOP PDF into clause-level chunks preserving page_number, clause_id, and currency_ranges."""
    pages = extract_pdf_pages(pdf_path)
    chunks: list[dict[str, Any]] = []
    doc_name = pdf_path.name

    for page in pages:
        page_num = int(page["page_number"])
        raw_text = page["text"]
        if not raw_text:
            continue

        parts = re.split(r"(?=Clause\s+\d+\.\d+)", raw_text)
        clause_idx = 0
        for part in parts:
            cleaned = re.sub(r"\s+", " ", part).strip()
            if not cleaned or len(cleaned) < 40:
                continue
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
                    "currency_ranges": extract_currency_ranges(cleaned),
                }
            )
    return chunks


class HybridSopRag:
    """Lightweight Hybrid BM25 + TF-IDF + Document-Extracted Interval RAG with citation guardrails."""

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
                                "currency_ranges": extract_currency_ranges(cleaned),
                            }
                        )

        self._tokenized_corpus = [_tokenize(c["text"]) for c in self.chunks]
        self._bm25 = BM25Okapi(self._tokenized_corpus) if self.chunks else None
        self._vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        self._tfidf_matrix = (
            self._vectorizer.fit_transform([c["text"] for c in self.chunks]) if self.chunks else None
        )

    @staticmethod
    def _interval_match_boost(query_amounts: list[float], chunk_ranges: list[tuple[float, float]]) -> float:
        """Compute a bounded structural boost when a query currency amount falls inside a chunk's interval."""
        if not query_amounts or not chunk_ranges:
            return 0.0
        best_boost = 0.0
        for q_amt in query_amounts:
            for lo, hi in chunk_ranges:
                if lo <= q_amt <= hi:
                    if math.isinf(hi):
                        # Higher lower-bound specificity (e.g. >250k for 380k beats >1.00 rounding rule)
                        if q_amt > 0 and lo >= q_amt * 0.2:
                            best_boost = max(best_boost, 0.24)
                        elif lo >= 1000:
                            best_boost = max(best_boost, 0.14)
                        else:
                            best_boost = max(best_boost, 0.03)
                    else:
                        width = max(hi - lo, 1.0)
                        specificity = 0.26 if width <= 200_000 else 0.22
                        best_boost = max(best_boost, specificity)
        return best_boost

    def retrieve(self, query: str, top_k: int = 3, enable_v2_enrichment: bool = True) -> list[dict[str, Any]]:
        if not self.chunks or self._bm25 is None or self._tfidf_matrix is None:
            return []

        q_tokens = _tokenize(query)
        if not q_tokens:
            return []

        bm25_raw = np.array(self._bm25.get_scores(q_tokens), dtype=float)
        bm25_sat = np.where(bm25_raw > 0, bm25_raw / (bm25_raw + 4.0), 0.0)

        q_vec = self._vectorizer.transform([query])
        tfidf_scores = cosine_similarity(q_vec, self._tfidf_matrix).flatten()

        lexical_combined = 0.50 * bm25_sat + 0.50 * tfidf_scores
        query_amounts = extract_query_amounts(query) if enable_v2_enrichment else []

        range_boosts = np.zeros(len(self.chunks), dtype=float)
        if query_amounts:
            for idx, ch in enumerate(self.chunks):
                # Require non-zero lexical overlap so out-of-scope dollar questions don't match blindly
                if lexical_combined[idx] >= 0.04:
                    range_boosts[idx] = self._interval_match_boost(
                        query_amounts, ch.get("currency_ranges", [])
                    )

        combined = lexical_combined + range_boosts
        top_indices = np.argsort(combined)[::-1][:top_k]

        results: list[dict[str, Any]] = []
        q_unique = set(q_tokens)
        for idx in top_indices:
            score = float(combined[idx])
            if score <= 0.01:
                continue
            chunk_tokens = set(self._tokenized_corpus[int(idx)])
            matched = q_unique & chunk_tokens
            # Count a verified numeric interval hit as +1 structural token match
            interval_hit = 1 if range_boosts[int(idx)] > 0 else 0
            effective_matched = len(matched) + interval_hit
            coverage = min(1.0, effective_matched / len(q_unique)) if q_unique else 0.0

            item = dict(self.chunks[int(idx)])
            item["score"] = round(score, 4)
            item["bm25_sat"] = round(float(bm25_sat[int(idx)]), 4)
            item["tfidf_cos"] = round(float(tfidf_scores[int(idx)]), 4)
            item["range_boost"] = round(float(range_boosts[int(idx)]), 4)
            item["matched_tokens"] = effective_matched
            item["query_token_count"] = len(q_unique)
            item["token_coverage"] = round(coverage, 4)
            item["retriever_version"] = "v2_interval_aware" if enable_v2_enrichment else "v1_lexical_baseline"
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
                item["range_boost"] = 0.0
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
