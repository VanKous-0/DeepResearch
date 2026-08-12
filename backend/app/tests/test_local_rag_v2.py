"""Deterministic Local RAG V2 regression tests (no live Milvus/API required)."""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4


APP_ROOT = Path(__file__).resolve().parents[1]
LOCAL_ROOT = APP_ROOT / "service" / "local_rag"
LOCAL_PACKAGE = "local_rag_v2_test_pkg"
local_package = types.ModuleType(LOCAL_PACKAGE)
local_package.__path__ = [str(LOCAL_ROOT)]
sys.modules[LOCAL_PACKAGE] = local_package


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class _Field:
    def __eq__(self, value):
        return SimpleNamespace(right=SimpleNamespace(value=value))


class _KnowledgeBaseModel:
    id = _Field()
    user_id = _Field()
    name = _Field()


access_module = load(f"{LOCAL_PACKAGE}.access", LOCAL_ROOT / "access.py")
ingestion_module = load(f"{LOCAL_PACKAGE}.ingestion", LOCAL_ROOT / "ingestion.py")
retrieval_module = load(f"{LOCAL_PACKAGE}.retrieval", LOCAL_ROOT / "retrieval.py")
evaluation_module = load(f"{LOCAL_PACKAGE}.evaluation", LOCAL_ROOT / "evaluation.py")

KnowledgeBaseAccessDenied = access_module.KnowledgeBaseAccessDenied
KnowledgeBaseAccessService = access_module.KnowledgeBaseAccessService
RetrievalEvaluator = evaluation_module.RetrievalEvaluator
DocumentBlock = ingestion_module.DocumentBlock
StructureAwareChunker = ingestion_module.StructureAwareChunker
LocalRAGConfig = retrieval_module.LocalRAGConfig
LocalRAGRetriever = retrieval_module.LocalRAGRetriever
OkapiBM25 = retrieval_module.OkapiBM25
reciprocal_rank_fusion = retrieval_module.reciprocal_rank_fusion
candidate_from_allowlist = retrieval_module.candidate_from_allowlist

QUALITY_ROOT = APP_ROOT / "service" / "deep_research_v2"
QUALITY_PACKAGE = "local_rag_quality_test_pkg"
quality_package = types.ModuleType(QUALITY_PACKAGE)
quality_package.__path__ = [str(QUALITY_ROOT)]
sys.modules[QUALITY_PACKAGE] = quality_package
load(f"{QUALITY_PACKAGE}.transition_layer", QUALITY_ROOT / "transition_layer.py")
quality_module = load(f"{QUALITY_PACKAGE}.quality_pipeline", QUALITY_ROOT / "quality_pipeline.py")
CitationResolver = quality_module.CitationResolver

USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"
KB_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
KB_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
DOC_A = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
DOC_B = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"


def chunk(chunk_id, document_id, index, content, *, kb=KB_A, user=USER_A, score=0.8, page=1):
    return {
        "candidate_id": f"local:{chunk_id}",
        "chunk_id": chunk_id,
        "document_id": document_id,
        "knowledge_base_id": kb,
        "user_id": user,
        "filename": "报告.pdf",
        "file_type": "pdf",
        "chunk_index": index,
        "page_start": page,
        "page_end": page,
        "heading": "市场规模",
        "section_path": ["第三章", "市场规模"],
        "original_content": content,
        "retrieval_content": f"Document: 报告.pdf\nSection: 市场规模\n\n{content}",
        "content_hash": f"hash-{document_id}-{index}",
        "dense_score": score,
    }


class FakeMilvus:
    def __init__(self, values):
        self.values = values
        self.calls = []

    def dense_search_v2(self, **kwargs):
        self.calls.append(kwargs)
        return [
            value for value in self.values
            if value["user_id"] == kwargs["user_id"]
            and value["knowledge_base_id"] == kwargs["knowledge_base_id"]
        ][:kwargs["top_k"]]


class FakeRepository:
    def __init__(self, values):
        self.values = values
        self.calls = []

    def list_chunks(self, *, user_id, knowledge_base_id):
        self.calls.append((user_id, knowledge_base_id))
        return [
            value for value in self.values
            if value["user_id"] == user_id and value["knowledge_base_id"] == knowledge_base_id
        ]

    def document_chunks(self, *, user_id, knowledge_base_id, document_id):
        return [
            value for value in self.list_chunks(user_id=user_id, knowledge_base_id=knowledge_base_id)
            if value["document_id"] == document_id
        ]


