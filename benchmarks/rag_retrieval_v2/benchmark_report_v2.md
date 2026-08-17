# RAG Retrieval Benchmark V2 — 正式实验报告

> 全部指标来自真实运行（239 条冻结 Query × 5 组实验）；无任何伪造、修饰或选择性汇报。
> 冻结 KB 指纹与数据集 SHA256 在实验前校验，实验后未改动任何数据。
> 结论与假设不符时如实报告。

---

## 1. Abstract / 实验摘要

在冻结的 Benchmark V2 知识库（31 文档 / 23,249 chunks，PG 与 Milvus 逐文档一致）上，对
239 条冻结 Query-Gold 执行 5 组消融（Dense-only / BM25-only / Hybrid / Hybrid+gte-rerank-v2 /
Hybrid+qwen3-rerank，k=8，同配置）。

**核心结论（与 V1 小语料结论部分相反）：**
- **H1 不成立**：在当前生产配置下，Hybrid（Dense+BM25+RRF）整体**不如** Dense-only——
  ΔRecall@8 = **−2.9pp**（95% CI [−6.7, +0.8]，跨 0），ΔMRR = **−9.1pp**（95% CI [−13.2, −5.3]，显著为负）。
  原因：BM25 通道在大规模、多语言语料上注入噪声（hybrid top-8 中 34% 为 BM25-only 候选，
  其中 20% 是被 OSS URL 垃圾污染的 chunk），RRF 等权融合稀释了 Dense 的高质量排序。
- **H3 强成立**：两个 Reranker 都显著改善排序与召回，且**修复**了 V1 观察到的 numeric/table
  退化（该退化未在 V2 复现，属小样本噪声）。gte-rerank-v2：ΔR@8=+7.1pp、ΔMRR=+16.1pp vs Hybrid；
  qwen3-rerank：ΔR@8=+11.3pp、ΔMRR=+21.4pp vs Hybrid。
- **H4 成立**：qwen3-rerank 全面优于 gte-rerank-v2（R@8 0.870 vs 0.829；MRR 0.832 vs 0.778），
  在 numeric_factual（0.957 vs 0.894）与 table_clause（0.886 vs 0.771）差异最大。

## 2. 实验目的（H1~H4）

- **H1**：Hybrid Retrieval（Dense+BM25+RRF）是否相较 Dense-only 有稳定收益？
- **H2**：Hybrid 的收益集中在哪些 Query 类型与产业领域？
- **H3**：Reranker 是否进一步改善排序？V1 中 gte-rerank-v2 对 numeric/table 的退化是否在大语料上复现？
- **H4**：gte-rerank-v2 与 qwen3-rerank 是否存在明显差异？

## 3. 被测系统

当前 Local RAG 检索链路（`backend/app/service/local_rag/retrieval.py`，生产代码零修改）：

```
Query
 → Dense:  generate_embedding(text-embedding-v4, 1024d)
           → Milvus dense_search_v2 (knowledge_chunks_v2, COSINE+IVF_FLAT nprobe=10, top_k=25)
           → 过滤 min_dense_score=0.25
 → BM25:   生产 OkapiBM25（k1=1.5, b=0.75；PG knowledge_chunks_v2 语料，top_k=25）
           → 过滤 min_bm25_score=0.05
 → RRF:    reciprocal_rank_fusion(rrf_k=60, pool=40)
 → Reranker(可选): DashScope TextReRank（生产默认 gte-rerank 在本环境 403，benchmark 注入
           gte-rerank-v2 / qwen3-rerank）
 → Diversity: per_document_limit=3, content_hash 去重, 相邻 chunk 抑制
 → Neighbor Expansion: context_window=1, char_budget=6000（仅信息性指标，不计入主对比）
```

## 4. Corpus

