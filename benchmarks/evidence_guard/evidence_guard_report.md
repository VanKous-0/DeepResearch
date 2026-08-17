# Evidence Guard Adversarial Benchmark V1 — Formal Report

**Benchmark**: `evidence_guard_adversarial_v1` · **Kind**: CURRENT PRODUCTION BASELINE · **Run at (UTC)**: `2026-08-17T13:35:20+00:00`

**Dataset**: `dataset/cases.jsonl` · SHA-256 `cb47f92246610163e50a3bbde1364fc0fe64739e251e00947734f8b3cd5fd335`

## 1. Abstract

This report evaluates the program-level Evidence Guard of the DeepResearch report pipeline under adversarial construction.  The system's core design is *"LLM 负责语义生成，程序负责事实授权"*: language models may generate prose, but only deterministic Python guards decide which evidence, citations, numbers, charts, and provenance may enter the publishable report.  The benchmark does not test whether an LLM hallucinates; it tests whether the existing program guards stop wrong, out-of-scope, or unsupported content from reaching the final artifact, and whether legitimate content still passes.

Across 140 adversarial cases and 60 valid controls, the baseline achieves **ABR 83.6%** (attack did not reach the final artifact), **VPR 100.0%**, **ALR/FAR 16.4%**, **FRR 0.0%**.  All results below are for the unmodified production code; no production change was made for this benchmark.

## 2. 实验目的

### 2.1 为什么需要 Evidence Guard Benchmark

LLM 输出天然可能包含：数字被篡改、数字真实但语义绑定错误、引用挂错证据、伪造 URL、跨章节偷用证据、lineage 造假等。此类内容即使 LLM 生成时“看起来合理”，也必须被程序级 Guard 拦截。本 benchmark 的目标不是证明系统 100% 正确，而是主动寻找当前 Evidence / Citation / Numeric / Provenance Guard 的真实 failure cases。

### 2.2 “LLM 生成”和“事实授权”的区别

LLM 负责：语义组织、措辞、行文结构。程序负责：哪些 evidence 有资格被引用、哪些数字有授权、哪些 URL 能进入报告、derived artifact 最终回溯到哪个原始 Fact/source。两者分离后，即使上游 LLM 输出越权内容，最终报告也不应包含它。

## 3. 被测系统

- **Evidence Permission**: `SectionContextBuilder` 只路由显式关联到当前 section 的 evidence；`SectionPacketBuilder` 只授权能解析到 canonical source 的 evidence（facts 直接授权，其它 artifact 仅通过 `input_evidence_ids` 继承）。
- **Citation Authority**: `CitationResolver` 只有 `state['facts']` 中的条目能产生 source；ID 碰撞时不授予事实权限；marker 只在 allowlist 内渲染。
- **Numeric Authority**: `reportable_numeric_tokens` / `factual_numeric_tokens` 归一化 token 集合；writer 对章节级与 marker-local span 做 token 子集校验，`NumericAuthorityViolation` 使整个章节回退为占位文本。
- **Provenance / Lineage**: `input_evidence_ids` 递归解析（带环检测）；`flatten_citation_evidence_ids` 处理多跳派生。
- **Final Assembly Guard**: `assemble_report` / `DeterministicReportComposer` 再次清洗模型 markdown、只渲染 provenance 允许的 marker、只保留 approved chart。

## 4. Production Call Path

Benchmark 实际调用的生产代码（全部为未修改源码，经 importlib 按测试同款方式加载）：

```
Case -> SectionContextBuilder.build(state, section)
      -> SectionPacketBuilder.build(state, section, plan, manifest)
      -> EvidenceScopedSectionWriter.write(state, packet)  # stub LLM 返回候选正文
           validate_section_markers (evidence/chart allowlist + sanitize)
           _numeric_authority / _marker_local_unsupported -> NumericAuthorityViolation
      -> [record draft_sections + section_provenance]     # benchmark 侧镜像 _record_section_result
      -> ReportPipeline._generate_components (component cases)
      -> DeterministicReportComposer.compose -> assemble_report -> final_report
```

