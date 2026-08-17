# Local RAG 检索消融 Benchmark 报告

> 本报告所有指标均来自真实运行；未命中样本、退化样本、环境限制与实验局限全部如实列出。
> 数据集在实验前冻结（sha256 校验），未根据任何检索结果反向修改 Query 或 Gold Label。

## 1. 环境

| 项 | 值 |
|---|---|
| 项目/代码 | `backend/app/service/local_rag`（生产代码零修改） |
| Python | 3.11.15（conda env `deepresearch311`） |
| PostgreSQL | 15（docker `industry_postgres`，库 `industry_assistant`） |
| Milvus | 2.3.3 standalone（docker，集合 `knowledge_chunks_v2`，320 实体，COSINE + IVF_FLAT nprobe=10） |
| Embedding | DashScope `text-embedding-v4`，1024 维 |
| Rerank（模式 C） | DashScope `gte-rerank-v2`（benchmark 本地 adapter；生产默认 `gte-rerank` 在本环境 403，详见 §7） |
| Query 生成 LLM | `qwen3-max`（仅用于数据集构建，不参与检索） |
| 关键库版本 | pymilvus 3.0.1、llama-index(-core) 0.14.23、llama-index-postprocessor-dashscope-rerank 0.5.0、dashscope SDK 1.26.7 |
| 摄入 | 生产链路 DocMind → StructureAwareChunker → PG `knowledge_chunks_v2` → Milvus |

## 2. 数据集规模与审计

- 语料：`data/` 下 4 个 PDF 经生产链路摄入，**320 个 chunk / 4 个文档**：

  | 文档 | chunk 数 |
  |---|---|
  | 中邮证券.pdf | 60 |
  | 华电科工.pdf | 53 |
  | 华鑫证券.pdf | 43 |
  | 民银国际.pdf | 164 |

- 数据集：**38 条** Query-Gold 样本，4 类 query_type，38 个互不相同的 gold chunk：

  | query_type | 数量 |
  |---|---|
  | semantic_paraphrase（语义改写） | 10 |
  | keyword_entity（精确关键词/实体） | 9 |
  | numeric_factual（数值/事实） | 10 |
  | context_dependent（上下文依赖） | 10 |

  注：keyword_entity 最终为 9 条（生成期 1 条被审计拒绝、复核期 1 条被人工剔除后未补足至 10，见审计报告），总数 38 在 30~50 目标区间内。

- 数据集文件：`dataset.jsonl`（每条含 `query / gold_document_id / gold_chunk_ids / query_type / source_text(仅审计) / audit / generation`），冻结哈希
  `35a259c4a2c2e385f319ad9b2fd858ad493cfc14c28afe2f69fac28bb9e3b2ba`（`run_benchmark.py` 每次运行前校验）。

- 质量控制（全部发生在任何检索运行之前，详见 `dataset_audit_report.md`）：
  1. **确定性审计门**：query 与 gold chunk 的 BM25-token 重合率（拒绝阈值 0.60）、最长连续公共子串（拒绝阈值 12 字符）、数值答案泄漏（numeric_factual 类 query 不得含 gold 中数值）、重复 query（char 2-gram Jaccard ≥ 0.75）、疑问句式/长度检查；不合格者带反馈重生成最多 2 轮，仍不合格即剔除。本轮 2 条被自动剔除。
  2. **人工 gold 有效性复核（3 轮）**：逐条人工核对"问题能否被 gold chunk 独立回答"。共剔除 6 个 chunk 并列入黑名单（`BAD_CHUNK_REASONS`）：分析师联系方式 chunk、缺年份表头的现金流/资产负债表表格、纯文献引用行、被 DocMind 打乱的宽表、个股/行业评级错配表。黑名单在 `build_dataset.py` 中持久化，保证复现时不再采样。
  3. **冻结**：数据集成形后写入 sha256，运行脚本强校验，事后修改会被拒绝执行。

## 3. 检索配置（三模式共享）

生产默认 `LocalRAGConfig`（未改动任何生产代码）：

| 参数 | 值 | 参数 | 值 |
|---|---|---|---|
| dense_candidate_pool | 25 | rrf_k | 60 |
| bm25_candidate_pool | 25 | per_document_limit | 3 |
| fusion_candidate_pool | 40 | context_window | 1 |
| final_top_k / 评测 k | **8** | context_char_budget | 6000 |
| min_dense_score | 0.25 | min_bm25_score | 0.05 |
| BM25 | Okapi BM25, k1=1.5, b=0.75（自研，PG 语料） | rerank_enabled | true |