- 冻结文档：**31**（32 候选 − 合集摘要 − WEO 排除，详见异常说明）
- Chunks：PostgreSQL **23,249** = Milvus **23,249**（逐文档校验一致）
- 冻结指纹：`56c68a373c39d569e692f773e555a6ec511523ab8234834838b542b3fa46ae18`（`kb_frozen.json`）
- 租户：`rag_bench_v2_user` / `rag_benchmark_v2_kb`（`bcc9d2c0-21de-4923-9562-9f8d3ff87c67`）
- 领域分布（按标题确定性分类）：

| 领域 | 文档数 | chunks | 说明 |
|---|---:|---:|---|
| ai_digital | 12 | 13,153 | 云计算/算力/AI 报告 + Stanford AI Index 2025/2026、WIPO |
| energy | 3 | 5,813 | IEA Electricity 2026 / Critical Minerals / IRENA |
| manufacturing | 2 | 717 | 智能工厂、制造业数字化转型 |
| automotive_mobility | 2 | 310 | 智能网联汽车、低空产业 |
| medical_health | 1 | 209 | 智能化医疗装备 |
| frontier_digital_economy | 11 | 3,047 | 量子/光子/脑机/数字消费/终端等信通院系列 |

- 中英文分布：ai_digital 含 3 份英文报告（ai_index_report_2026、hai_ai_index_report_2025、wipo），
  energy 3 份全英文；其余为中文。约 53% chunks 为英文、47% 为中文（按 CJK 比例估计）。
- **已知异常（如实披露）**：
  1. `WorldEnergyOutlook2025.pdf` 因单个超大表格 chunk 超 Milvus VARCHAR 字节上限，按用户决策
     排除（不重建），已记录于 `ingestion_anomalies.json`。
  2. **DocMind 解析污染**：23,249 chunks 中有 **4,406（19.0%）** 含有签名的 OSS URL 垃圾文本
     （`x-oss-process`/`security-token`/`Signature=` 等），遍布全部 31 个文档，英文报告最严重
     （ai_index_report_2026 1,367、hai_ai_index 886、IRENA 387）。该污染是冻结语料的一部分，
     基准按原样运行；数据集构建时将其排除出 gold 候选（gold 中 0 条为垃圾 chunk）。

## 5. Dataset Construction

- 候选：**307** 条（生成期确定性审计剔除 28 条）
- **最终冻结：239 条**（目标 240~260，差 1 条，符合"不机械凑数"）
- SHA256：`55de9b1dd9615193f18b796574e27b4a69436e289449987debe1dc84268cc2d4`（`dataset.sha256`，
  `run_benchmark_v2.py` 运行前强校验）
- Query Type 分布：

| type | 冻结数 | 目标 |
|---|---:|---:|
| semantic_paraphrase | 49 | ~50 |
| keyword_entity | 35 | ~40 |
| numeric_factual | 47 | ~50 |
| table_clause | 35 | ~35 |
| context_dependent | 29 | ~30 |
| hard_negative | 44 | ~45 |

- Domain 分布：ai_digital 71 / energy 60 / manufacturing 18 / automotive_mobility 17 /
  medical_health 12 / frontier_digital_economy 61
- Gold 唯一性：239 条 = 239 个唯一 gold chunk，覆盖全部 31 个文档；gold 中 0 条垃圾 chunk。
- 生成约束：LLM 仅接收「文档标题 + gold chunk + 前后邻接 chunk + 元数据」，禁止全文；
  6 类 query 各有强制改写要求；hard_negative 要求确定性检出 ≥1 个他文档干扰候选。
- 审计（`dataset_audit_report.md`）：11 项确定性检查（重复/近重复/词面重合/答案泄漏/可作答性/
  年份歧义/垃圾 gold/过简/等价 gold(minhash)/数值表格语义/hard-negative 唯一性）；
  307 → 28 失败剔除 + 40 因平衡裁减 → 239。
- 冻结后未做任何修改；以下所有指标均在该冻结数据集上计算。

## 6. Experimental Setup