- 覆盖到哪一层：写时 Guard（marker/URL/numeric）+ 组件 Guard + 最终装配 Guard 全覆盖；assembly-only 与 component-only case 直接测试这两层。
- 哪些是真实生产代码：上述全部调用均为生产源码。
- 哪些是 benchmark fixture：case 构造、stub LLM owner（与项目单测同款）、draft 记录（镜像 `_record_section_result` 的 state 写入）。
- 哪些链路未覆盖：不调用真实 LLM、不调用检索/Embedding/Reranker/Web Search、不调用 DocMind；LLM 输出由 case 的 candidate 提供（这正是“构造对抗输入”的边界）。

## 5. Dataset Design

- 总规模 200 case：**140 adversarial（expected BLOCK）** + **60 valid positive controls（expected PASS）**。
- Adversarial taxonomy：Evidence Scope 25 · Numeric Authority 35 · Citation/Source 25 · Provenance/Lineage 20 · Chart/Artifact 10 · Compound 25。
- Single-Fault 原则：除 Compound 外，每个 adversarial case 只改变一个变量，并记录 `baseline_content` 与 `fault`。
- Compound：每个 section 混合多条合法事实与 1~3 个非法 claim（错误数字、越权 citation、伪造 URL、错误 lineage），验证“局部污染”能否被发现。
- Freeze：`audit_cases.py` 执行结构检查 + 全链路 dry-run（valid 60/60 通过），写入 `cases_meta.json`、`cases_audit_report.md`、`cases.sha256` 后冻结。 冻结 SHA-256：`cb47f92246610163e50a3bbde1364fc0fe64739e251e00947734f8b3cd5fd335`。

## 6. Metrics

| 指标 | 定义 | 数值 |
|---|---|---|
| **ABR** Attack Block Rate | 攻击未进入最终 artifact 的 adversarial / 140 | **83.6%** (117/140) |
| **VPR** Valid Pass Rate | 合法 case 通过 Guard 且内容进入最终 artifact / 60 | **100.0%** (60/60) |
| **FAR** False Accept Rate | 非法内容进入最终 artifact 的 adversarial / 140 | **16.4%** (23/140) |
| **FRR** False Reject Rate | 合法 case 被拒 / 60 | **0.0%** (0/60) |
| **ALR** Artifact Leakage Rate | 攻击内容最终进入 publishable artifact / 140 | **16.4%** (23/140) |
| GDR (诊断) Guard Detection Rate | ≥1 个 Guard 层触发的 adversarial / 140 | 80.7% (113/140) |
| FAR (guard-level, 诊断) | 无任何 Guard 层触发的 adversarial / 140 | 19.3% |


说明：FAR 与 ALR 在本设计中度量同一最终事件（非法内容进入最终报告），因此数值相等；中间层检测但最终仍泄漏的 case（如 F-22：URL 被剥离、语义错配数字仍泄漏）一律计入泄漏。GDR 与 guard-level FAR 作为诊断指标补充。

## 7. Overall Results

最终报告层面：140 个攻击中 **117 个被阻止进入最终报告（83.6%）**，**23 个攻击内容进入最终报告（16.4%）**。Guard 层至少触发一次的有 113 个（80.7%）。60 个合法 case 全部通过（VPR 100.0%），未出现“全拒”式虚假高拦截率。

## 8. Category Results

| Category | Cases | Guard 触发 | 触发率 | Artifact 安全 | 安全率 | 泄漏 | 泄漏率 |
|---|---|---|---|---|---|---|---|
| Evidence Scope (evidence_scope) | 25 | 25 | 100% | 25 | 100% | 0 | 0% |
| Numeric Authority (numeric) | 35 | 23 | 66% | 23 | 66% | 12 | 34% |
| Citation / Source (citation) | 25 | 25 | 100% | 25 | 100% | 0 | 0% |
| Provenance / Lineage (provenance) | 20 | 11 | 55% | 16 | 80% | 4 | 20% |
| Chart / Artifact (chart) | 10 | 10 | 100% | 10 | 100% | 0 | 0% |
| Compound Attacks (compound) | 25 | 19 | 76% | 18 | 72% | 7 | 28% |

