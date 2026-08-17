# Local RAG Retrieval Benchmark

对 `backend/app/service/local_rag` 检索链路做客观的离线消融评测：
**Dense-only vs Dense+BM25+RRF vs Dense+BM25+RRF+Reranker**。

- 数据集由已摄入的真实知识库 chunk 自动构造（LLM 辅助生成 query + 确定性审计 + sha256 冻结），不根据检索结果反向修改。
- 全部指标来自实际运行；失败样本与局限如实记录在 `benchmark_report.md`。
- 不修改任何生产代码；benchmark 使用独立的 `rag_bench_user` / `rag_benchmark_kb` 租户。

## 目录

```text
benchmarks/rag_retrieval/
├── ingest_benchmark_kb.py   # 离线摄入：data/*.pdf -> DocMind -> PG -> Milvus（幂等）
├── build_dataset.py         # 抽样 + LLM query 生成 + 审计 + 人工复核黑名单 + 冻结 dataset.jsonl
├── run_benchmark.py         # 三模式消融 + 指标 + per-query 明细（校验数据集哈希）
├── benchmark_reranker.py    # benchmark 本地 reranker adapter（gte-rerank-v2，经生产注入点）
├── dataset.jsonl            # 冻结数据集（生成物）
├── dataset.jsonl.sha256     # 冻结哈希（run_benchmark.py 运行前校验）
├── dataset_meta.json        # 语料/数据集元信息
├── dataset_audit_report.md  # 词面重合/泄漏/重复检测 + 人工复核黑名单
├── benchmark_tenant.json    # 摄入脚本输出的租户 ID
├── results/
│   ├── dense_only.json      # 模式 A 原始结果
│   ├── hybrid.json          # 模式 B 原始结果
│   ├── hybrid_rerank.json   # 模式 C 原始结果（gte-rerank-v2 adapter）
│   ├── reranker_fallback_production.json  # 生产 reranker 403 静默降级的实测证据
│   └── summary.json         # 汇总对比
├── benchmark_report.md      # 最终分析报告
└── README.md
```

## 复现步骤

```bash
# 0) 依赖：conda env deepresearch311（Python 3.11），服务端 docker compose up -d
#    需要 backend/.env 中配置 DASHSCOPE_API_KEY（embedding/rerank/LLM）与
#    DOCMIND_ACCESS_KEY_ID/SECRET（文档解析）

# 1) 摄入 4 个 PDF 到 benchmark 专用租户（PG + Milvus）
/home/xie/miniconda3/envs/deepresearch311/bin/python benchmarks/rag_retrieval/ingest_benchmark_kb.py

# 2) 构造并冻结数据集（30~50 条，4 类 query_type）
/home/xie/miniconda3/envs/deepresearch311/bin/python benchmarks/rag_retrieval/build_dataset.py

# 3) 运行三模式消融（k=8）
/home/xie/miniconda3/envs/deepresearch311/bin/python benchmarks/rag_retrieval/run_benchmark.py

# 模式 C 的 reranker：默认用 benchmark 本地 adapter（gte-rerank-v2，生产默认
# gte-rerank 在本环境 403）；如需复现生产降级行为：
# /home/xie/miniconda3/envs/deepresearch311/bin/python \
#     benchmarks/rag_retrieval/run_benchmark.py --reranker production

# 4) 查看汇总
cat benchmarks/rag_retrieval/results/summary.json
```

## 评测口径

- 三个模式共享同一冻结数据集与同一 `final_top_k=8`，调用生产 `LocalRAGRetriever`
  的公开入口（`retrieve_dense_only` / `retrieve_hybrid(apply_rerank=False/True)`）。
- 指标按最终返回列表（含 diversity 与 neighbor expansion 之后）中的
  `hit_chunk_id` 计算：Recall@8 / MRR / nDCG@8 / Document Recall@8。
- Neighbor Expansion 的 `context_chunk_ids` 只作信息性 context recall，不参与核心对比。
- `dataset.jsonl` 的 sha256 在运行前校验，数据集一经冻结不允许修改。
