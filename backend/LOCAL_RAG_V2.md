# Local RAG V2 architecture and migration

## Runtime flow

```text
Authenticated Research API
  -> ownership lookup (PostgreSQL knowledge_bases.id + user_id)
  -> trusted ResearchState {user_id, knowledge_base_id}
  -> DeepScout
       -> dense_search_v2 (Milvus knowledge_chunks_v2, tenant expression)
       -> OkapiBM25 (PostgreSQL knowledge_chunks_v2 corpus, same tenant)
       -> reciprocal_rank_fusion
       -> DashScopeReranker (fallback: fused order)
       -> diversity selection
       -> neighbour expansion from PostgreSQL
  -> candidate-ID fact allowlist
  -> fact metadata {KB -> document -> hit chunk -> page/section}
  -> SectionContextBuilder
  -> CitationResolver (web URL or deterministic local:// locator)
  -> deterministic report assembly
```

The LangGraph topology is unchanged. Only `user_id` and `knowledge_base_id` were
added to state so local retrieval can carry an already-authorized tenant scope.

## Storage identities and schema

PostgreSQL UUIDs are the storage identities for knowledge bases and documents.
A chunk UUID is UUIDv5(document UUID, chunk index + content hash + layout ID), so
same-name documents do not collide. KB/display-name changes never change storage
identity.

`knowledge_chunks_v2` stores: chunk/document/KB/user IDs, filename/type, chunk
index, page range, heading and section path, original and retrieval content,
content hash, previous/next chunk IDs, parent section ID, and layout block ID.
Only `retrieval_content` is embedded; citations and evidence use
`original_content`.

Milvus has a separate `knowledge_chunks_v2` collection containing the dense
vector and canonical metadata. The deployed Milvus 2.3.3 predates maintainable
native BM25, so lexical recall is real Okapi BM25 over the tenant-filtered
PostgreSQL corpus. It is not a dense-search alias.

## Safe migration

Existing name-based Milvus collections are left untouched. The application never
drops them automatically. Existing documents must be re-indexed to populate the
new PostgreSQL table and V2 Milvus collection because legacy rows lack stable DB
document IDs, user IDs, original/retrieval content separation, page/section data,
and neighbor identities.

Before re-indexing, back up Milvus volumes and PostgreSQL. Re-upload or run a
future explicit batch migration one KB at a time, validate V2 chunk counts, then
switch research clients to `knowledge_base_id`. Do not delete legacy collections
until reports and document chunk views have been verified. Rollback consists of
disabling local V2 use and retaining those legacy collections; the V2 rollout
never mutates them.

## Evaluation

Dataset rows use:

```json
{"query":"...","relevant_chunk_ids":["..."],"relevant_document_ids":["..."]}
```

Run:

```bash
PYTHONPATH=backend/app python backend/app/scripts/evaluate_local_rag_v2.py \
  dataset.jsonl --user-id <uuid> --knowledge-base-id <uuid> -k 10
```

The harness reports Recall@K, MRR, nDCG@K, and Document Recall@K for
`dense_only`, `hybrid`, and `hybrid_rerank`. No performance claim is made without
a real labeled dataset.