- 环境：Python 3.11.15（conda deepresearch311）、PostgreSQL 15、Milvus 2.3.3、pymilvus 3.0.1、
  llama-index 0.14.23、dashscope SDK 1.26.7
- Embedding：DashScope `text-embedding-v4`（1024 维）
- Reranker：DashScope TextReRank，`gte-rerank-v2` 与 `qwen3-rerank`（均实测 200 OK）
- Query 生成 LLM：`qwen3-max`（仅数据集构建）
- 固定参数（生产默认，五组一致）：dense pool **25**、bm25 pool **25**、RRF k **60**、
  RRF pool **40**、final top-k **8**、min_dense_score 0.25、min_bm25_score 0.05、
  同一 tenant/KB 过滤、同一 query 文本、同一 diversity/expansion 阶段
- 公平性：D/E 使用相同 RRF candidate pool（40），仅 reranker 模型不同；
  Query embedding 全量缓存（239 次独立调用，五组复用）
- 实际命令：

```bash
/home/xie/miniconda3/envs/deepresearch311/bin/python \
    benchmarks/rag_retrieval_v2/scripts/build_dataset_v2.py        # 307 候选
/home/xie/miniconda3/envs/deepresearch311/bin/python \
    benchmarks/rag_retrieval_v2/scripts/audit_dataset_v2.py        # 冻结 239
/home/xie/miniconda3/envs/deepresearch311/bin/python \
    benchmarks/rag_retrieval_v2/scripts/run_benchmark_v2.py        # 5 模式 × 239
/home/xie/miniconda3/envs/deepresearch311/bin/python \
    benchmarks/rag_retrieval_v2/scripts/analyze_results_v2.py      # 指标/分组/bootstrap/失败案例
```

## 7. Metrics

Recall@1 / Recall@3 / Recall@8（chunk 级，multiple gold 正确处理为命中数/gold 数）、MRR（首个命中
排名的倒数）、nDCG@8（binary relevance）、Document Recall@8、latency（mean/P50/P95）、
query embedding calls、reranker calls、API failures、fallback count、error count。
Primary comparison 预先固定为 **C. Hybrid vs A. Dense-only**，以 Recall@8 与 MRR 为主。

## 8. Overall Results（n=239，k=8）

| 模式 | Recall@1 | Recall@3 | Recall@8 | MRR | nDCG@8 | DocRecall@8 | 成功/总数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A. Dense-only | 0.640 | 0.782 | **0.787** | 0.709 | 0.729 | 0.958 | 188/239 |
| B. BM25-only | 0.406 | 0.481 | 0.494 | 0.441 | 0.454 | 0.669 | 118/239 |
| C. Hybrid | 0.544 | 0.686 | 0.757 | 0.618 | 0.652 | 0.971 | 181/239 |
| D. Hybrid+gte-rerank-v2 | 0.736 | 0.824 | 0.829 | 0.778 | 0.791 | 0.983 | 198/239 |
| E. Hybrid+qwen3-rerank | **0.799** | **0.870** | **0.870** | **0.832** | **0.842** | 0.983 | **208/239** |

## 9. Primary Comparison（Hybrid vs Dense-only）

| 指标 | Δ | 95% CI（paired bootstrap, 5000 次） | 跨 0 |
|---|---:|---|---|
| Δ Recall@8 | **−2.9pp** | [−6.7pp, +0.8pp] | 是（方向为负，不显著） |
| Δ MRR | **−9.1pp** | [−13.2pp, −5.3pp] | **否（显著为负）** |

- R@8 层面：Dense 命中而 Hybrid 漏召 15 条，Hybrid 新救回 8 条（净 −7）。
- MRR 层面：59/239 条 Hybrid 的 MRR 低于 Dense（top-8 中混入 BM25-only 噪声，gold 被挤出高位）。
- 结论：**在当前生产配置与冻结语料上，Hybrid 相对 Dense-only 无收益，MRR 显著更差。**

## 10. Query-Type Analysis（Hybrid vs Dense-only，R@8 / MRR）