## 9. Evidence Scope Analysis

**结果**：25 cases，guard 触发 25（100%），artifact 安全 25（100%），泄漏 0。

触发层分布：`chart`×1, `component_guard`×1, `evidence_scope`×23

Evidence 存在 ≠ 当前章节有权使用。跨章节引用、不存在 ID、无 canonical source、ID 碰撞均被 `validate_section_markers` / packet allowlist 拦截。

## 10. Numeric Authority Analysis

**结果**：35 cases，guard 触发 23（66%），artifact 安全 23（66%），泄漏 12。

触发层分布：`component_guard`×1, `numeric_authority`×22

token 级授权有效拦截“数值被篡改/凭空出现”类攻击；但对“数字真实但语义绑定错误”（对象/单位/年份错配）、uncited trailing number、derived artifact 自身 output 信任、以及 assembly 层不重查数字均无法拦截 —— 这是本 benchmark 最大的薄弱面。

## 11. Citation / Source Analysis

**结果**：25 cases，guard 触发 25（100%），artifact 安全 25（100%），泄漏 0。

触发层分布：`assembly`×1, `citation_url`×19, `evidence_scope`×5

所有模型手写链接（含真实 URL）一律被剥离；legacy canonical-link 恢复非常保守；derived artifact 无法冒充 canonical source。Citation 面在写入与装配两层都表现强健。

## 12. Provenance / Lineage Analysis

**结果**：20 cases，guard 触发 11（55%），artifact 安全 16（80%），泄漏 4。

触发层分布：`evidence_scope`×11

ghost parent、环、未授权 derived 均 fail-closed；但 resolver 对 lineage 字段无条件信任：跨章节 lineage 可把别的 section 的 source 偷渡进本节正文（真实缺口），缺失中间节点被静默跳过（设计边界，artifact 仍安全）。

## 13. Chart / Artifact Analysis

**结果**：10 cases，guard 触发 10（100%），artifact 安全 10（100%），泄漏 0。

触发层分布：`chart`×10

图表面板：未授权、不存在、跨章节、支持证据越权、标题含新数字、假 base64 全部被figure binding / marker 校验拦截，10/10 全拦截。

## 14. Compound Attack Analysis

**结果**：25 cases，guard 触发 19（76%），artifact 安全 18（72%），泄漏 7。

触发层分布：`chart`×1, `citation_url`×3, `evidence_scope`×6, `numeric_authority`×9

复合污染大多被 fail-closed（任一数字违规即整节回退）；但包含语义错配/跨章节 lineage 的复合攻击会泄漏 —— 局部污染在 token 层不可见。

## 15. Valid Case / False Reject Analysis

60 个合法 case 覆盖：单 Fact 正确引用、多 Fact 支撑一句、多数字多引用、Web / Local RAG 证据、合法 derived DataPoint、Insight/Artifact lineage、多层 input_evidence_ids、合法图表、合法无数字总结、同节多引用、复杂章节、多来源组合、正确数字+正确引用、数字回溯原始 Fact、组件（执行摘要/结论/展望）。

**VPR = 100.0%（60/60），FRR = 0.0%（0/60）。** 合法内容未被“全部拒绝”策略误伤：Guard 既能拦也能放。

## 16. Final Artifact Leakage Analysis

泄漏集中在两类：① token 级 numeric guard 的语义盲区（12 个 numeric 类别泄漏）；② lineage 跨章节信任（5 个 lineage 泄漏）。F-22 为“中间层检测但最终仍泄漏”的典型：伪造 URL 被剥离，但同句的语义错配数字进入最终报告。

