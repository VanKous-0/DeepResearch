"""Tenant-scoped dense/BM25 retrieval, fusion, reranking and expansion."""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Protocol, Sequence, Tuple
from uuid import UUID

logger = logging.getLogger("LocalRAGV2")


@dataclass(frozen=True)
class LocalRAGConfig:
    dense_candidate_pool: int = 25
    bm25_candidate_pool: int = 25
    fusion_candidate_pool: int = 40
    final_top_k: int = 8
    rrf_k: int = 60
    per_document_limit: int = 3
    context_window: int = 1
    context_char_budget: int = 6000
    min_dense_score: float = 0.25
    min_bm25_score: float = 0.05
    rerank_enabled: bool = True

    @classmethod
    def from_env(cls) -> "LocalRAGConfig":
        def integer(name: str, default: int) -> int:
            return int(os.getenv(name, str(default)))

        def floating(name: str, default: float) -> float:
            return float(os.getenv(name, str(default)))

        return cls(
            dense_candidate_pool=integer("LOCAL_RAG_DENSE_CANDIDATES", 25),
            bm25_candidate_pool=integer("LOCAL_RAG_BM25_CANDIDATES", 25),
            fusion_candidate_pool=integer("LOCAL_RAG_FUSION_CANDIDATES", 40),
            final_top_k=integer("LOCAL_RAG_FINAL_TOP_K", 8),
            rrf_k=integer("LOCAL_RAG_RRF_K", 60),
            per_document_limit=integer("LOCAL_RAG_PER_DOCUMENT_LIMIT", 3),
            context_window=integer("LOCAL_RAG_CONTEXT_WINDOW", 1),
            context_char_budget=integer("LOCAL_RAG_CONTEXT_CHAR_BUDGET", 6000),
            min_dense_score=floating("LOCAL_RAG_MIN_DENSE_SCORE", 0.25),
            min_bm25_score=floating("LOCAL_RAG_MIN_BM25_SCORE", 0.05),
            rerank_enabled=os.getenv("LOCAL_RAG_RERANK_ENABLED", "true").lower() == "true",
        )