三模式（同一冻结数据集、同一 k=8、同一生产 `LocalRAGRetriever`）：

- **A. dense_only**：`retrieve_dense_only()` — 仅 Dense（仍经 RRF 空融合与 diversity/expansion，即生产行为）
- **B. hybrid**：`retrieve_hybrid(apply_rerank=False)` — Dense + BM25 + RRF
- **C. hybrid_rerank**：`retrieve_hybrid(apply_rerank=True)` — Dense + BM25 + RRF + Reranker(gte-rerank-v2)

评测口径：按最终返回列表（diversity + neighbor expansion 之后）的 `hit_chunk_id` 计分；
Neighbor Expansion 的 `context_chunk_ids` 不参与核心对比，仅作信息性 context recall（§8）。
基准租户：user `a97eda78-…` / KB `d56c6481-8fdc-460d-aa28-aa78d44bf989`（`rag_bench_user` / `rag_benchmark_kb`，摄入脚本自动创建，未触碰现有业务数据）。

## 4. 实际命令

```bash
# 服务已在运行（docker compose ps 全部 healthy）
docker exec industry_postgres psql -U postgres -d industry_assistant \
  -c "SELECT count(*) FROM knowledge_chunks_v2;"   # -> 320

# 1) 摄入（DocMind 真实解析；曾因占位符密钥与未开通服务两次阻塞，见 §7）
/home/xie/miniconda3/envs/deepresearch311/bin/python benchmarks/rag_retrieval/ingest_benchmark_kb.py

# 2) 数据集构建 + 审计 + 冻结（含 3 轮人工复核后的黑名单）
/home/xie/miniconda3/envs/deepresearch311/bin/python benchmarks/rag_retrieval/build_dataset.py

# 3) 三模式消融（k=8，38 条）
/home/xie/miniconda3/envs/deepresearch311/bin/python benchmarks/rag_retrieval/run_benchmark.py

# 3b) 模式 C 用可用 rerank 模型重跑（生产 reranker 403 的证据保留在
#     results/reranker_fallback_production.json）
/home/xie/miniconda3/envs/deepresearch311/bin/python benchmarks/rag_retrieval/run_benchmark.py \
  --modes hybrid_rerank
```

## 5. 原始指标

### 5.1 总体（n=38，k=8）

| 指标 | A. dense_only | B. hybrid | C. hybrid_rerank |
|---|---|---|---|
| **Recall@8** | 0.8947 | **0.9474** | 0.9211 |
| **MRR** | 0.6829 | **0.7538** | 0.7456 |
| **nDCG@8** | 0.7358 | **0.8018** | 0.7907 |
| Document Recall@8 | 1.0000 | 1.0000 | 1.0000 |
| 成功召回 query 数 | 34/38 | **36/38** | 35/38 |
| gold 排名分布 | #1:21, #2-3:10, #4-8:3, miss:4 | #1:24, #2-3:8, #4-8:4, miss:2 | #1:23, #2-3:12, miss:3 |
| context recall（信息性） | 0.9211 | 0.9737 | 0.9474 |
| 平均检索延迟（s/query） | 0.380 | 0.384 | 0.652 |

### 5.2 按 query_type 分组

| query_type (n) | 指标 | A. dense_only | B. hybrid | C. hybrid_rerank |
|---|---|---|---|---|
| semantic_paraphrase (10) | Recall@8 / MRR / 成功数 | 0.90 / 0.68 / 9 | **1.00 / 0.76 / 10** | **1.00 / 0.85 / 10** |
| keyword_entity (9) | Recall@8 / MRR / 成功数 | 1.00 / 0.94 / 9 | **1.00 / 1.00 / 9** | **1.00 / 1.00 / 9** |
| numeric_factual (10) | Recall@8 / MRR / 成功数 | 0.80 / 0.58 / 8 | **0.90 / 0.65 / 9** | 0.80 / 0.60 / 8 |
| context_dependent (10) | Recall@8 / MRR / 成功数 | 0.90 / 0.58 / 9 | 0.90 / **0.65** / 9 | 0.90 / 0.58 / 9 |

## 6. 消融结果分析

### 6.1 Hybrid 相比 Dense-only 哪类 Query 改善最大

