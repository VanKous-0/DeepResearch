# RAG Retrieval Benchmark V2

对当前 Local RAG 检索链路的大规模消融评测：**Dense-only / BM25-only / Hybrid /
Hybrid+gte-rerank-v2 / Hybrid+qwen3-rerank**，全部基于冻结知识库与冻结数据集。

## 目录结构

```text
benchmarks/rag_retrieval_v2/
├── COST_PROTECTION.md          # 成本保护规则（KB 冻结、禁止重摄入/重嵌入等）
├── corpus_audit.csv/.md        # 候选 PDF 确定性审计
├── kb_frozen.json              # 冻结 KB 指纹（31 文档 / 23,249 chunks）
├── benchmark_tenant_v2.json    # V2 租户与逐文档摄入状态
├── ingestion_v2_report.json    # 摄入报告（含 WEO 排除、一致性校验）
├── ingestion_anomalies.json    # WEO 失败/重试日志
├── dataset/
│   ├── candidate_dataset.jsonl # 307 条候选（LLM 生成 + 生成期审计）
│   ├── dataset_v2.jsonl        # 239 条冻结 Query-Gold
│   ├── dataset.sha256          # 冻结哈希（运行前强校验）
│   ├── dataset_meta.json       # 分布/审计统计
│   └── dataset_audit_report.md # 11 项确定性审计报告
├── results/                    # 5 模式原始结果 + 汇总/分组/bootstrap/失败案例/工程指标
├── scripts/
│   ├── common_v2.py            # 共享：领域分类/池过滤/审计函数/minhash/LLM 客户端
│   ├── build_dataset_v2.py     # 分层抽样 + LLM 生成候选
│   ├── audit_dataset_v2.py     # 11 项审计 + 平衡 + 冻结
│   ├── run_benchmark_v2.py     # 5 模式实验（embedding 缓存、逐条 fallback 记录）
│   ├── analyze_results_v2.py   # 指标聚合 + 分组 + paired bootstrap + failure cases
│   └── reranker_v2.py          # DashScope TextReRank 适配器（重试+失败记录）
├── benchmark_report_v2.md      # 正式实验报告（19 节）
└── README.md
```

## 复现命令

```bash
PY=/home/xie/miniconda3/envs/deepresearch311/bin/python
$PY benchmarks/rag_retrieval_v2/scripts/build_dataset_v2.py     # 候选 ~307
$PY benchmarks/rag_retrieval_v2/scripts/audit_dataset_v2.py     # 冻结 239
$PY benchmarks/rag_retrieval_v2/scripts/run_benchmark_v2.py     # 5 模式 × 239（~40 分钟）
$PY benchmarks/rag_retrieval_v2/scripts/analyze_results_v2.py   # 全部分析产物
```

## 核心结论（详见 benchmark_report_v2.md）

- **Hybrid 相对 Dense-only 无收益**：ΔMRR=−9.1pp（95% CI [−13.2, −5.3]，显著为负）；
  ΔRecall@8=−2.9pp（CI 跨 0）。BM25 通道噪声稀释 Dense 排序。
- **Reranker 显著改善排序**：qwen3-rerank R@8=0.870 / MRR=0.832（最优），gte-rerank-v2
  0.829 / 0.778；均优于 Dense-only 与 Hybrid。qwen3-rerank 全面优于 gte-rerank-v2。
- **生产问题**：DocMind 解析出 19% 的 OSS URL 垃圾 chunk（污染 BM25）；生产默认 reranker
  gte-rerank 本环境 403 静默降级；跨语言（中文 query×英文语料）BM25 失效。