| type (n) | dense_only | bm25_only | hybrid | +gte | +qwen3 |
|---|---:|---:|---:|---:|---:|
| semantic_paraphrase (49) | 0.857 / 0.823 | 0.510 / 0.452 | 0.837 / 0.747 | 0.878 / 0.844 | **0.918 / 0.884** |
| keyword_entity (35) | 0.771 / 0.686 | 0.486 / 0.394 | **0.800** / 0.627 | 0.829 / 0.800 | 0.829 / 0.800 |
| numeric_factual (47) | 0.808 / 0.723 | 0.532 / 0.475 | 0.787 / 0.643 | 0.894 / 0.858 | **0.957 / 0.925** |
| table_clause (35) | 0.800 / 0.662 | 0.429 / 0.381 | 0.714 / 0.555 | 0.771 / 0.695 | **0.886 / 0.819** |
| context_dependent (29) | 0.759 / 0.661 | 0.552 / 0.509 | 0.724 / 0.555 | **0.897 / 0.793** | 0.862 / 0.828 |
| hard_negative (44) | 0.705 / 0.653 | 0.455 / 0.432 | 0.659 / 0.531 | 0.705 / 0.659 | **0.750 / 0.712** |

- **Hybrid 唯一改善**：keyword_entity 的 Recall@8（+0.03），其余 5 类均被稀释（MRR 全线下降）。
- **BM25-only 独走**：仅 keyword_entity 尚可（R@8 0.486），其余类型均远低于 Dense——BM25 单独
  在混合语言/大规模语料上不是有效召回通道。
- **Dense 独强**：semantic_paraphrase（0.823）与 numeric_factual（0.723）MRR。
- **Reranker 对 semantic 有收益**：gte MRR 0.747→0.844、qwen3→0.884。
- **V1 的"Reranker 伤害 numeric/table"未复现**：恰恰相反，两个 reranker 都显著修复 numeric
  （qwen3 0.957/0.925 vs hybrid 0.787/0.643）与 table（qwen3 0.886/0.819 vs 0.714/0.555）。
  V1 结论为 38 条小样本上的噪声/领域假象。
- **hard_negative**：qwen3 从 0.659/0.531 修复到 0.750/0.712，说明 reranker 能正确甄别相似
  年度/相似报告中的唯一目标。

## 11. Domain Analysis（R@8 / MRR）

| domain (n) | dense_only | bm25_only | hybrid | +gte | +qwen3 |
|---|---:|---:|---:|---:|---:|
| ai_digital (71) | 0.775 / 0.683 | 0.549 / 0.459 | 0.747 / 0.589 | 0.789 / 0.756 | **0.859 / 0.829** |
| energy (60) | 0.750 / 0.626 | **0.017 / 0.008** | 0.750 / 0.468 | 0.750 / 0.658 | **0.850 / 0.786** |
| manufacturing (18) | **0.944 / 0.833** | 0.500 / 0.431 | 0.611 / 0.583 | 0.944 / 0.806 | 0.889 / 0.806 |
| automotive_mobility (17) | 0.882 / 0.824 | 0.824 / 0.755 | 0.941 / 0.912 | **1.000 / 0.961** | 1.000 / 0.971 |
| medical_health (12) | 0.583 / 0.583 | 0.500 / 0.458 | 0.500 / 0.427 | **0.750 / 0.750** | 0.583 / 0.583 |
| frontier_digital_economy (61) | 0.803 / 0.776 | 0.803 / 0.757 | 0.820 / 0.764 | 0.885 / 0.869 | **0.918 / 0.899** |

- **Hybrid 收益最明显的 domain**：automotive_mobility（R@8 0.882→0.941，MRR 0.824→0.912），
  以及 frontier_digital_economy 的 R@8（0.803→0.820）——均为中文词面锚点密集的领域。
