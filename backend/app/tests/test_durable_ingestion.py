"""Crash/recovery tests for durable Local RAG V2 ingestion."""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import Column, String, create_engine
from sqlalchemy.dialects.postgresql import UUID as SQLUUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import declarative_base, relationship, sessionmaker


APP_ROOT = Path(__file__).resolve().parents[1]
Base = declarative_base()

core_package = types.ModuleType("core")
core_package.__path__ = []
@compiles(SQLUUID, "sqlite")
def compile_postgres_uuid_for_sqlite(_type, _compiler, **_kwargs):
    return "CHAR(32)"


core_database = types.ModuleType("core.database")
core_database.Base = Base
sys.modules["core"] = core_package
sys.modules["core.database"] = core_database


class User(Base):
    __tablename__ = "users"
    id = Column(SQLUUID(as_uuid=True), primary_key=True)
    knowledge_bases = relationship("KnowledgeBase", back_populates="user")
    documents = relationship("Document", back_populates="user")


models_package = types.ModuleType("models")
models_package.__path__ = [str(APP_ROOT / "models")]
sys.modules["models"] = models_package


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


knowledge_module = load("models.knowledge", APP_ROOT / "models" / "knowledge.py")
Document = knowledge_module.Document
DocumentIngestionOperation = knowledge_module.DocumentIngestionOperation
KnowledgeBase = knowledge_module.KnowledgeBase
KnowledgeChunk = knowledge_module.KnowledgeChunk

local_root = APP_ROOT / "service" / "local_rag"
local_package = types.ModuleType("durable_ingestion_test_pkg")
local_package.__path__ = [str(local_root)]
sys.modules["durable_ingestion_test_pkg"] = local_package
load("durable_ingestion_test_pkg.ingestion", local_root / "ingestion.py")
ingestion = load(
    "durable_ingestion_test_pkg.ingestion_service",
    local_root / "ingestion_service.py",
)

IngestionStatus = ingestion.IngestionStatus
rebuild_document_index = ingestion.rebuild_document_index
resume_document_ingestion = ingestion.resume_document_ingestion

USER_A = UUID("11111111-1111-4111-8111-111111111111")
USER_B = UUID("22222222-2222-4222-8222-222222222222")
KB_A = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
DOC_A = UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd")
CHUNK_A = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


class FakeDocMind:
    def __init__(self, *, submit_result="task-new", status="success"):
        self.submit_result = submit_result
        self.status = status
        self.submit_calls = []
        self.query_calls = []
        self.get_calls = []

    def submit_job(self, file_path, file_name):
        self.submit_calls.append((file_path, file_name))
        return self.submit_result

    def query_status(self, task_id):
        self.query_calls.append(task_id)
        return {"Status": self.status}

    def get_result(self, task_id, layout_num=0, layout_step_size=10):
        self.get_calls.append((task_id, layout_num, layout_step_size))
        if layout_num:
            return None
        return SimpleNamespace(layouts=[{
            "markdownContent": "# 标题\ncanonical content",
            "pageNum": 1,
            "id": "layout-1",
        }])


class FakeMilvus:
    def __init__(self, fail_insert_times=0):
        self.fail_insert_times = fail_insert_times
        self.delete_calls = []
        self.insert_calls = []

    def delete_document_v2(self, **scope):
        self.delete_calls.append(scope)
        return True

    def insert_chunks_v2(self, chunks):
        self.insert_calls.append([dict(chunk) for chunk in chunks])
        if self.fail_insert_times:
            self.fail_insert_times -= 1
            raise RuntimeError("planned Milvus insert crash")
        return len(chunks)


def embedder(texts):
    return [[0.1, 0.2] for _ in texts]


class DurableIngestionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.db.add_all([User(id=USER_A), User(id=USER_B)])
        self.db.add(KnowledgeBase(id=KB_A, user_id=USER_A, name="tenant A"))
        self.db.add(Document(
            id=DOC_A,
            knowledge_base_id=KB_A,
            user_id=USER_A,
            filename="report.pdf",
            file_type="pdf",
            file_path="/tmp/report.pdf",
        ))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def operation(self, status, *, task_id="task-existing", attempts=1):
        value = DocumentIngestionOperation(
            document_id=DOC_A,
            knowledge_base_id=KB_A,
            user_id=USER_A,
            status=status,
            external_task_id=task_id,
            attempt_count=attempts,
        )
        self.db.add(value)
        self.db.commit()
        return value

    def canonical_chunk(self):
        self.db.add(KnowledgeChunk(
            id=CHUNK_A,
            document_id=DOC_A,
            knowledge_base_id=KB_A,
            user_id=USER_A,
            filename="report.pdf",
            file_type="pdf",
            chunk_index=0,
            page_start=2,
            page_end=2,
            heading="heading",
            section_path=["heading"],
            original_content="canonical",
            retrieval_content="Document: report.pdf\n\ncanonical",
            content_hash="a" * 64,
            previous_chunk_id="",
            next_chunk_id="",
            parent_section_id="section-1",
            block_id="block-1",
        ))
        self.db.commit()

    def resume(self, docmind, milvus, **scope):
        values = {
            "file_path": "/tmp/report.pdf",
            "file_name": "report.pdf",
            "file_type": "pdf",
            "document_id": str(DOC_A),
            "knowledge_base_id": str(KB_A),
            "user_id": str(USER_A),
            "db": self.db,
            "docmind_service": docmind,
            "embedder": embedder,
            "milvus": milvus,
            "docmind_poll_interval": 0,
            "docmind_max_wait": 0,
        }
        values.update(scope)
        return resume_document_ingestion(**values)

    def current_operation(self):
        return self.db.query(DocumentIngestionOperation).one()

    def test_persisted_task_id_is_reused_after_restart(self):
        self.operation(IngestionStatus.DOCMIND_RUNNING)
        docmind = FakeDocMind(status="success")
        result = self.resume(docmind, FakeMilvus())
        self.assertTrue(result["success"])
        self.assertEqual(docmind.submit_calls, [])
        self.assertEqual(docmind.query_calls, ["task-existing"])
        self.assertEqual(self.current_operation().status, IngestionStatus.INDEXED)

    def test_docmind_done_reuses_result_without_submit(self):
        self.operation(IngestionStatus.DOCMIND_DONE)
        docmind = FakeDocMind()
        result = self.resume(docmind, FakeMilvus())
        self.assertTrue(result["success"])
        self.assertEqual(docmind.submit_calls, [])
        self.assertEqual(docmind.query_calls, [])
        self.assertEqual(docmind.get_calls[0][0], "task-existing")
        self.assertEqual(self.db.query(KnowledgeChunk).count(), 1)

    def test_milvus_failure_keeps_canonical_chunks_and_index_pending(self):
        self.operation(IngestionStatus.DOCMIND_DONE)
        result = self.resume(FakeDocMind(), FakeMilvus(fail_insert_times=1))
        operation = self.current_operation()
        self.assertFalse(result["success"])
        self.assertEqual(operation.status, IngestionStatus.INDEX_PENDING)
        self.assertIn("planned Milvus", operation.last_error)
        self.assertEqual(self.db.query(KnowledgeChunk).count(), 1)

    def test_index_pending_rebuilds_only_from_postgres(self):
        self.operation(IngestionStatus.INDEX_PENDING)
        self.canonical_chunk()
        docmind = FakeDocMind()
        milvus = FakeMilvus()
        result = self.resume(docmind, milvus)
        self.assertTrue(result["success"])
        self.assertEqual(docmind.submit_calls, [])
        self.assertEqual(docmind.query_calls, [])
        self.assertEqual(docmind.get_calls, [])
        self.assertEqual(len(milvus.delete_calls), 1)
        self.assertEqual(milvus.insert_calls[0][0]["chunk_id"], CHUNK_A)
        self.assertEqual(self.current_operation().status, IngestionStatus.INDEXED)

    def test_partial_milvus_rebuild_retries_whole_document(self):
        self.operation(IngestionStatus.INDEX_PENDING)
        self.canonical_chunk()
        milvus = FakeMilvus(fail_insert_times=1)
        first = self.resume(FakeDocMind(), milvus)
        self.assertFalse(first["success"])
        self.assertEqual(self.current_operation().status, IngestionStatus.INDEX_PENDING)
        second = self.resume(FakeDocMind(), milvus)
        self.assertTrue(second["success"])
        self.assertEqual(len(milvus.delete_calls), 2)
        self.assertEqual(len(milvus.insert_calls), 2)
        self.assertEqual(self.current_operation().status, IngestionStatus.INDEXED)

    def test_indexed_resume_is_noop(self):
        self.operation(IngestionStatus.INDEXED)
        self.canonical_chunk()
        docmind = FakeDocMind()
        milvus = FakeMilvus()
        embedded = []

        def observing_embedder(texts):
            embedded.append(texts)
            return embedder(texts)

        result = resume_document_ingestion(
            file_path="/tmp/report.pdf",
            file_name="report.pdf",
            file_type="pdf",
            document_id=str(DOC_A),
            knowledge_base_id=str(KB_A),
            user_id=str(USER_A),
            db=self.db,
            docmind_service=docmind,
            embedder=observing_embedder,
            milvus=milvus,
            docmind_max_wait=0,
        )
        self.assertTrue(result["success"])
        self.assertEqual(docmind.submit_calls, [])
        self.assertEqual(docmind.query_calls, [])
        self.assertEqual(docmind.get_calls, [])
        self.assertEqual(embedded, [])
        self.assertEqual(milvus.delete_calls, [])
        self.assertEqual(milvus.insert_calls, [])

    def test_wrong_tenant_cannot_resume_document(self):
        self.operation(IngestionStatus.DOCMIND_RUNNING)
        docmind = FakeDocMind()
        result = self.resume(docmind, FakeMilvus(), user_id=str(USER_B))
        self.assertFalse(result["success"])
        self.assertIsNone(result["operation_id"])
        self.assertEqual(docmind.submit_calls, [])
        self.assertEqual(self.current_operation().status, IngestionStatus.DOCMIND_RUNNING)
        with self.assertRaises(LookupError):
            rebuild_document_index(
                user_id=str(USER_B),
                knowledge_base_id=str(KB_A),
                document_id=str(DOC_A),
                db=self.db,
                embedder=embedder,
                milvus=FakeMilvus(),
            )


    def test_retry_reuses_operation_id_and_increments_attempt(self):
        first_docmind = FakeDocMind(submit_result=None)
        first = self.resume(first_docmind, FakeMilvus())
        self.assertEqual(first["status"], IngestionStatus.PENDING)
        operation_id = first["operation_id"]
        self.assertEqual(first["attempt_count"], 1)

        second_docmind = FakeDocMind(submit_result="task-two", status="running")
        second = self.resume(second_docmind, FakeMilvus())
        self.assertEqual(second["operation_id"], operation_id)
        self.assertEqual(second["status"], IngestionStatus.DOCMIND_RUNNING)
        self.assertEqual(second["attempt_count"], 2)
        self.assertEqual(self.db.query(DocumentIngestionOperation).count(), 1)


if __name__ == "__main__":
    unittest.main()
