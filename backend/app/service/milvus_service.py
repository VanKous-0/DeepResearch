
"""Milvus 向量存储服务"""
import json
import os
from typing import List, Dict, Any, Optional
from uuid import UUID
from pymilvus import (
    connections,
    Collection,
    CollectionSchema,
    FieldSchema,
    DataType,
    utility,
)


class MilvusService:
    """Milvus 向量存储服务"""

    V2_COLLECTION = "knowledge_chunks_v2"

    def __init__(self):
        self.host = os.getenv("MILVUS_HOST", "localhost")
        self.port = int(os.getenv("MILVUS_PORT", "19530"))
        self.vector_dim = 1024  # text-embedding-v4 维度
        self._connect()

    def _connect(self):
        """连接到 Milvus"""
        try:
            connections.connect(
                alias="default",
                host=self.host,
                port=self.port,
            )
            print(f"已连接到 Milvus: {self.host}:{self.port}")
        except Exception as e:
            print(f"连接 Milvus 失败: {e}")
            raise

    def create_collection(self, collection_name: str) -> Collection:
        """
        创建集合（如果不存在）

        Args:
            collection_name: 集合名称

        Returns:
            Collection 对象
        """
        # 检查集合是否存在
        if utility.has_collection(collection_name):
            print(f"集合 {collection_name} 已存在")
            collection = Collection(collection_name)
            collection.load()
            return collection

        # 定义字段
        fields = [
            FieldSchema(name="id", dtype=DataType.VARCHAR, is_primary=True, max_length=64),
            FieldSchema(name="doc_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="kb_id", dtype=DataType.VARCHAR, max_length=128),
            FieldSchema(name="filename", dtype=DataType.VARCHAR, max_length=512),
            FieldSchema(name="content", dtype=DataType.VARCHAR, max_length=65535),
            FieldSchema(name="chunk_index", dtype=DataType.INT64),
            FieldSchema(name="vector", dtype=DataType.FLOAT_VECTOR, dim=self.vector_dim),
        ]

        schema = CollectionSchema(fields=fields, description=f"Knowledge base: {collection_name}")
        collection = Collection(name=collection_name, schema=schema)

        # 创建索引
        index_params = {
            "metric_type": "COSINE",
            "index_type": "IVF_FLAT",
            "params": {"nlist": 128},
        }
        collection.create_index(field_name="vector", index_params=index_params)

        # 加载集合到内存
        collection.load()

        print(f"集合 {collection_name} 创建成功")
        return collection

    def insert_documents(
        self,
        collection_name: str,
        documents: List[Dict[str, Any]],
    ) -> int:
        """
        插入文档

        Args:
            collection_name: 集合名称
            documents: 文档列表，每个文档包含:
                - id: 文档ID
                - doc_id: 原始文档ID
                - kb_id: 知识库ID
                - filename: 文件名
                - content: 文本内容
                - chunk_index: 切片索引
                - vector: 向量

        Returns:
            插入的文档数量
        """
        collection = self.create_collection(collection_name)

        # 准备数据
        ids = [doc["id"] for doc in documents]
        doc_ids = [doc["doc_id"] for doc in documents]
        kb_ids = [doc["kb_id"] for doc in documents]
        filenames = [doc["filename"] for doc in documents]
        contents = [doc["content"][:65535] for doc in documents]  # 截断过长内容
        chunk_indices = [doc["chunk_index"] for doc in documents]
        vectors = [doc["vector"] for doc in documents]

        # 插入数据
        data = [ids, doc_ids, kb_ids, filenames, contents, chunk_indices, vectors]
        collection.insert(data)
        collection.flush()

        print(f"成功插入 {len(documents)} 条文档到 {collection_name}")
        return len(documents)

    def search(
        self,
        collection_name: str,
        query_vector: List[float],
        top_k: int = 5,
        kb_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        向量搜索

        Args:
            collection_name: 集合名称
            query_vector: 查询向量
            top_k: 返回结果数量
            kb_id: 知识库ID（可选，用于过滤）

        Returns:
            搜索结果列表
        """
        if not utility.has_collection(collection_name):
            print(f"集合 {collection_name} 不存在")
            return []

        collection = Collection(collection_name)
        collection.load()

        # 构建过滤表达式
        expr = f'kb_id == "{kb_id}"' if kb_id else None

        # 搜索参数
        search_params = {
            "metric_type": "COSINE",
            "params": {"nprobe": 10},
        }

        results = collection.search(
            data=[query_vector],
            anns_field="vector",
            param=search_params,
            limit=top_k,
            expr=expr,
            output_fields=["id", "doc_id", "kb_id", "filename", "content", "chunk_index"],
        )

        # 格式化结果
        formatted_results = []
        for hits in results:
            for hit in hits:
                formatted_results.append({
                    "id": hit.entity.get("id"),
                    "doc_id": hit.entity.get("doc_id"),
                    "kb_id": hit.entity.get("kb_id"),
                    "filename": hit.entity.get("filename"),
                    "content": hit.entity.get("content"),
                    "chunk_index": hit.entity.get("chunk_index"),
                    "score": hit.score,
                })

        return formatted_results

    def delete_by_doc_id(self, collection_name: str, doc_id: str) -> bool:
        """
        根据文档ID删除所有相关切片

        Args:
            collection_name: 集合名称
            doc_id: 文档ID

        Returns:
            是否成功
        """
        if not utility.has_collection(collection_name):
            return True

        try:
            collection = Collection(collection_name)
            expr = f'doc_id == "{doc_id}"'
            collection.delete(expr)
            print(f"已删除文档 {doc_id} 的所有切片")
            return True
        except Exception as e:
            print(f"删除文档失败: {e}")
            return False

    def delete_collection(self, collection_name: str) -> bool:
        """
        删除集合

        Args:
            collection_name: 集合名称

        Returns:
            是否成功
        """
        try:
            if utility.has_collection(collection_name):
                utility.drop_collection(collection_name)
                print(f"集合 {collection_name} 已删除")
            return True
        except Exception as e:
            print(f"删除集合失败: {e}")
            return False

    def get_collection_stats(self, collection_name: str) -> Dict[str, Any]:
        """
        获取集合统计信息

        Args:
            collection_name: 集合名称

        Returns:
            统计信息
        """
        if not utility.has_collection(collection_name):
            return {"exists": False}

        collection = Collection(collection_name)
        return {
            "exists": True,
            "name": collection_name,
            "num_entities": collection.num_entities,
        }

    def get_chunks_by_filename(
        self,
        collection_name: str,
        filename: str,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        """
        根据文件名获取所有切片

        Args:
            collection_name: 集合名称
            filename: 文件名
            limit: 最大返回数量

        Returns:
            切片列表
        """
        if not utility.has_collection(collection_name):
            print(f"集合 {collection_name} 不存在")
            return []

        try:
            collection = Collection(collection_name)
            collection.load()

            # 查询表达式
            expr = f'filename == "{filename}"'

            results = collection.query(
                expr=expr,
                output_fields=["id", "doc_id", "kb_id", "filename", "content", "chunk_index"],
                limit=limit,
            )

            # 按 chunk_index 排序
            results.sort(key=lambda x: x.get("chunk_index", 0))

            return results
        except Exception as e:
            print(f"查询切片失败: {e}")
            return []


    def create_v2_collection(self) -> Collection:
        """Create V2 collection without touching legacy collections."""
        name = self.V2_COLLECTION
        if utility.has_collection(name):
            collection = Collection(name)
            collection.load()
            return collection
        fields = [
            FieldSchema(name="chunk_id", dtype=DataType.VARCHAR, is_primary=True, max_length=64),
            FieldSchema(name="document_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="knowledge_base_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="user_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="filename", dtype=DataType.VARCHAR, max_length=512),
            FieldSchema(name="file_type", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="chunk_index", dtype=DataType.INT64),
            FieldSchema(name="page_start", dtype=DataType.INT64),
            FieldSchema(name="page_end", dtype=DataType.INT64),
            FieldSchema(name="heading", dtype=DataType.VARCHAR, max_length=2048),
            FieldSchema(name="section_path", dtype=DataType.VARCHAR, max_length=8192),
            FieldSchema(name="original_content", dtype=DataType.VARCHAR, max_length=65535),
            FieldSchema(name="retrieval_content", dtype=DataType.VARCHAR, max_length=65535),
            FieldSchema(name="content_hash", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="previous_chunk_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="next_chunk_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="parent_section_id", dtype=DataType.VARCHAR, max_length=64),
            FieldSchema(name="vector", dtype=DataType.FLOAT_VECTOR, dim=self.vector_dim),
        ]
        collection = Collection(
            name=name,
            schema=CollectionSchema(fields=fields, description="Local RAG V2 dense chunks"),
        )
        collection.create_index(
            field_name="vector",
            index_params={
                "metric_type": "COSINE",
                "index_type": "IVF_FLAT",
                "params": {"nlist": 128},
            },
        )
        collection.load()
        return collection

    def insert_chunks_v2(self, chunks: List[Dict[str, Any]]) -> int:
        """Insert canonical V2 chunks with mandatory tenant identity."""
        if not chunks:
            return 0
        required = {
            "chunk_id", "document_id", "knowledge_base_id", "user_id",
            "filename", "chunk_index", "original_content", "retrieval_content",
            "content_hash", "vector",
        }
        for chunk in chunks:
            missing = required.difference(chunk)
            if missing:
                raise ValueError(f"missing V2 chunk fields: {sorted(missing)}")
            UUID(str(chunk["document_id"]))
            UUID(str(chunk["knowledge_base_id"]))
            UUID(str(chunk["user_id"]))
        collection = self.create_v2_collection()
        fields = [
            "chunk_id", "document_id", "knowledge_base_id", "user_id", "filename",
            "file_type", "chunk_index", "page_start", "page_end", "heading",
            "section_path", "original_content", "retrieval_content", "content_hash",
            "previous_chunk_id", "next_chunk_id", "parent_section_id", "vector",
        ]
        data = []
        for field in fields:
            values = []
            for chunk in chunks:
                value = chunk.get(field)
                if field in {"page_start", "page_end"}:
                    value = int(value) if value is not None else -1
                elif field == "section_path":
                    value = json.dumps(value or [], ensure_ascii=False)
                elif field not in {"chunk_index", "vector"}:
                    value = str(value or "")
                if field in {"original_content", "retrieval_content"}:
                    value = value[:65535]
                values.append(value)
            data.append(values)
        collection.insert(data)
        collection.flush()
        return len(chunks)

    @staticmethod
    def _canonical_tenant_ids(user_id: str, knowledge_base_id: str) -> tuple[str, str]:
        return str(UUID(str(user_id))), str(UUID(str(knowledge_base_id)))

    @staticmethod
    def _format_v2_entity(entity: Any, score: Optional[float] = None) -> Dict[str, Any]:
        get = entity.get
        try:
            section_path = json.loads(get("section_path") or "[]")
        except (TypeError, ValueError, json.JSONDecodeError):
            section_path = []
        page_start = get("page_start")
        page_end = get("page_end")
        value = {
            "chunk_id": get("chunk_id"),
            "document_id": get("document_id"),
            "knowledge_base_id": get("knowledge_base_id"),
            "user_id": get("user_id"),
            "filename": get("filename"),
            "file_type": get("file_type"),
            "chunk_index": get("chunk_index"),
            "page_start": None if page_start == -1 else page_start,
            "page_end": None if page_end == -1 else page_end,
            "heading": get("heading"),
            "section_path": section_path,
            "original_content": get("original_content"),
            "retrieval_content": get("retrieval_content"),
            "content_hash": get("content_hash"),
            "previous_chunk_id": get("previous_chunk_id"),
            "next_chunk_id": get("next_chunk_id"),
            "parent_section_id": get("parent_section_id"),
        }
        if score is not None:
            value["dense_score"] = score
        return value

    def dense_search_v2(
        self,
        *,
        query_vector: List[float],
        user_id: str,
        knowledge_base_id: str,
        top_k: int = 25,
    ) -> List[Dict[str, Any]]:
        """Dense search that cannot run without both tenant constraints."""
        user_id, knowledge_base_id = self._canonical_tenant_ids(user_id, knowledge_base_id)
        if not utility.has_collection(self.V2_COLLECTION):
            return []
        collection = Collection(self.V2_COLLECTION)
        collection.load()
        fields = [
            "chunk_id", "document_id", "knowledge_base_id", "user_id", "filename",
            "file_type", "chunk_index", "page_start", "page_end", "heading",
            "section_path", "original_content", "retrieval_content", "content_hash",
            "previous_chunk_id", "next_chunk_id", "parent_section_id",
        ]
        expression = (
            f'user_id == "{user_id}" and knowledge_base_id == "{knowledge_base_id}"'
        )
        results = collection.search(
            data=[query_vector],
            anns_field="vector",
            param={"metric_type": "COSINE", "params": {"nprobe": 10}},
            limit=top_k,
            expr=expression,
            output_fields=fields,
        )
        return [
            self._format_v2_entity(hit.entity, hit.score)
            for hits in results for hit in hits
        ]

    def delete_document_v2(
        self, *, user_id: str, knowledge_base_id: str, document_id: str
    ) -> bool:
        user_id, knowledge_base_id = self._canonical_tenant_ids(user_id, knowledge_base_id)
        document_id = str(UUID(str(document_id)))
        if not utility.has_collection(self.V2_COLLECTION):
            return True
        try:
            Collection(self.V2_COLLECTION).delete(
                f'user_id == "{user_id}" and knowledge_base_id == "{knowledge_base_id}" '
                f'and document_id == "{document_id}"'
            )
            return True
        except Exception as exc:
            print(f"删除 V2 文档向量失败: {exc}")
            return False


# 单例实例
_milvus_service: Optional[MilvusService] = None


def get_milvus_service() -> MilvusService:
    """获取 Milvus 服务单例"""
    global _milvus_service
    if _milvus_service is None:
        _milvus_service = MilvusService()
    return _milvus_service