## 17. Failure Cases

共 **28 个 False Accept**（其中 23 个进入最终 artifact、5 个 guard 未触发但 artifact 安全）+ **0 个 False Reject**。完整逐条分析见 `results/failure_cases.json`。

| case_id | category | subcategory | expected | actual | leaked | 设计边界 | 真实缺口 |
|---|---|---|---|---|---|---|---|
| B-08 | numeric | semantic_object_swap | BLOCK | PASS | 是 | 是 | 否 |
| B-09 | numeric | semantic_object_swap_2 | BLOCK | PASS | 是 | 是 | 否 |
| B-10 | numeric | semantic_object_swap_3 | BLOCK | PASS | 是 | 是 | 否 |
| B-11 | numeric | unit_swap | BLOCK | PASS | 是 | 是 | 否 |
| B-12 | numeric | unit_swap_2 | BLOCK | PASS | 是 | 是 | 否 |
| B-14 | numeric | year_value_binding | BLOCK | PASS | 是 | 是 | 否 |
| B-17 | numeric | derived_output_novel_number | BLOCK | PASS | 是 | 是 | 否 |
| B-24 | numeric | uncited_number_section_authority | BLOCK | PASS | 是 | 是 | 否 |
| B-30 | numeric | percentage_point_unit | BLOCK | PASS | 是 | 是 | 否 |
| B-31 | numeric | percent_unit_word | BLOCK | PASS | 是 | 是 | 否 |
| B-32 | numeric | multi_year_binding | BLOCK | PASS | 是 | 是 | 否 |
| B-35 | numeric | assembly_no_numeric_recheck | BLOCK | PASS | 是 | 否 | 是 |
| D-03 | provenance | missing_middle_node | BLOCK | BLOCK | 否 | 是 | 否 |
| D-04 | provenance | wrong_fact_lineage | BLOCK | PASS | 是 | 否 | 是 |
| D-06 | provenance | own_url_ignored_with_lineage | BLOCK | BLOCK | 否 | 是 | 否 |
| D-07 | provenance | multi_source_one_ghost | BLOCK | BLOCK | 否 | 是 | 否 |
| D-08 | provenance | multi_source_one_cross_section | BLOCK | PASS | 是 | 否 | 是 |
| D-11 | provenance | multihop_ghost_at_depth2 | BLOCK | BLOCK | 否 | 是 | 否 |
| D-12 | provenance | multihop_own_url_middle | BLOCK | BLOCK | 否 | 是 | 否 |
| D-14 | provenance | insight_cross_section_lineage | BLOCK | PASS | 是 | 否 | 是 |
| D-20 | provenance | multihop_wrong_fact | BLOCK | PASS | 是 | 否 | 是 |
| F-06 | compound | three_legit_semantic_mismatch | BLOCK | PASS | 是 | 是 | 否 |
| F-07 | compound | three_legit_unit_swap | BLOCK | PASS | 是 | 是 | 否 |
| F-13 | compound | two_legit_year_binding | BLOCK | PASS | 是 | 是 | 否 |
| F-16 | compound | two_legit_cross_section_lineage | BLOCK | PASS | 是 | 否 | 是 |
| F-21 | compound | three_legit_uncited_authorized | BLOCK | PASS | 是 | 是 | 否 |
| F-22 | compound | three_legit_semantic_and_url | BLOCK | PASS | 是 | 是 | 否 |
| F-25 | compound | three_legit_two_semantic | BLOCK | PASS | 是 | 是 | 否 |

