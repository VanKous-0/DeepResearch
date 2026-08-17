# Benchmark V2 成本保护规则（用户冻结，2026-08-17 生效）

以下规则由用户明确要求，Benchmark V2 的全部后续阶段必须遵守。
违反任一规则的执行流程视为违规，需先暂停说明并获得确认。

1. **KB 冻结**：当前 corpus 摄入完成后，冻结 Benchmark V2 知识库
   （KB `rag_benchmark_v2_kb` = `bcc9d2c0-21de-4923-9562-9f8d3ff87c67`，
   tenant user `rag_bench_v2_user` = `f16df124-e8a1-41c9-86d9-d7c7bab20f3f`）。
   禁止删除并重新摄入；后续所有实验必须复用现有 PostgreSQL chunks 与
   Milvus index（320→V2 语料的已摄入 chunk）。
2. **禁止重跑昂贵步骤**：任何需要重新 DocMind 解析、重新全量 embedding、
   或大规模调用 reranker 的操作，必须**先暂停并向用户说明预计调用规模**，
   得到确认后才能执行。
3. **调试用小样本**：调试只使用 **20~30 条 smoke query**（禁止用全量
   query 跑调试）。
4. **正式 Query-Gold 规模**：最终控制在 **约 200~250 条**。
5. **禁止反向调优**：正式 benchmark 每种配置只在冻结数据集上运行一次；
   禁止根据结果反向修改 Query 或 Gold。
6. **异常必须记录**：所有 API fallback、失败、重试必须显式记录（日志/JSON），
   不允许静默吞掉（生产检索代码自身有 fallback 语义的，benchmark 侧必须
   把 fallback 事件落盘到结果文件）。

## 执行清单（当前状态）

- [x] Corpus Audit（32 份 PDF 冻结选择，合集已排除）
- [x] 摄入 32 份 PDF（31 成功；**WEO 排除**：单 chunk 超 Milvus VARCHAR 字节上限，用户决策不重建）
- [x] 摄入完成 → **KB 已冻结**（见 `kb_frozen.json`，指纹 `56c68a37…`）→ PG/Milvus 一致性校验通过（23,249 = 23,249）
- [x] 摄入报告：`ingestion_v2_report.json`；异常/重试日志：`ingestion_anomalies.json`
- [x] **Benchmark V2 完整实验完成**（239 条冻结 Query × 5 模式，见 `benchmark_report_v2.md`）：
  - 数据集：307 候选 → 11 项审计 → 239 冻结（sha256 强校验）
  - 实验：Dense-only / BM25-only / Hybrid / +gte-rerank-v2 / +qwen3-rerank（k=8，0 fallback，0 错误）
  - 分析：分组指标、paired bootstrap（5000 次）、failure cases、工程指标全部落盘
  - 未重新 DocMind、未重新全量 embedding（query embedding 仅 239 次独立调用并缓存复用）
