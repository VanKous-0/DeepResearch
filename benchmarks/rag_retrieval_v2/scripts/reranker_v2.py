"""Benchmark V2 reranker adapter (DashScope TextReRank).

Same protocol as production `CandidateReranker`: rerank(query, candidates) ->
List[(candidate_id, score)]. Every call records success/failure; one retry
with backoff on API errors. If the API still fails the exception propagates so
the production retriever's fallback path engages — the runner then detects
`rerank_fallback_used` in the observation and excludes that query from the
rerank arm's aggregates instead of silently counting it.
"""

from __future__ import annotations

import os
import time
from typing import List, Mapping, Sequence, Tuple

import dashscope


class V2Reranker:
    def __init__(self, model: str, api_key: str | None = None, log=None):
        self.model = model
        self.api_key = api_key or os.getenv("DASHSCOPE_API_KEY", "")
        self.log = log if log is not None else (lambda *a, **k: None)
        self.calls = 0
        self.failures = 0

    def rerank(
        self, query: str, candidates: Sequence[Mapping[str, object]]
    ) -> List[Tuple[str, float]]:
        ordered = list(candidates)
        if not ordered:
            return []
        documents = [
            str(c.get("retrieval_content") or c.get("original_content") or "")
            for c in ordered
        ]
        last_error = None
        for attempt in (1, 2):
            self.calls += 1
            try:
                response = dashscope.TextReRank.call(
                    model=self.model,
                    query=query,
                    documents=documents,
                    top_n=len(documents),
                    api_key=self.api_key,
                )
                if response.status_code != 200 or response.output is None:
                    raise RuntimeError(
                        f"status={response.status_code} code={getattr(response, 'code', None)} "
                        f"message={getattr(response, 'message', None)}"
                    )
                results = [
                    (str(ordered[result.index]["candidate_id"]),
                     float(result.relevance_score))
                    for result in response.output.results
                    if result.index is not None and result.index < len(ordered)
                ]
                self.log(f"[rerank:{self.model}] ok query={query[:20]!r} candidates={len(results)}")
                return results
            except Exception as exc:
                self.failures += 1
                last_error = f"{type(exc).__name__}: {exc}"
                self.log(f"[rerank:{self.model}] attempt={attempt} FAILED: {last_error}")
                if attempt == 1:
                    time.sleep(1.5)
        raise RuntimeError(f"reranker {self.model} failed twice: {last_error}")