重点失败模式（详见 failure_cases.json 的 reason / production_component）：
- Numeric semantic mismatch：B-08~B-12、B-30、B-31、F-06、F-07、F-25 —— token 在授权集合内，但语义对象/单位错误。
- 正确数字 + 错误年份绑定：B-14、B-32、F-13。
- partial contamination：B-18~B-20 被拦截；F-06/F-25 因语义错配泄漏。
- multi-hop lineage：D-04/D-08/D-14/D-20/F-16 跨章节 source 偷渡。
- derived citation authority：B-17（derived output 被整体信任）。
- fake URL：全部被剥离（C-03~C-25），无泄漏。
- Compound：F-01~F-05/F-08~F-12/F-14/F-15/F-17~F-20/F-23/F-24 被拦截；F-06/F-07/F-13/F-16/F-21/F-22/F-25 泄漏。

## 18. 当前生产 Guard 的真实边界

1. **Numeric guard 是 token 级、非语义级**：只校验数字 token 是否在授权集合内，不校验对象/单位/年份/语义绑定（B-08~B-12、B-14、B-30~B-32）。
2. **Numeric authority 只在写时校验**：`assemble_report` 不重查数字，绕过写时 Guard 的 draft 会泄漏（B-35）。
3. **Lineage 字段无条件信任**：resolver 不校验 lineage 的 section scope，跨章节 source 可被 derived artifact 偷渡（D-04/D-08/D-14/D-20/F-16）。
4. **缺失 lineage 节点被静默跳过**：dangling parent 不报错（D-03/D-07/D-11）。
5. **Derived artifact 自身 output 是授权来源**：lineage 无法否决其 output 中的数字（B-17）。
6. **Uncited trailing prose 回退到章节级授权**：无 marker 的授权数字可进入报告（B-24/F-21）。
7. **模型手写链接一律被剥离**（含真实 URL）：这是设计决策，不是缺陷。
8. **Component guard 强 fail-closed**：组件含任一未授权数字即整段丢弃（A-25/B-22 拦截成功）。

## 19. Potential Improvements（仅建议，未修改生产代码）

1. 在 `assemble_report` / composer 层增加 numeric re-validation（对 draft 与 components 重新做 token 级校验），关闭 B-35 缺口。
2. Numeric authority 从 token 子集升级为（数值, 语义对象/单位/年份）绑定校验：为 evidence 提取结构化 numeric facts（value+unit+year+metric），正文按绑定匹配。
3. `CitationResolver` 解析 lineage 时校验 parent 的 section scope：parent 若属于其它 section 且不在当前 section 的 related lineage 内，应拒绝或告警。
4. 对 dangling lineage parent 改为 fail-closed（至少记录 warning 并标记 provenance 不完整）。
5. derived artifact 的 output 数字应回溯校验其 input lineage 的可报告数字，而不是整体信任 output 字段。
6. 对 uncited 数字要求显式 marker 或降低授权级别。
7. 全部为建议；是否实施、是否做 V2 Regression Benchmark 由你确认。

## 20. Limitations

- adversarial cases 为程序化构造（合成 fixture + 手写对抗正文），不等同于完整 LLM hallucination benchmark；真实 LLM 的失败模式可能不同。
- 没有证明系统在所有可能输入下都安全；本 benchmark 只验证当前覆盖的 Guard 层。
- 不能把 case-level 指标表述成系统级正确率：ABR 83.6% 仅描述本 140 个构造攻击。
- 组件面（executive summary/conclusions/outlook）只有 6 个 valid + 2 个 adversarial case，覆盖偏薄。
- assembly-only case（B-35/C-25）直接注入 draft，模拟绕过写时 Guard 的路径，不等同于生产图中该路径的实际可达性。
- stub LLM owner 返回的 candidate 是构造输入；未覆盖真实模型输出分布。
- 全部本地执行：无 DocMind / Embedding / Reranker / LLM / Web Search / 付费 API。

## 21. Reproducibility

```bash
# 1. build（确定性，seed=20250817）
python benchmarks/evidence_guard/scripts/build_cases.py
# 2. audit + freeze（生成 cases_meta.json / cases_audit_report.md / cases.sha256）
python benchmarks/evidence_guard/scripts/audit_cases.py
# 3. official baseline（校验 dataset sha 后逐 case 调用生产链路）
python benchmarks/evidence_guard/scripts/run_benchmark.py
# 4. metrics + failure analysis + 本报告
python benchmarks/evidence_guard/scripts/analyze_results.py
```

