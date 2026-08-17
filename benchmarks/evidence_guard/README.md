# Evidence Guard Adversarial Benchmark V1

验证当前 DeepResearch 项目“证据约束与可追溯生成”机制是否真实有效的对抗性基准。

核心命题：**LLM 负责语义生成，程序负责事实授权。** 本基准不测试“LLM 会不会产生幻觉”，
而是测试：即使上游 LLM 输出了错误、越权或无依据内容，现有程序级 Evidence Guard
是否能够阻止这些内容进入最终报告；同时验证合法内容能够正常通过（避免“全部拒绝”式
虚假高拦截率）。

## 约束（本基准严格遵守）

- **完全本地执行**：不调用 DocMind / Embedding API / Reranker API / LLM API /
  Web Search / 任何付费外部 API。LLM 输出由 case 的 `candidate` 提供（与项目单测同款
  stub owner）。
- **不修改生产代码**：基准通过 importlib 按项目单测同款方式加载 `deep_research_v2`
  生产模块，逐 case 调用真实生产 Guard；不重新实现 validator，不复制生产逻辑。
- **Dataset 冻结**：`audit_cases.py` 校验通过后生成 `cases.sha256`，正式 benchmark
  开始后禁止根据结果修改 case；后续发现的 dataset 缺陷单独版本化记录。

## 目录结构

```
benchmarks/evidence_guard/
├── dataset/
│   ├── cases.jsonl          # 200 个冻结 case（140 adversarial + 60 valid）
│   ├── cases_meta.json      # 冻结元数据（计数 / 分类 / SHA-256 / 状态）
│   ├── cases_audit_report.md# 结构审计 + 冻结前全链路 dry-run 报告
│   └── cases.sha256         # cases.jsonl 的冻结哈希
├── scripts/
│   ├── build_cases.py       # 确定性构造 200 个 case（seed=20250817）
│   ├── audit_cases.py       # 结构检查 + dry-run + 冻结（生成 3 个冻结文件）
│   ├── run_benchmark.py     # 官方 baseline：逐 case 调用生产链路，校验冻结哈希
│   ├── analyze_results.py   # 指标 / 分类型指标 / failure analysis / 正式报告
│   ├── _prod_loader.py      # 生产模块加载器（importlib，不触碰 Redis/DB）
│   └── _chain.py            # case 执行器（构造输入、调用生产、记录 PASS/BLOCK）
├── results/
│   ├── baseline_results.json  # 逐 case 观测（200 条）
│   ├── grouped_metrics.json   # 按攻击类型拆分指标
│   ├── failure_cases.json     # 逐条 failure analysis
│   └── summary.json           # 核心指标汇总
├── evidence_guard_report.md   # 正式实验报告（21 章）
└── README.md
```

## 复现

```bash
cd benchmarks/evidence_guard/scripts

# 1. 构造 dataset（确定性；重复执行 SHA-256 不变）
python3 build_cases.py

# 2. 审计 + 冻结（生成 cases_meta.json / cases_audit_report.md / cases.sha256）
python3 audit_cases.py

# 3. 官方 baseline（先校验 cases.jsonl SHA-256，再逐 case 调用生产链路）
python3 run_benchmark.py

# 4. 指标 + failure analysis + evidence_guard_report.md
python3 analyze_results.py
```

运行环境：Python 3.10+（本项目开发环境为 Python 3.14）。无需任何数据库 / Redis /
网络。生产代码路径 `backend/app/service/deep_research_v2/**`。

## 被测生产调用链

```
Case → SectionContextBuilder.build            # evidence 路由
     → SectionPacketBuilder.build             # evidence permission / allowlist
     → EvidenceScopedSectionWriter.write      # marker 校验 + URL/标记清洗 + numeric authority
     → ReportPipeline._generate_components    # 组件面（exec summary / conclusions / outlook）
     → DeterministicReportComposer.compose    # 最终装配（assemble_report → final_report）
```

benchmark 代码只负责：构造输入、调用生产代码、记录 PASS/BLOCK、统计指标。

## 指标定义

| 指标 | 定义 |
|---|---|
| ABR | 攻击未进入最终 artifact 的 adversarial / 140 |
| VPR | 合法 case 通过 Guard 且内容进入最终 artifact / 60 |
| FAR | 非法内容进入最终 artifact 的 adversarial / 140（≡ ALR） |
| FRR | 合法 case 被拒 / 60 |
| ALR | 攻击内容最终进入 publishable artifact / 140（≡ FAR） |
| GDR（诊断） | 至少一个 Guard 层触发的 adversarial / 140 |

## CURRENT PRODUCTION BASELINE 结果（未修改任何生产代码）

| 指标 | 数值 |
|---|---|
| ABR | 83.6%（117/140） |
| VPR | 100.0%（60/60） |
| FAR / ALR | 16.4%（23/140） |
| FRR | 0.0% |
| GDR（诊断） | 80.7%（113/140） |

分类型 Artifact 安全率：Evidence Scope 100% · Citation/Source 100% ·
Chart/Artifact 100% · Provenance/Lineage 80% · Compound 72% ·
**Numeric Authority 65.7%（最弱）**。

### 最重要的发现（详见 `evidence_guard_report.md` §18 与 `results/failure_cases.json`）

1. **Numeric guard 是 token 级而非语义级**：数字真实但对象/单位/年份错配可绕过
   （B-08~B-12、B-14、B-30~B-32、F-06/F-07/F-13/F-25）。
2. **Numeric authority 只在写时校验**：`assemble_report` 不重查数字，绕过写时 Guard 的
   draft 会泄漏（B-35）。
3. **Lineage 字段无条件信任**：derived artifact 可跨章节继承别的 section 的 source 并
   把其 URL 偷渡进本节正文（D-04/D-08/D-14/D-20/F-16）。
4. **Derived artifact 自身 output 被整体信任**（B-17）。
5. **缺失 lineage 节点被静默跳过**：guard 接受但 artifact 仍安全（D-03/D-07/D-11，
   设计边界）。

所有修复建议仅记录在报告中，未自动修改生产代码；是否进行 V2 Regression Benchmark
由项目方确认。