class ReverseReranker:
    def rerank(self, query, candidates):
        return [(item["candidate_id"], float(index)) for index, item in enumerate(reversed(candidates), 1)]


class FailingReranker:
    def rerank(self, query, candidates):
        raise RuntimeError("planned failure")


class QueryStub:
    def __init__(self, kb):
        self.kb = kb
        self.criteria = []

    def filter(self, *criteria):
        self.criteria.extend(criteria)
        return self

    def first(self):
        # SQLAlchemy BinaryExpressions retain the compared UUID in .right.value.
        values = {str(getattr(getattr(item, "right", None), "value", "")) for item in self.criteria}
        return self.kb if str(self.kb.user_id) in values and str(self.kb.id) in values else None


class DBStub:
    def __init__(self, kb):
        self.kb = kb

    def query(self, model):
        return QueryStub(self.kb)


class LocalRAGV2Tests(unittest.TestCase):
    def config(self, **updates):
        values = {
            "dense_candidate_pool": 20,
            "bm25_candidate_pool": 20,
            "fusion_candidate_pool": 20,
            "final_top_k": 5,
            "rrf_k": 60,
            "per_document_limit": 3,
            "context_window": 1,
            "context_char_budget": 2000,
            "min_dense_score": 0.25,
            "min_bm25_score": 0.05,
            "rerank_enabled": True,
        }
        values.update(updates)
        return LocalRAGConfig(**values)

    def retriever(self, values, **kwargs):
        repository = FakeRepository(values)
        milvus = FakeMilvus(values)
        return LocalRAGRetriever(
            milvus=milvus,
            repository=repository,
            embedder=lambda query: [0.1, 0.2],
            config=kwargs.pop("config", self.config()),
            **kwargs,
        ), milvus, repository

    def test_selected_kb_and_user_isolation(self):
        values = [
            chunk(str(uuid4()), DOC_A, 0, "tenant A", kb=KB_A, user=USER_A),
            chunk(str(uuid4()), DOC_B, 0, "tenant B", kb=KB_B, user=USER_B),
        ]
        retriever, milvus, repository = self.retriever(values)
        result = retriever.retrieve_dense_only("tenant", user_id=USER_A, knowledge_base_id=KB_A)
        self.assertEqual({item["knowledge_base_id"] for item in result}, {KB_A})
        self.assertEqual(milvus.calls[0]["user_id"], USER_A)
        self.assertEqual(repository.calls[0], (USER_A, KB_A))

    def test_unauthorized_kb_rejected(self):
        kb = SimpleNamespace(id=UUID(KB_A), user_id=UUID(USER_A), name="A")
        with self.assertRaises(KnowledgeBaseAccessDenied):
            KnowledgeBaseAccessService.authorize(
                DBStub(kb), user_id=UUID(USER_B), knowledge_base_id=KB_A, model=_KnowledgeBaseModel
            )

    def test_authorized_kb_resolves_stable_id(self):
        kb = SimpleNamespace(id=UUID(KB_A), user_id=UUID(USER_A), name="renamed")
        scope = KnowledgeBaseAccessService.authorize(
            DBStub(kb), user_id=UUID(USER_A), knowledge_base_id=KB_A, model=_KnowledgeBaseModel
        )
        self.assertEqual(scope.knowledge_base_id, KB_A)
        self.assertEqual(scope.display_name, "renamed")

    def test_kb_rename_does_not_change_chunk_identity(self):
        builder = StructureAwareChunker(max_chars=200)
        kwargs = dict(
            blocks=[DocumentBlock("# 标题\n正文内容", page=1, block_id="b1")],
            document_id=DOC_A,
            knowledge_base_id=KB_A,
            user_id=USER_A,
            filename="same.pdf",
        )
        before = builder.build_chunks(**kwargs)
        after = builder.build_chunks(**kwargs)
        self.assertEqual(before[0]["chunk_id"], after[0]["chunk_id"])
        self.assertEqual(before[0]["knowledge_base_id"], KB_A)

    def test_same_name_documents_do_not_collide(self):
        builder = StructureAwareChunker(max_chars=200)
        common = dict(
            blocks=[DocumentBlock("相同文件内容", block_id="b1")],
            knowledge_base_id=KB_A,
            user_id=USER_A,
            filename="same.pdf",
        )
        first = builder.build_chunks(document_id=DOC_A, **common)[0]
        second = builder.build_chunks(document_id=DOC_B, **common)[0]
        self.assertNotEqual(first["chunk_id"], second["chunk_id"])
        self.assertNotEqual(first["document_id"], second["document_id"])

    def test_structure_and_original_retrieval_content_are_separate(self):
        result = StructureAwareChunker(max_chars=200).build_chunks(
            [DocumentBlock("# 3.2 市场规模\n原始证据", page=17, block_id="layout-9")],
            document_id=DOC_A,
            knowledge_base_id=KB_A,
            user_id=USER_A,
            filename="白皮书.pdf",
        )[0]
        self.assertEqual(result["original_content"], "原始证据")
        self.assertIn("Document: 白皮书.pdf", result["retrieval_content"])
        self.assertEqual(result["page_start"], 17)
        self.assertEqual(result["section_path"], ["3.2 市场规模"])

    def test_dense_retrieves_semantic_candidate(self):
        value = chunk(str(uuid4()), DOC_A, 0, "语义候选", score=0.88)
        retriever, _, _ = self.retriever([value])
        result = retriever.retrieve_dense_only("同义问题", user_id=USER_A, knowledge_base_id=KB_A)
        self.assertEqual(result[0]["chunk_id"], value["chunk_id"])
        self.assertEqual(result[0]["dense_rank"], 1)

    def test_bm25_retrieves_exact_identifier(self):
        index = OkapiBM25(["普通云主机说明", "实例型号 ecs.g8a.4xlarge 发布说明"])
        ranked = index.rank("ecs.g8a.4xlarge", 2)
        self.assertEqual(ranked[0][0], 1)
        self.assertGreater(ranked[0][1], 0)

    def test_rrf_fuses_rankings_without_raw_score_comparison(self):
        a = {"candidate_id": "a", "dense_score": 0.9}
        b = {"candidate_id": "b", "dense_score": 0.8}
        fused = reciprocal_rank_fusion(
            [a, b],
            [{"candidate_id": "b", "bm25_score": 12.4}, {"candidate_id": "a", "bm25_score": 2.0}],
            rrf_k=60,
        )
        self.assertEqual(fused[0]["fusion_score"], fused[1]["fusion_score"])
        self.assertEqual(fused[0]["retrieval_channels"], ["dense", "bm25"])

    def test_reranker_changes_priority(self):
        values = [
            chunk(str(uuid4()), DOC_A, 0, "alpha", score=0.9),
            chunk(str(uuid4()), DOC_B, 0, "beta", score=0.8),
        ]
        retriever, _, _ = self.retriever(values, reranker=ReverseReranker())
        baseline = retriever.retrieve_hybrid("none", user_id=USER_A, knowledge_base_id=KB_A)
        reranked = retriever.retrieve_hybrid(
            "none", user_id=USER_A, knowledge_base_id=KB_A, apply_rerank=True
        )
        self.assertNotEqual(baseline[0]["candidate_id"], reranked[0]["candidate_id"])
        self.assertIn("rerank_score", reranked[0])

    def test_reranker_failure_gracefully_falls_back(self):
        value = chunk(str(uuid4()), DOC_A, 0, "fallback", score=0.9)
        retriever, _, _ = self.retriever([value], reranker=FailingReranker())
        result = retriever.retrieve("fallback", user_id=USER_A, knowledge_base_id=KB_A)
        self.assertEqual(result[0]["chunk_id"], value["chunk_id"])
        self.assertTrue(retriever.last_observation["rerank_fallback_used"])

    def test_diversity_suppresses_adjacent_and_limits_document(self):
        values = [
            chunk(str(uuid4()), DOC_A, index, f"doc a {index}", score=0.95 - index * 0.01)
            for index in range(5)
        ] + [chunk(str(uuid4()), DOC_B, 0, "doc b", score=0.80)]
        retriever, _, _ = self.retriever(values, config=self.config(per_document_limit=2))
        result = retriever.retrieve_dense_only("x", user_id=USER_A, knowledge_base_id=KB_A)
        self.assertLessEqual(sum(item["document_id"] == DOC_A for item in result), 2)
        indexes = [item["chunk_index"] for item in result if item["document_id"] == DOC_A]
        self.assertTrue(all(abs(a - b) > 1 for pos, a in enumerate(indexes) for b in indexes[pos + 1:]))

    def test_neighbor_expansion_preserves_hit_identity(self):
        values = [
            chunk(str(uuid4()), DOC_A, index, f"chunk {index}", score=0.9 if index == 1 else 0.1)
            for index in range(3)
        ]
        hit_id = values[1]["chunk_id"]
        retriever, _, _ = self.retriever(values)
        result = retriever.retrieve_dense_only("hit", user_id=USER_A, knowledge_base_id=KB_A)[0]
        self.assertEqual(result["hit_chunk_id"], hit_id)
        self.assertEqual(result["context_chunk_ids"], [item["chunk_id"] for item in values])
        self.assertIn(f"[chunk:{hit_id}]", result["context_content"])

    def test_low_relevance_is_not_forced_into_top_k(self):
        value = chunk(str(uuid4()), DOC_A, 0, "irrelevant", score=0.1)
        retriever, _, _ = self.retriever([value])
        result = retriever.retrieve_dense_only("unrelated", user_id=USER_A, knowledge_base_id=KB_A)
        self.assertEqual(result, [])
        self.assertTrue(retriever.last_observation["evidence_gap"])

    def test_fake_local_candidate_id_rejected(self):
        result = chunk(str(uuid4()), DOC_A, 0, "evidence")
        fact = {"used_candidate_id": "local:invented", "content": "fake"}
        self.assertIsNone(candidate_from_allowlist(fact["used_candidate_id"], [result]))

    def test_local_provenance_and_citation_are_deterministic(self):
        fact = {
            "id": "fact-local",
            "content": "本地事实",
            "source_kind": "local",
            "source_url": "local://forged/by/llm",
            "metadata": {
                "knowledge_base_id": KB_A,
                "document_id": DOC_A,
                "chunk_id": "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
                "filename": "白皮书.pdf",
                "page_start": 14,
                "page_end": 14,
                "section_path": ["市场", "规模"],
            },
        }
        resolver = CitationResolver({"facts": [fact]})
        source = resolver.source_for_evidence(fact)
        self.assertEqual(source["source_kind"], "local")
        self.assertIn(f"local://kb/{KB_A}/document/{DOC_A}", source["locator"])
        self.assertEqual(source["title"], "《白皮书.pdf》 · 第14页")
        self.assertEqual(resolver.source_for_evidence(fact), source)

    def test_local_source_does_not_pollute_web_citation(self):
        local = {
            "id": "local", "source_kind": "local",
            "metadata": {"knowledge_base_id": KB_A, "document_id": DOC_A,
                         "chunk_id": str(uuid4()), "filename": "a.pdf"},
        }
        web = {"id": "web", "source_url": "https://Example.com/report#fragment", "source_name": "Web"}
        resolver = CitationResolver({"facts": [local, web]})
        references = resolver.references_for(["local", "web"])
        self.assertEqual({item["source_kind"] for item in references}, {"local", "web"})
        self.assertTrue(next(item for item in references if item["source_kind"] == "web")["url"].startswith("https://"))

    def test_evaluation_metrics_and_three_modes(self):
        relevant = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"

        class StubRetriever:
            def retrieve_dense_only(self, query, **kwargs):
                return [{"chunk_id": "wrong", "document_id": DOC_B}, {"chunk_id": relevant, "document_id": DOC_A}]

            def retrieve_hybrid(self, query, apply_rerank=False, **kwargs):
                values = [{"chunk_id": relevant, "document_id": DOC_A}]
                return values

        metrics = RetrievalEvaluator(StubRetriever()).evaluate(
            [{"query": "q", "relevant_chunk_ids": [relevant], "relevant_document_ids": [DOC_A]}],
            user_id=USER_A,
            knowledge_base_id=KB_A,
            k=2,
        )
        self.assertEqual(set(metrics), {"dense_only", "hybrid", "hybrid_rerank"})
        self.assertEqual(metrics["dense_only"]["mrr"], 0.5)
        self.assertEqual(metrics["hybrid"]["recall_at_k"], 1.0)
        self.assertEqual(metrics["hybrid_rerank"]["ndcg_at_k"], 1.0)


if __name__ == "__main__":
    unittest.main()