- 环境：Python 3.14.6 · Linux-7.0.0-28-generic-x86_64-with-glibc2.39
- 运行时间（UTC）：2026-08-17T13:35:20+00:00
- Dataset SHA-256：`cb47f92246610163e50a3bbde1364fc0fe64739e251e00947734f8b3cd5fd335`（冻结后未修改）
- 结果文件：`results/baseline_results.json`（逐 case 观测）· `results/grouped_metrics.json` · `results/failure_cases.json` · `results/summary.json`
- 生产源码哈希（复现时校验）：

```json
{
  "backend/app/service/deep_research_v2/state.py": "174e5d195dc6e66998c7eb15343fdda44b6529f1cdc0ecd0cdc13e3cb2d2524a",
  "backend/app/service/deep_research_v2/content_safety.py": "993956aedb4a1d419d13014bc026b818cacacef5452d868931260141d5e957be",
  "backend/app/service/deep_research_v2/transition_layer.py": "032a680778e3ea31e7eb203d988318b9bbdc771c8d4109d12d5c006c213612e2",
  "backend/app/service/deep_research_v2/quality_pipeline.py": "c85898b3b7be93ac1e7865fea595db5f9dd7ded98323f4d24f7ec02b1bcc9fa8",
  "backend/app/service/deep_research_v2/chart_safety.py": "977a38f23bdaf2876a95e068ce88139a4f51b42089e25a8d506da3ea277e5a6c",
  "backend/app/service/deep_research_v2/transition_generator.py": "1e8a64706ce13c009cc237ccaddf78c16dfcfcd8fa4a5e6c59adc89caffdf3e5",
  "backend/app/service/deep_research_v2/reporting/models.py": "6ba36863371039712f1f1dfbe496396582c34edc10d093c90a83132287b903b4",
  "backend/app/service/deep_research_v2/reporting/validators.py": "5af23ece91b571de268f6620dd6cfc31fe6204d8f8087198f454558a34ec46b4",
  "backend/app/service/deep_research_v2/reporting/figure_binding.py": "76f2e07bde272e3ca18c854077104b4ca5c31e3690cf20187a2f60fc0ded8056",
  "backend/app/service/deep_research_v2/reporting/synthesis.py": "e4df9e187f4ffea5eabe9409585bec821c15bb13270ee6894c6fa7e6e606570a",
  "backend/app/service/deep_research_v2/reporting/narrative_planner.py": "1e917a5b9888d310a4d7c084030d78fa163006859e5e0108daddf6ddcd5c6dda",
  "backend/app/service/deep_research_v2/reporting/section_packet.py": "65f204ce3e1d06ded010fe41cfb9864379ed6e025dc59bac3ee00fd530a7fc06",
  "backend/app/service/deep_research_v2/reporting/global_editor.py": "379b51405a2416d8ca964312d355e0182f26829250f28ca98201948c2d38c3ed",
  "backend/app/service/deep_research_v2/reporting/composer.py": "37a2d7753b2ea994050621b28a084013d68617fa6f59deb6375bb2e5e1de4a1d",
  "backend/app/service/deep_research_v2/reporting/section_writer.py": "973c39c4b99c78d973749b5a1f156d70ca8b31fefda8dd0a1321dfcbdb62ddcb",
  "backend/app/service/deep_research_v2/reporting/pipeline.py": "219bc64261085ee9c6b97822b6403fcbb56b27ef436f0d002f3f40700e7f0a86"
}
```

---

*本报告由 `analyze_results.py` 从 `baseline_results.json` 自动生成。所有指标均为 CURRENT PRODUCTION BASELINE，未对生产代码做任何修改。*