class OkapiBM25:
    """Small dependency-free Okapi BM25 implementation for the PG chunk corpus."""

    TOKEN = re.compile(
        r"[A-Za-z0-9]+(?:[._:/-][A-Za-z0-9]+)*|[\u4e00-\u9fff]+",
        re.UNICODE,
    )

    def __init__(self, documents: Sequence[str], *, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.tokens = [self.tokenize(text) for text in documents]
        self.lengths = [len(tokens) for tokens in self.tokens]
        self.average_length = sum(self.lengths) / len(self.lengths) if self.lengths else 0.0
        self.term_frequencies = [Counter(tokens) for tokens in self.tokens]
        document_frequency: Counter[str] = Counter()
        for tokens in self.tokens:
            document_frequency.update(set(tokens))
        total = len(self.tokens)
        self.idf = {
            term: math.log(1.0 + (total - frequency + 0.5) / (frequency + 0.5))
            for term, frequency in document_frequency.items()
        }

    @classmethod
    def tokenize(cls, text: str) -> List[str]:
        tokens: List[str] = []
        for match in cls.TOKEN.finditer((text or "").lower()):
            token = match.group(0)
            tokens.append(token)
            if re.fullmatch(r"[\u4e00-\u9fff]+", token):
                tokens.extend(token[index:index + 2] for index in range(len(token) - 1))
        return tokens

    def scores(self, query: str) -> List[float]:
        query_terms = self.tokenize(query)
        if not query_terms or not self.tokens:
            return [0.0] * len(self.tokens)
        scores: List[float] = []
        for frequencies, length in zip(self.term_frequencies, self.lengths):
            score = 0.0
            normalization = 1.0 - self.b
            if self.average_length:
                normalization += self.b * length / self.average_length
            for term in query_terms:
                frequency = frequencies.get(term, 0)
                if not frequency:
                    continue
                numerator = frequency * (self.k1 + 1.0)
                denominator = frequency + self.k1 * normalization
                score += self.idf.get(term, 0.0) * numerator / denominator
            scores.append(score)
        return scores

    def rank(self, query: str, limit: int) -> List[Tuple[int, float]]:
        ranked = sorted(enumerate(self.scores(query)), key=lambda item: (-item[1], item[0]))
        return [(index, score) for index, score in ranked[:limit] if score > 0.0]


def candidate_from_allowlist(
    used_candidate_id: Any, candidates: Sequence[Mapping[str, Any]]
) -> Optional[Dict[str, Any]]:
    """Resolve only a program-issued candidate ID; invented IDs return None."""
    value = str(used_candidate_id or "").strip()
    if not value:
        return None
    return next(
        (dict(item) for item in candidates if str(item.get("candidate_id", "")) == value),
        None,
    )


def reciprocal_rank_fusion(
    dense: Sequence[Mapping[str, Any]],
    lexical: Sequence[Mapping[str, Any]],
    *,
    rrf_k: int = 60,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Fuse heterogeneous rankings without comparing their raw scores."""

    fused: Dict[str, Dict[str, Any]] = {}
    for channel, ranking in (("dense", dense), ("bm25", lexical)):
        for rank, raw in enumerate(ranking, 1):
            candidate = dict(raw)
            candidate_id = str(candidate.get("candidate_id") or candidate.get("chunk_id") or "")
            if not candidate_id:
                continue
            current = fused.setdefault(candidate_id, candidate)
            current.setdefault("retrieval_channels", [])
            if channel not in current["retrieval_channels"]:
                current["retrieval_channels"].append(channel)
            current[f"{channel}_rank"] = rank
            if channel == "dense" and "dense_score" in candidate:
                current["dense_score"] = candidate["dense_score"]
            if channel == "bm25" and "bm25_score" in candidate:
                current["bm25_score"] = candidate["bm25_score"]
            current["fusion_score"] = current.get("fusion_score", 0.0) + 1.0 / (rrf_k + rank)
    ordered = sorted(
        fused.values(),
        key=lambda item: (-float(item.get("fusion_score", 0.0)), str(item.get("candidate_id", ""))),
    )
    return ordered[:limit] if limit is not None else ordered


class CandidateReranker(Protocol):
    def rerank(
        self, query: str, candidates: Sequence[Mapping[str, Any]]
    ) -> List[Tuple[str, float]]: ...


class DashScopeReranker:
    """DashScope reranker adapter retaining candidate identity through metadata."""

    def __init__(self, api_key: Optional[str] = None, top_n: Optional[int] = None):
        self.api_key = api_key or os.getenv("DASHSCOPE_API_KEY", "")
        self.top_n = top_n

    def rerank(
        self, query: str, candidates: Sequence[Mapping[str, Any]]
    ) -> List[Tuple[str, float]]:
        if not self.api_key:
            raise RuntimeError("DASHSCOPE_API_KEY is not configured")
        from llama_index.core.schema import TextNode, NodeWithScore
        from llama_index.postprocessor.dashscope_rerank import DashScopeRerank as Adapter

        nodes = []
        for candidate in candidates:
            candidate_id = str(candidate["candidate_id"])
            node = TextNode(
                text=str(candidate.get("retrieval_content") or candidate.get("original_content") or ""),
                metadata={"candidate_id": candidate_id},
            )
            nodes.append(NodeWithScore(node=node, score=float(candidate.get("fusion_score", 0.0))))
        adapter = Adapter(top_n=self.top_n or len(nodes), api_key=self.api_key)
        results = adapter.postprocess_nodes(nodes, query_str=query)
        return [
            (str(result.node.metadata["candidate_id"]), float(result.score or 0.0))
            for result in results
        ]


class ChunkRepository(Protocol):
    def list_chunks(self, *, user_id: str, knowledge_base_id: str) -> List[Dict[str, Any]]: ...
    def document_chunks(
        self, *, user_id: str, knowledge_base_id: str, document_id: str
    ) -> List[Dict[str, Any]]: ...


class SQLAlchemyChunkRepository:
    def __init__(self, session_factory: Optional[Callable[[], Any]] = None):
        if session_factory is None:
            try:
                from core.database import SessionLocal
            except ImportError:  # pragma: no cover
                from app.core.database import SessionLocal
            session_factory = SessionLocal
        self.session_factory = session_factory

    @staticmethod
    def _row(row: Any) -> Dict[str, Any]:
        return {
            "candidate_id": f"local:{row.id}",
            "source_kind": "local",
            "chunk_id": str(row.id),
            "document_id": str(row.document_id),
            "knowledge_base_id": str(row.knowledge_base_id),
            "user_id": str(row.user_id),
            "filename": row.filename,
            "file_type": row.file_type or "",
            "chunk_index": row.chunk_index,
            "page_start": row.page_start,
            "page_end": row.page_end,
            "heading": row.heading or "",
            "section_path": list(row.section_path or []),
            "original_content": row.original_content,
            "retrieval_content": row.retrieval_content,
            "content_hash": row.content_hash,
            "previous_chunk_id": row.previous_chunk_id or "",
            "next_chunk_id": row.next_chunk_id or "",
            "parent_section_id": row.parent_section_id or "",
        }

    def list_chunks(self, *, user_id: str, knowledge_base_id: str) -> List[Dict[str, Any]]:
        try:
            from models.knowledge import KnowledgeChunk
        except ImportError:  # pragma: no cover
            from app.models.knowledge import KnowledgeChunk
        session = self.session_factory()
        try:
            rows = session.query(KnowledgeChunk).filter(
                KnowledgeChunk.user_id == UUID(user_id),
                KnowledgeChunk.knowledge_base_id == UUID(knowledge_base_id),
            ).order_by(KnowledgeChunk.document_id, KnowledgeChunk.chunk_index).all()
            return [self._row(row) for row in rows]
        finally:
            session.close()

    def document_chunks(
        self, *, user_id: str, knowledge_base_id: str, document_id: str
    ) -> List[Dict[str, Any]]:
        return [
            chunk for chunk in self.list_chunks(user_id=user_id, knowledge_base_id=knowledge_base_id)
            if chunk["document_id"] == str(document_id)
        ]


class LocalRAGRetriever:
    """Canonical retrieval pipeline with mandatory tenant and KB constraints."""

    collection_name = "knowledge_chunks_v2"

    def __init__(
        self,
        *,
        milvus: Any = None,
        repository: Optional[ChunkRepository] = None,
        embedder: Optional[Callable[[str], Any]] = None,
        reranker: Optional[CandidateReranker] = None,
        config: Optional[LocalRAGConfig] = None,
    ):
        self._milvus = milvus
        self.repository = repository or SQLAlchemyChunkRepository()
        self._embedder = embedder
        self.reranker = reranker or DashScopeReranker()
        self.config = config or LocalRAGConfig.from_env()
        self.last_observation: Dict[str, Any] = {}

    @staticmethod
    def _tenant_ids(user_id: str, knowledge_base_id: str) -> Tuple[str, str]:
        try:
            return str(UUID(str(user_id))), str(UUID(str(knowledge_base_id)))
        except (TypeError, ValueError) as exc:
            raise ValueError("canonical user_id and knowledge_base_id UUIDs are required") from exc

    def _milvus_service(self):
        if self._milvus is None:
            try:
                from service.milvus_service import get_milvus_service
            except ImportError:  # pragma: no cover
                from app.service.milvus_service import get_milvus_service
            self._milvus = get_milvus_service()
        return self._milvus

    def _embedding(self, query: str):
        if self._embedder is not None:
            return self._embedder(query)
        try:
            from service.embedding_service import generate_embedding
        except ImportError:  # pragma: no cover
            from app.service.embedding_service import generate_embedding
        return generate_embedding(query)

    @staticmethod
    def _candidate(raw: Mapping[str, Any]) -> Dict[str, Any]:
        item = dict(raw)
        chunk_id = str(item.get("chunk_id") or item.get("id") or "")
        item.update({
            "candidate_id": str(item.get("candidate_id") or f"local:{chunk_id}"),
            "source_kind": "local",
            "chunk_id": chunk_id,
            "document_id": str(item.get("document_id") or item.get("doc_id") or ""),
            "knowledge_base_id": str(item.get("knowledge_base_id") or item.get("kb_id") or ""),
            "section_path": list(item.get("section_path") or []),
            "original_content": str(item.get("original_content") or item.get("content") or ""),
            "retrieval_content": str(
                item.get("retrieval_content") or item.get("original_content") or item.get("content") or ""
            ),
            "retrieval_channels": list(item.get("retrieval_channels") or []),
        })
        item.setdefault("content_hash", hashlib.sha256(item["original_content"].encode("utf-8")).hexdigest())
        return item

    def _dense(
        self, query: str, *, user_id: str, knowledge_base_id: str
    ) -> Tuple[List[Dict[str, Any]], float, float]:
        embedding_started = time.perf_counter()
        vector = self._embedding(query)
        embedding_latency = time.perf_counter() - embedding_started
        if not vector:
            return [], embedding_latency, 0.0
        dense_started = time.perf_counter()
        raw = self._milvus_service().dense_search_v2(
            query_vector=vector,
            user_id=user_id,
            knowledge_base_id=knowledge_base_id,
            top_k=self.config.dense_candidate_pool,
        )
        dense_latency = time.perf_counter() - dense_started
        candidates = []
        for value in raw:
            item = self._candidate(value)
            score = float(value.get("dense_score", value.get("score", 0.0)))
            if score < self.config.min_dense_score:
                continue
            item.update({"dense_score": score, "retrieval_channels": ["dense"]})
            candidates.append(item)
        candidates.sort(key=lambda item: -float(item["dense_score"]))
        for rank, item in enumerate(candidates, 1):
            item["dense_rank"] = rank
        return candidates, embedding_latency, dense_latency

    def _bm25(
        self, query: str, *, user_id: str, knowledge_base_id: str
    ) -> Tuple[List[Dict[str, Any]], float]:
        started = time.perf_counter()
        corpus = self.repository.list_chunks(user_id=user_id, knowledge_base_id=knowledge_base_id)
        index = OkapiBM25([item.get("retrieval_content", "") for item in corpus])
        candidates = []
        for row_index, score in index.rank(query, self.config.bm25_candidate_pool):
            if score < self.config.min_bm25_score:
                continue
            item = self._candidate(corpus[row_index])
            item.update({"bm25_score": score, "retrieval_channels": ["bm25"]})
            candidates.append(item)
        for rank, item in enumerate(candidates, 1):
            item["bm25_rank"] = rank
        return candidates, time.perf_counter() - started

    def retrieve_dense_only(
        self, query: str, *, user_id: str, knowledge_base_id: str, final_top_k: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        return self._retrieve(
            query, user_id=user_id, knowledge_base_id=knowledge_base_id,
            use_bm25=False, use_reranker=False, final_top_k=final_top_k,
        )

    def retrieve_hybrid(
        self, query: str, *, user_id: str, knowledge_base_id: str,
        apply_rerank: bool = False, final_top_k: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        return self._retrieve(
            query, user_id=user_id, knowledge_base_id=knowledge_base_id,
            use_bm25=True, use_reranker=apply_rerank, final_top_k=final_top_k,
        )

    def retrieve(
        self, query: str, *, user_id: str, knowledge_base_id: str, final_top_k: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        return self.retrieve_hybrid(
            query, user_id=user_id, knowledge_base_id=knowledge_base_id,
            apply_rerank=self.config.rerank_enabled, final_top_k=final_top_k,
        )

    def _retrieve(
        self, query: str, *, user_id: str, knowledge_base_id: str,
        use_bm25: bool, use_reranker: bool, final_top_k: Optional[int],
    ) -> List[Dict[str, Any]]:
        user_id, knowledge_base_id = self._tenant_ids(user_id, knowledge_base_id)
        started = time.perf_counter()
        dense, embedding_latency, dense_latency = self._dense(
            query, user_id=user_id, knowledge_base_id=knowledge_base_id
        )
        lexical: List[Dict[str, Any]] = []
        bm25_latency = 0.0
        if use_bm25:
            lexical, bm25_latency = self._bm25(
                query, user_id=user_id, knowledge_base_id=knowledge_base_id
            )
        fused = reciprocal_rank_fusion(
            dense, lexical, rrf_k=self.config.rrf_k, limit=self.config.fusion_candidate_pool
        )
        ranked = fused
        rerank_latency = 0.0
        rerank_fallback = False
        if use_reranker and fused:
            rerank_started = time.perf_counter()
            try:
                scored = self.reranker.rerank(query, fused)
                lookup = {item["candidate_id"]: item for item in fused}
                ranked = []
                for candidate_id, score in scored:
                    if candidate_id in lookup:
                        item = dict(lookup[candidate_id])
                        item["rerank_score"] = float(score)
                        ranked.append(item)
                ranked.extend(item for item in fused if item["candidate_id"] not in {v[0] for v in scored})
            except Exception as exc:
                rerank_fallback = True
                ranked = fused
                logger.warning("Local RAG reranker failed; using fused ranking: %s", type(exc).__name__)
            rerank_latency = time.perf_counter() - rerank_started

        selected = self._select_diverse(ranked, final_top_k or self.config.final_top_k)
        expanded = [
            self._expand_context(item, user_id=user_id, knowledge_base_id=knowledge_base_id)
            for item in selected
        ]
        observation = {
            "query": query,
            "kb_id": knowledge_base_id,
            "dense_candidate_count": len(dense),
            "bm25_candidate_count": len(lexical),
            "fusion_candidate_count": len(fused),
            "reranked_count": len(ranked) if use_reranker else 0,
            "selected_count": len(expanded),
            "document_count": len({item["document_id"] for item in expanded}),
            "embedding_latency": round(embedding_latency, 6),
            "dense_latency": round(dense_latency, 6),
            "bm25_latency": round(bm25_latency, 6),
            "rerank_latency": round(rerank_latency, 6),
            "total_retrieval_latency": round(time.perf_counter() - started, 6),
            "rerank_fallback_used": rerank_fallback,
            "evidence_gap": not expanded,
        }
        self.last_observation = observation
        logger.info("local_retrieval metrics=%s", observation)
        return expanded

    def _select_diverse(self, candidates: Sequence[Mapping[str, Any]], limit: int) -> List[Dict[str, Any]]:
        selected: List[Dict[str, Any]] = []
        per_document: Dict[str, int] = defaultdict(int)
        hashes = set()
        selected_indexes: Dict[str, List[int]] = defaultdict(list)
        for raw in candidates:
            item = dict(raw)
            document_id = str(item.get("document_id", ""))
            content_hash = str(item.get("content_hash", ""))
            chunk_index = int(item.get("chunk_index", -10_000))
            if per_document[document_id] >= self.config.per_document_limit:
                continue
            if content_hash and content_hash in hashes:
                continue
            if any(abs(chunk_index - value) <= 1 for value in selected_indexes[document_id]):
                continue
            selected.append(item)
            per_document[document_id] += 1
            selected_indexes[document_id].append(chunk_index)
            if content_hash:
                hashes.add(content_hash)
            if len(selected) >= limit:
                break
        return selected

    def _expand_context(
        self, hit: Mapping[str, Any], *, user_id: str, knowledge_base_id: str
    ) -> Dict[str, Any]:
        result = dict(hit)
        document_chunks = self.repository.document_chunks(
            user_id=user_id,
            knowledge_base_id=knowledge_base_id,
            document_id=str(hit["document_id"]),
        )
        hit_index = int(hit.get("chunk_index", 0))
        lower = hit_index - self.config.context_window
        upper = hit_index + self.config.context_window
        context = [
            self._candidate(chunk) for chunk in document_chunks
            if lower <= int(chunk.get("chunk_index", -1)) <= upper
        ]
        context.sort(key=lambda item: int(item.get("chunk_index", 0)))
        remaining = self.config.context_char_budget
        parts: List[str] = []
        ids: List[str] = []
        for chunk in context:
            content = chunk["original_content"]
            if not content or remaining <= 0:
                continue
            content = content[:remaining]
            label = f"[chunk:{chunk['chunk_id']}]"
            part = f"{label}\n{content}"
            parts.append(part)
            ids.append(chunk["chunk_id"])
            remaining -= len(part)
        if not parts:
            parts = [f"[chunk:{hit['chunk_id']}]\n{hit['original_content'][:remaining]}"]
            ids = [str(hit["chunk_id"])]
        result.update({
            "hit_chunk_id": str(hit["chunk_id"]),
            "context_chunk_ids": ids,
            "context_content": "\n\n".join(parts),
        })
        return result