- 总体：Recall@8 +5.3pp（0.8947→0.9474），MRR +0.071，nDCG +0.066；多召回 2 条（bench-007、bench-022），**没有任何一条 query 因加入 BM25/RRF 而退化**（dense 命中的 34 条在 hybrid 下全部保持命中）。
- 改善最明显的是 **numeric_factual（Recall 0.80→0.90，+1 条）** 和 **semantic_paraphrase（0.90→1.00，+1 条）**；keyword_entity 的 Recall 本就为 1.00，但 MRR 从 0.94 提升到 1.00；context_dependent 的 Recall 不变（0.90），MRR +0.07。
- 机制核实（来自 per-query 轨迹）：bench-007 的 gold chunk 不在 dense top-25 内，但 BM25 命中（bm25=30.2）经 RRF 进入 top-8（#7）；bench-022 的 gold 在 dense 中排名极低，BM25=24.1 将其抬到 #6。**BM25 通道确实贡献了 Dense 无法提供的召回**，不是融合噪声。

### 6.2 BM25/RRF 是否真的带来收益

**是。** 在语义改写类 query 上 BM25 竟然也能救回样本（bench-007，"非签约客户/使用限制"等词在改写后仍保留），说明当前语料（券商研报）中用户问题与原文共享实词的概率很高，纯 dense 对这些词面锚点不敏感；BM25 对"精确词面锚点"的补充是 hybrid 收益的主要来源。代价方面：BM25 在本语料规模（320 chunk）下每次查询全量重建索引仅 ~0.03s，无实际性能负担。

### 6.3 Reranker 是否提高 MRR

**在本数据集上没有提高，反而略有下降**（MRR 0.7538→0.7456，Recall 0.9474→0.9211，nDCG 0.8018→0.7907）：
- 提升面：semantic_paraphrase 的 MRR 0.76→0.85（bench-007 由 #7 升至 #1，rerank 分 0.587 远超其余候选）；keyword_entity 保持 1.00。
- 损失面：**numeric_factual 被实质伤害**（Recall 0.90→0.80，MRR 0.65→0.60，bench-025 从 #2 被挤出 top-8）；context_dependent 的 MRR 0.65→0.58。
- 原因（可从 rerank 分数直接读出）：`gte-rerank-v2` 对自然语句文本打高分，对**表格片段、条款/免责声明类 chunk 打分明显偏低**；而本数据集大量 gold 正是财务预测表格与免责条款。rerank 把这类 gold 下移后，diversity 选择（每文档上限 3、相邻 chunk 抑制、content_hash 去重）在重排后的序列上把下移的 gold 挡在 top-8 之外。即 **reranker 的文本偏好与本语料的 gold 分布不匹配**，且多样性阶段放大了这一效应。

### 6.4 哪些 Query 出现退化

| query | 方向 | 现象 |
|---|---|---|
| bench-025「2025年预计的归属于母公司净利润增速是多少」（numeric，gold 为财务比率表格） | hybrid→rerank | 由 #2 被挤出 top-8（唯一新增 miss）；rerank 给 prose 候选更高分 |
| bench-028、bench-033 | 三模式全部 miss | 结构性困难，见 §6.5 |
| dense→hybrid | 无退化 | 0 条 |

### 6.5 全军覆没的样本（结构性失败）

- **bench-028**（华电科工 2025 年归母净利润增速，gold 为"5）投资建议…78%/44%/10%"段）：同一文档中存在**内容近乎重复的多个盈利预测 chunk**（预测表、投资建议段），dense 与 BM25 都把等价 chunk（idx 33/35）排在前面，标为 miss 的其实是"命中等价 chunk 但未命中标注 chunk"——单 gold 标注在近重复语料下的固有局限，低估了真实效果。
- **bench-033**（"该板块的预测是否可能随时间调整？"，gold 为华电科工免责条款 chunk）：4 份研报均含大段 boilerplate 免责声明，指代性 query 无法区分"哪一份报告的哪一段声明"，三模式都返回了声明类 chunk 但非标注 chunk。属于 context_dependent 类在重复 boilerplate 语料上的**标注歧义**。

## 7. 过程中发现的环境/生产问题（如实记录）