- **Hybrid 伤害最重**：energy（MRR 0.626→0.468）与 manufacturing（R@8 0.944→0.611）。
- **跨语言是 BM25 的死穴**：energy 60 条中文 query 对英文 gold，BM25-only 仅成功 1 条
  （R@8=0.017）；但在 Hybrid 中这些 BM25 噪声仍占 top-8 席位，把 dense 命中的 gold 挤出。
- **没有单一 domain 主导总体**：六域样本 12~71 条，量级均衡；qwen3-rerank 在除 manufacturing
  外全部 domain 均为最优或次优（manufacturing 上 gte 与 dense 并列最优）。

## 12. Reranker Analysis

| 对比（paired, n=239） | Δ Recall@8 | 95% CI | Δ MRR | 95% CI |
|---|---:|---|---:|---|
| gte-rerank-v2 vs Hybrid | +7.1pp | [+2.5, +12.1] | +16.1pp | [+11.4, +20.9] |
| qwen3-rerank vs Hybrid | +11.3pp | [+6.7, +15.9] | +21.4pp | [+16.6, +26.5] |
| qwen3-rerank vs gte-rerank-v2 | +4.1pp | — | +5.4pp | — |

- 两组 CI 均不含 0，改善显著。
- **qwen3-rerank 全面优于 gte-rerank-v2**：数值/表格类优势最大
  （numeric R@8 0.957 vs 0.894；table 0.886 vs 0.771），semantic 亦优（0.918 vs 0.878）。
- gte 在 context_dependent 上略优（0.897 vs 0.862 R@8）。
- **Reranker 把 gold 挤出 top-8 的情况**：gte 9 条、qwen3 5 条（hybrid 命中而 rerank 漏）；
  与救回数量相比净收益为正（gte 净 +17 条、qwen3 净 +27 条 vs hybrid）。
- 机制：reranker 重排有效抵消了 BM25 通道引入的噪声（RRF 融合序 → rerank 序），
  同时把表格/条款/数字类 gold 的正确性恢复到高于 dense-only 的水平。

## 13. Latency / Engineering Trade-off

| 模式 | mean | P50 | P95 | query embedding | reranker calls |
|---|---:|---:|---:|---:|---:|
| Dense-only | 0.35s | 0.34s | 0.41s | 239（缓存命中后 0） | 0 |
| BM25-only | 1.07s | 1.01s | 1.19s | 0 | 0 |
| Hybrid | 1.14s | 1.13s | 1.32s | 239 | 0 |
| +gte-rerank-v2 | 1.40s | 1.37s | 1.57s | 239 | 239 |
| +qwen3-rerank | 1.48s | 1.46s | 1.66s | 239 | 239 |

- **质量-成本权衡**：最优质量（qwen3-rerank）相对 Dense-only 增加约 **1.1s/query**（BM25 索引构建
  约 +0.79s、rerank 约 +0.34s）与 239 次 reranker API 调用；相对 Hybrid 增加约 +0.34s。
- 全程 API 失败 0、rerank fallback 0、错误 0；所有 reranker 调用成功（每条 query 记录在案）。
- 五组实验共用 239 次独立 query embedding（缓存复用 4 次），无重复 embedding 开销。

## 14. Statistical Stability

Paired bootstrap（query-level，5000 次重采样，95% 百分位 CI）：

| 对比 | Δ Recall@8 (95% CI) | Δ MRR (95% CI) | 结论 |
|---|---|---|---|
| Hybrid − Dense-only | −2.9pp [−6.7, +0.8] | **−9.1pp [−13.2, −5.3]** | MRR 显著为负；R@8 方向为负但不显著 |
| Hybrid − BM25-only | +26.4pp [+20.5, +32.6] | +17.7pp [+13.0, +22.5] | Hybrid 显著优于 BM25-only |
| gte − Hybrid | +7.1pp [+2.5, +12.1] | +16.1pp [+11.4, +20.9] | 显著为正 |
| qwen3 − Hybrid | +11.3pp [+6.7, +15.9] | +21.4pp [+16.6, +26.5] | 显著为正 |

