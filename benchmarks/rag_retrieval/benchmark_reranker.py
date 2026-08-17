"""Benchmark-local DashScope reranker adapter.

Production's DashScopeReranker (llama_index DashScopeRerank adapter, default
model `gte-rerank`) is unreachable in this environment: the DashScope API
answers 403 AccessDenied for `gte-rerank` with the configured key, and the
adapter raises AttributeError, so the production pipeline silently falls back
to the fused ranking on every query (observed and preserved in
results/reranker_fallback_production.json).

This adapter implements the same CandidateReranker protocol the production
retriever injects (`LocalRAGRetriever(reranker=...)`), but calls the DashScope
TextReRank API directly with the current-generation model `gte-rerank-v2`
(env-overridable via BENCHMARK_RERANK_MODEL), which is verified to work with
the configured key. No production code is modified.
"""

from __future__ import annotations

import os
from typing import List, Mapping, Sequence, Tuple

import dashscope


class DashScopeBenchmarkReranker:
    def __init__(self, api_key: str | None = None, model: str | None = None, top_n: int | None = None):
        self.api_key = api_key or os.getenv("DASHSCOPE_API_KEY", "")
        self.model = model or os.getenv("BENCHMARK_RERANK_MODEL", "gte-rerank-v2")
        self.top_n = top_n

    def rerank(
        self, query: str, candidates: Sequence[Mapping[str, object]]
    ) -> List[Tuple[str, float]]:
        if not self.api_key:
            raise RuntimeError("DASHSCOPE_API_KEY is not configured")
        ordered = list(candidates)
        if not ordered:
            return []
        documents = [
            str(c.get("retrieval_content") or c.get("original_content") or "")
            for c in ordered
        ]
        response = dashscope.TextReRank.call(
            model=self.model,
            query=query,
            documents=documents,
            top_n=self.top_n or len(documents),
            api_key=self.api_key,
        )
        if response.status_code != 200 or response.output is None:
            raise RuntimeError(
                f"rerank API failed: status={response.status_code} "
                f"code={getattr(response, 'code', None)} message={getattr(response, 'message', None)}"
            )
        return [
            (
                str(ordered[result.index]["candidate_id"]),
                float(result.relevance_score),
            )
            for result in response.output.results
            if result.index is not None and result.index < len(ordered)
        ]