1. **DocMind 凭据与开通**：最初 `DOCMIND_ACCESS_KEY_ID/SECRET` 为占位符（`InvalidAccessKeyId.NotFound`）；补齐 AK/SK 后账号未开通 DocMind 服务（`DocMindServiceNotOpen`）；开通后摄入成功（4 文档 / 320 chunk，一次通过）。
2. **生产 Reranker 在本环境不可用（重要）**：生产 `DashScopeReranker`（llama_index 适配器，默认模型 `gte-rerank`）实测 403 `AccessDenied`，适配器抛 `AttributeError`，生产代码静默降级回融合序。实测证据：首次三模式运行中 38/38 条 query 的 `rerank_fallback_used=true`，`hybrid_rerank` 结果与 `hybrid` 完全一致，该证据保留在 `results/reranker_fallback_production.json`。**结论：当前生产配置下，"Hybrid+Reranker"实际等于"Hybrid"。** 为完成模式 C 的真实测量，benchmark 通过生产预留的注入点 `LocalRAGRetriever(reranker=…)` 注入本地 adapter（`benchmark_reranker.py`，直接调用 DashScope TextReRank，模型 `gte-rerank-v2`，实测 200）。这是 benchmark 侧 adapter，未修改生产代码；建议后续将生产默认模型切换到 `gte-rerank-v2`（或为账号开通 rerank 模型权限）。
3. 摄入脚本 bug 自纠：文档状态投影（`documents.status/chunk_count`）初次未更新（detached session 写失），已修复脚本并校正 4 行数据（仅 benchmark 自有行）。

## 8. 实验局限

1. **样本量**：38 条、每类 8~10 条，分组结论（尤其 rerank 的 ±0.05 量级差异）统计功效有限；本报告只陈述实测数值与轨迹，不做显著性宣称。
2. **Query 为 LLM 生成**（qwen3-max）：虽有确定性审计门 + 全量人工复核，但 query 分布天然偏向"研报读者"视角（大量条款/声明/财务问题），与真实用户分布可能存在偏差。
3. **单 gold 标注**：语料含近重复 chunk 与重复 boilerplate，等价命中会被判 miss（bench-028/033），Recall 被系统性低估；多 gold（`gold_chunk_ids` 列表）机制已支持，但本轮未对近重复 chunk 做多标注。
4. **领域集中**：4 份券商/宏观研报，结论外推需谨慎；BM25 收益大小与语料词面复用度强相关。
5. **Document Recall@8 = 1.0 无区分度**：仅 4 个文档，三模式全部满分为必然，该项在本数据集上无效。
6. **Neighbor Expansion 未纳入核心对比**（按约定）：信息性 context recall（0.92/0.97/0.95）显示 expansion 额外覆盖了部分 gold 的上下文，但"上下文完整性"与"核心 chunk 召回"是两个目标，未混入 Recall 对比。
7. **Rerank 模型代际差异**：模式 C 用 `gte-rerank-v2`，而生产配置指向 `gte-rerank`（本环境无权限）；若生产切换到 v2 或开通旧模型权限，结果可能不同。
8. **DocMind 表格解析质量**：6 个 chunk 因缺表头/宽表错乱被人工剔除（黑名单），说明部分表格类内容的 chunk 质量受解析器影响，进而影响该语料上的指标。
9. Dense 检索受 IVF_FLAT（nprobe=10, top_k=25）近似搜索限制；BM25 每查询全量重建索引，规模化后性能另议（本语料下无影响）。

## 9. 结论

- **在当前语料与冻结数据集上，Hybrid（Dense+BM25+RRF）相对 Dense-only 有明确收益**：Recall@8 0.895→0.947，MRR 0.683→0.754，且无一条 query 退化；收益集中在 numeric_factual 与 semantic_paraphrase，来源是 BM25 对词面锚点的补充召回。
- **Reranker（gte-rerank-v2）在本数据集上整体无收益甚至有害**：总 MRR 略降，numeric_factual 显著退化；仅 semantic_paraphrase 的 MRR 受益。原因与 reranker 对表格/条款文本的低偏好及 diversity 阶段的放大效应有关。
- **生产环境的真实状态**：生产 reranker（gte-rerank）当前 403 不可用并静默降级，`rerank_enabled=true` 时线上行为等于 Hybrid。该问题与 Benchmark 无关，但直接影响"混合检索方案"的实际表现，建议优先处理。
- 所有数据可见 `results/*.json`（含 per-query 明细、gold 排名、分数、latency、fallback 标记），数据集与审计见 `dataset.jsonl` / `dataset_audit_report.md`。