如实说明：主对比（Hybrid vs Dense）的 Recall@8 差值 CI 跨 0，统计稳定性不足；MRR 差值
显著为负，稳定性充分。

## 15. Failure Case Analysis

详见 `results/failure_cases.json`（含每条 query / domain / query_type / gold / 各模式 gold rank /
top 结果 / 机制）。要点：

1. **Dense→Hybrid 最大改善**（8 条）：典型为中文 keyword/automotive 查询，BM25 以精确实体
   命中补召回（如"秒哒"平台、49 个卓越级智能工厂）。
2. **Dense 正确但 Hybrid 退化**（15 条）：机制为 BM25-only 噪声占据 top-8
   （如 bench-v2-0048 表格查询：dense rank=1 → hybrid miss，第 5 位被纯 BM25 候选占据）。
3. **Hybrid→Reranker 最大改善**：numeric/table 查询（如智能工厂仓储物流指标、光热成本构成），
   rerank 将 gold 从 rank 5~9 提到 rank 1~2。
4. **Reranker 挤出 top-8**：gte 9 条 / qwen3 5 条；多为 hard_negative 与 context_dependent
   类（指代消解不足时 rerank 偏爱更长的候选）。
5. **Recall@8 miss 数**：dense 51 / bm25 121 / hybrid 58 / gte 41 / qwen3 31——qwen3 最少。
6. **hard_negative 典型失败**（hybrid 15 条）：相似年度/相似报告（AI Index 2025 vs 2026、
   不同年度信通院报告）中 BM25 命中干扰文档的精确词面，RRF 等权抬升干扰候选；
   reranker 显著缓解（qwen3 仅 11 条 miss）。
7. **numeric/table 典型失败**（hybrid 20 条）：表格 chunk 的 retrieval_content 含表头噪声，
   BM25 命中其他表格行；rerank 后 qwen3 仅 2 条 miss、gte 5 条。
8. **跨语言**：energy 中文 query × 英文 gold，Dense 45/60 成功、BM25 1/60 成功——BM25 分词
   对 CJK→Latin 完全失效；但 Hybrid 中 BM25 噪声仍伤害排序（energy MRR −0.16）。
9. **相似年度文档是主要 hard-negative 来源**：AI Index 2025/2026、算力/云计算系列、同批
   信通院 2025 报告；Dense 依赖语义区分，BM25 被词面相似干扰。

## 16. Production Findings（实验过程中的真实生产问题，与 benchmark 结果分开）

1. **DocMind 解析污染（严重）**：23,249 chunks 中 4,406（19.0%）含 OSS 签名 URL 垃圾文本；
   该污染直接进入 BM25 检索（本次 benchmark 的 hybrid top-8 中 20% 的 BM25-only 席位是垃圾
   chunk）。建议生产侧排查 DocMind 配置/后处理过滤。
2. **生产 Hybrid 配置在大语料上退化**：`min_bm25_score=0.05` + `rrf_k=60` 等权 + pool=25 在
   23K 混合语言语料上使 BM25 噪声占据 34% 的 top-8 席位；这是参数/语料适配问题，不是
   "混合检索"概念的失败。调参（提高 min_bm25_score、加权 RRF、限制 BM25 席位）可能改变结论，
   但属于生产调优，不在本次冻结 benchmark 范围内。
3. **生产默认 reranker `gte-rerank` 仍 403**（V1 发现持续存在）：生产 `DashScopeReranker`
   （llama-index 适配器，默认模型 gte-rerank）在本环境 AccessDenied 并静默降级；本次通过
   benchmark 注入点直接调用 TextReRank（gte-rerank-v2 / qwen3-rerank）完成 D/E 组，未修改
   生产代码。建议生产默认模型切换到 qwen3-rerank 或开通 gte-rerank 权限。
