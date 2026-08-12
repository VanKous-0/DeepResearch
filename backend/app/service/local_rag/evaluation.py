"""Offline deterministic retrieval evaluation harness."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Sequence


@dataclass
class RetrievalMetrics:
    recall_at_k: float
    mrr: float
    ndcg_at_k: float
    document_recall_at_k: float
    queries: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "recall_at_k": self.recall_at_k,
            "mrr": self.mrr,
            "ndcg_at_k": self.ndcg_at_k,
            "document_recall_at_k": self.document_recall_at_k,
            "queries": self.queries,
        }


class RetrievalEvaluator:
    """Compare dense-only, hybrid recall, and hybrid-plus-rerank pipelines."""

    MODES = ("dense_only", "hybrid", "hybrid_rerank")

    def __init__(self, retriever: Any):
        self.retriever = retriever

    def evaluate(
        self,
        dataset: Iterable[Mapping[str, Any]],
        *,
        user_id: str,
        knowledge_base_id: str,
        k: int = 10,
        modes: Sequence[str] = MODES,
    ) -> Dict[str, Dict[str, Any]]:
        rows = list(dataset)
        return {
            mode: self._evaluate_mode(
                rows,
                mode=mode,
                user_id=user_id,
                knowledge_base_id=knowledge_base_id,
                k=k,
            ).to_dict()
            for mode in modes
        }

    def _results(
        self, mode: str, query: str, user_id: str, knowledge_base_id: str, k: int
    ):
        kwargs = {
            "user_id": user_id,
            "knowledge_base_id": knowledge_base_id,
            "final_top_k": k,
        }
        if mode == "dense_only":
            return self.retriever.retrieve_dense_only(query, **kwargs)
        if mode == "hybrid":
            return self.retriever.retrieve_hybrid(query, apply_rerank=False, **kwargs)
        if mode == "hybrid_rerank":
            return self.retriever.retrieve_hybrid(query, apply_rerank=True, **kwargs)
        raise ValueError(f"unsupported evaluation mode: {mode}")

    def _evaluate_mode(
        self,
        rows: List[Mapping[str, Any]],
        *,
        mode: str,
        user_id: str,
        knowledge_base_id: str,
        k: int,
    ) -> RetrievalMetrics:
        recalls: List[float] = []
        reciprocal_ranks: List[float] = []
        ndcgs: List[float] = []
        document_recalls: List[float] = []
        for row in rows:
            relevant_chunks = {str(value) for value in row.get("relevant_chunk_ids", [])}
            relevant_documents = {str(value) for value in row.get("relevant_document_ids", [])}
            results = self._results(
                mode, str(row.get("query", "")), user_id, knowledge_base_id, k
            )[:k]
            chunk_ids = [str(item.get("chunk_id", "")) for item in results]
            document_ids = [str(item.get("document_id", "")) for item in results]
            chunk_hits = [1 if value in relevant_chunks else 0 for value in chunk_ids]
            if relevant_chunks:
                recalls.append(len(set(chunk_ids) & relevant_chunks) / len(relevant_chunks))
                first = next((index for index, hit in enumerate(chunk_hits, 1) if hit), None)
                reciprocal_ranks.append(1.0 / first if first else 0.0)
                dcg = sum(hit / math.log2(index + 1) for index, hit in enumerate(chunk_hits, 1))
                ideal_hits = min(len(relevant_chunks), k)
                ideal = sum(1.0 / math.log2(index + 1) for index in range(1, ideal_hits + 1))
                ndcgs.append(dcg / ideal if ideal else 0.0)
            else:
                recalls.append(1.0 if not chunk_ids else 0.0)
                reciprocal_ranks.append(0.0)
                ndcgs.append(1.0 if not chunk_ids else 0.0)
            if relevant_documents:
                document_recalls.append(
                    len(set(document_ids) & relevant_documents) / len(relevant_documents)
                )
            else:
                document_recalls.append(1.0 if not document_ids else 0.0)

        count = len(rows)
        average = lambda values: sum(values) / count if count else 0.0
        return RetrievalMetrics(
            recall_at_k=average(recalls),
            mrr=average(reciprocal_ranks),
            ndcg_at_k=average(ndcgs),
            document_recall_at_k=average(document_recalls),
            queries=count,
        )
