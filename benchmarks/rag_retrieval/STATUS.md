# Retrieval Benchmark — 状态：已完成 ✅

## 结论速览（详见 benchmark_report.md）

| 指标 (k=8, n=38) | dense_only | hybrid | hybrid_rerank(gte-rerank-v2) |
|---|---|---|---|
| Recall@8 | 0.8947 | **0.9474** | 0.9211 |
| MRR | 0.6829 | **0.7538** | 0.7456 |
| nDCG@8 | 0.7358 | **0.8018** | 0.7907 |
| 成功召回 | 34/38 | 36/38 | 35/38 |

- Hybrid 相对 Dense-only 有明确收益（无一条 query 退化），改善集中在
  numeric_factual 与 semantic_paraphrase，收益来自 BM25 的词面锚点补充召回。
- Reranker（gte-rerank-v2）整体无收益甚至有害（numeric 类退化），仅
  semantic 类 MRR 提升；与 reranker 对表格/条款文本的低偏好有关。
- 生产 reranker（gte-rerank）在本环境 403 静默降级（38/38 证据保留在
  results/reranker_fallback_production.json）——线上 rerank_enabled=true 时
  实际等于 hybrid，建议切换 gte-rerank-v2 或开通模型权限。

## 产物清单

- `dataset.jsonl`（38 条，sha256 冻结）+ `dataset_audit_report.md` + `dataset_meta.json`
- `results/dense_only.json`、`hybrid.json`、`hybrid_rerank.json`、`summary.json`、
  `reranker_fallback_production.json`
- `benchmark_report.md`（环境/配置/命令/原始指标/失败样本/局限）
- 脚本：`ingest_benchmark_kb.py`、`build_dataset.py`、`run_benchmark.py`、
  `benchmark_reranker.py`
- 基准租户：user `a97eda78-e6dc-48d6-a0e6-6aebaf612311`（rag_bench_user）、
  KB `d56c6481-8fdc-460d-aa28-aa78d44bf989`（rag_benchmark_kb）；
  4 文档 / 320 chunk（PG + Milvus 一致）

## 过程中处理的环境问题

1. DocMind 占位符密钥 → 用户补齐 → 未开通服务 → 用户开通 → 摄入成功。
2. 生产 reranker gte-rerank 403 → benchmark 本地 adapter（gte-rerank-v2）。
3. 摄入脚本 document 状态投影 bug → 已修复并校正（仅 benchmark 自有行）。
4. 数据集 3 轮人工复核：6 个 chunk 黑名单、2 条自动剔除，最终 38 条。

生产代码零修改；现有业务数据未触碰。