4. **WEO 排除**（V1 摄入异常）：单个超大表格 chunk 超 Milvus VARCHAR 字节上限，按用户决策排除。
5. **工程保障**：五组实验 0 API 失败、0 静默 fallback、embedding 全量缓存；全部调用与延迟逐条
   记录于 `results/*.json`。

## 17. Limitations

1. Query-Gold 部分由 LLM（qwen3-max）辅助生成：有 11 项确定性审计 + gold 唯一性/垃圾过滤，
   但语义中性程度与真实用户分布仍有偏差；hard_negative 的"唯一语义目标"依赖生成与 confuser 检查，
   无法保证绝对无歧义。
2. Corpus 多行业但不覆盖所有产业；domain 分布非严格均衡（energy 仅 3 文档、medical 仅 1 文档、
   样本 12~71 条/域），跨领域外推需谨慎。
3. 本 benchmark 是 retrieval evaluation，不是完整 report quality evaluation（不评估生成、
   引用、事实一致性）。
4. 规模仍与大型学术 benchmark 有差距（239 query / 23K chunk；学术界常用数千 query 级）。
5. Reranker 依赖 DashScope API/provider：结果对模型版本、账号权限敏感（生产 gte-rerank 403 即例证）。
6. DocMind 解析污染（19% chunks）影响检索质量与绝对指标，本文在污染语料上测得，未做语料清洗
   （冻结语料原则）。
7. BM25 每 query 全量重建索引（~0.8s），规模化后需替换为持久化倒排索引；延迟为单机实测，
   非严格负载基准。

## 18. Conclusion（客观回答 H1~H4）

- **H1（Hybrid 是否优于 Dense-only）：不支持。** 在冻结 V2 语料与生产配置下，Hybrid 的
  ΔMRR=−9.1pp（95% CI 显著为负）、ΔRecall@8=−2.9pp（CI 跨 0）。生产配置的 BM25 通道在
  大规模混合语言语料上以噪声稀释 Dense 排序。**这是本次 benchmark 最重要的反直觉发现**，
  与 V1 小语料结论相反。
- **H2（收益集中在哪）：** Hybrid 的收益仅体现在中文词面锚点密集的类型/领域——keyword_entity
  的 R@8（+0.03）与 automotive_mobility（R@8 +0.06）；对 energy（跨语言，MRR −0.16）、
  manufacturing、table_clause 明显有害。收益不具稳健性。
- **H3（Reranker 是否改善排序）：强烈支持。** 两个 reranker 均显著提升 Recall 与 MRR
  （gte：R@8 +7.1pp/MRR +16.1pp；qwen3：+11.3pp/+21.4pp vs Hybrid，且均优于 Dense-only）。
  V1 观察到的"reranker 伤害 numeric/table"**未复现**——V2 上 reranker 显著修复 numeric/table
  （qwen3 numeric R@8 0.957），V1 结论应判定为小样本噪声。
- **H4（reranker 差异）：存在且明显。** qwen3-rerank 全面优于 gte-rerank-v2
  （R@8 +4.1pp、MRR +5.4pp），在 numeric/table 上差距最大。

## 19. Reproducibility

- 冻结 KB 指纹：`56c68a373c39d569e692f773e555a6ec511523ab8234834838b542b3fa46ae18`
- 冻结数据集 SHA256：`55de9b1dd9615193f18b796574e27b4a69436e289449987debe1dc84268cc2d4`
- 命令：见 §6；脚本：`benchmarks/rag_retrieval_v2/scripts/{build,audit,run,analyze}_*.py`
- 结果文件：`results/{dense_only,bm25_only,hybrid,hybrid_gte_rerank_v2,hybrid_qwen3_rerank}.json`
  （per-query 明细 + 计数 + 延迟）、`summary.json`、`grouped_metrics.json`、
  `bootstrap_results.json`、`failure_cases.json`、`engineering_metrics.json`
- 数据集与审计：`dataset/{candidate_dataset.jsonl, dataset_v2.jsonl, dataset_meta.json,
  dataset_audit_report.md, dataset.sha256}`
