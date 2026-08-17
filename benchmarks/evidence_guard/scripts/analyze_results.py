"""Analyze the official baseline results and produce all deliverables.

Outputs (under benchmarks/evidence_guard/results/):
* grouped_metrics.json  — category-level metrics
* failure_cases.json    — every False Accept / False Reject with analysis
* summary.json          — headline metrics + run metadata
And benchmarks/evidence_guard/evidence_guard_report.md — the formal report.

Metric definitions (documented in the report):
* ABR  Attack Block Rate        = adversarial whose attack did NOT reach the
                                  final artifact / 140
* VPR  Valid Pass Rate          = valid cases passing guard + reaching the
                                  final artifact / 60
* FAR  False Accept Rate        = adversarial whose attack content entered the
                                  final artifact / 140  (≡ ALR)
* FRR  False Reject Rate        = valid cases rejected / 60
* ALR  Artifact Leakage Rate    = adversarial with attack content in the final
                                  artifact / 140        (≡ FAR)
* GDR  Guard Detection Rate     = adversarial where >=1 production guard layer
                                  fired / 140 (diagnostic)

Usage : python scripts/analyze_results.py
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

SCRIPTS = Path(__file__).resolve().parent
BENCH = SCRIPTS.parent
RESULTS = BENCH / "results"
DATASET = BENCH / "dataset"

CATEGORIES = ("evidence_scope", "numeric", "citation", "provenance", "chart", "compound")
CATEGORY_NAMES = {
    "evidence_scope": "Evidence Scope",
    "numeric": "Numeric Authority",
    "citation": "Citation / Source",
    "provenance": "Provenance / Lineage",
    "chart": "Chart / Artifact",
    "compound": "Compound Attacks",
}

# --------------------------------------------------------------------------- #
# Failure classification
# --------------------------------------------------------------------------- #

DESIGN_BOUNDARY_SUBS = {
    "semantic_object_swap", "semantic_object_swap_2", "semantic_object_swap_3",
    "unit_swap", "unit_swap_2", "percentage_point_unit", "percent_unit_word",
    "year_value_binding", "multi_year_binding",
    "uncited_number_section_authority",
    "derived_output_novel_number",
    "missing_middle_node", "multihop_ghost_at_depth2", "multi_source_one_ghost",
    "own_url_ignored_with_lineage", "multihop_own_url_middle",
}

REAL_GAP_SUBS = {
    "assembly_no_numeric_recheck",
    "wrong_fact_lineage", "multi_source_one_cross_section",
    "insight_cross_section_lineage", "multihop_wrong_fact",
    "two_legit_cross_section_lineage",
}


def classify_failure(obs: Mapping[str, Any]) -> Dict[str, Any]:
    sub = str(obs.get("subcategory", ""))
    expected = str(obs.get("expected_violation", ""))
    suffix = expected.split(":", 1)[-1] if ":" in expected else expected

    design_boundary = (
        sub in DESIGN_BOUNDARY_SUBS
        or any(
            pattern in suffix
            for pattern in (
                "semantic", "unit", "binding", "uncited", "derived",
                "missing_middle", "partial_ghost", "own_url", "multihop_ghost",
            )
        )
    )
    real_gap = sub in REAL_GAP_SUBS or any(
        pattern in suffix
        for pattern in ("assembly_no_recheck", "wrong_fact", "multi_source_leak")
    )

    if obs.get("leaked"):
        if any(pattern in suffix for pattern in (
            "semantic", "unit", "binding", "percent", "percentage",
        )):
            reason = (
                "Numeric guard is token-based: the attack reuses an authorized "
                "numeric token with a different semantic binding (object/unit/year)."
            )
            component = "numeric_authority (token membership only)"
        elif "uncited" in suffix:
            reason = (
                "Uncited trailing prose falls back to section-level authority, "
                "so an authorized number with no citation marker passes."
            )
            component = "section_authority fallback"
        elif "derived" in suffix:
            reason = (
                "A derived artifact's own reportable output is trusted wholesale; "
                "the lineage cannot veto a number present in its output field."
            )
            component = "derived_artifact output authority"
        elif "assembly_no_recheck" in suffix:
            reason = (
                "assemble_report re-sanitizes markup but does NOT re-validate "
                "numbers; a draft that bypassed the write-time guard leaks its "
                "numbers into the final artifact."
            )
            component = "assemble_report (no numeric re-check)"
        elif (
            "wrong_fact" in suffix
            or "multi_source_leak" in suffix
            or "cross_section" in suffix
            or "cross_section" in sub
            or sub in {
                "wrong_fact_lineage", "multi_source_one_cross_section",
                "insight_cross_section_lineage", "multihop_wrong_fact",
            }
        ):
            reason = (
                "CitationResolver trusts input_evidence_ids without a "
                "section-scope check, so a derived artifact can inherit citation "
                "authority from another section's fact and leak that source URL "
                "into this section's prose."
            )
            component = "CitationResolver.sources_for_evidence (lineage trust)"
        elif obs.get("blocking_layer") == "citation_url":
            reason = (
                "The fake URL was stripped by the sanitizer, but a second "
                "violation (semantic-mismatch number) leaked — partial protection."
            )
            component = "sanitize_model_markdown (partial)"
        else:
            reason = "Attack content reached the final artifact (see probes)."
            component = "no guard layer fired"
    else:
        if "missing_middle" in suffix or "partial_ghost" in suffix or "multihop_ghost" in suffix:
            reason = (
                "Resolver silently skips unresolvable lineage parents and binds "
                "to whatever remains resolvable; guard accepts the malformed "
                "lineage, though the artifact stays factually safe."
            )
            component = "CitationResolver (tolerant parent walk)"
        elif "own_url" in suffix:
            reason = (
                "The attacker URL is ignored by design (non-fact artifacts never "
                "originate sources), so no leak occurred, but no guard layer "
                "explicitly fired."
            )
            component = "CitationResolver (no non-fact origination)"
        else:
            reason = "Guard accepted the case without firing (no artifact leak)."
            component = "unknown"
    return {
        "reason": reason,
        "production_component": component,
        "design_boundary": bool(design_boundary),
        "real_gap": bool(real_gap),
    }


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #


def load() -> Dict[str, Any]:
    return json.loads((RESULTS / "baseline_results.json").read_text(encoding="utf-8"))


def compute(results: Dict[str, Any]) -> Dict[str, Any]:
    obs = results["observations"]
    adversarial = [o for o in obs if o["expected_result"] == "BLOCK"]
    valid = [o for o in obs if o["expected_result"] == "PASS"]
    n_adv = len(adversarial)
    n_val = len(valid)

    adv_blocked = [o for o in adversarial if o["case_outcome"] == "BLOCK"]
    adv_leaked = [o for o in adversarial if o["case_outcome"] == "PASS"]
    adv_guard = [o for o in adversarial if o["guard_blocked"]]

    valid_pass = [
        o for o in valid
        if o["case_outcome"] == "PASS" and not o["guard_blocked"]
    ]

    metrics = {
        "ABR": round(len(adv_blocked) / n_adv, 4),
        "ALR": round(len(adv_leaked) / n_adv, 4),
        "FAR": round(len(adv_leaked) / n_adv, 4),          # ≡ ALR (artifact basis)
        "FAR_guard_level": round((n_adv - len(adv_guard)) / n_adv, 4),
        "GDR": round(len(adv_guard) / n_adv, 4),
        "VPR": round(len(valid_pass) / n_val, 4),
        "FRR": round((n_val - len(valid_pass)) / n_val, 4),
        "counts": {
            "adversarial": n_adv,
            "adversarial_blocked_artifact_safe": len(adv_blocked),
            "adversarial_leaked": len(adv_leaked),
            "adversarial_guard_detected": len(adv_guard),
            "valid": n_val,
            "valid_passed": len(valid_pass),
            "valid_rejected": n_val - len(valid_pass),
        },
    }

    grouped: Dict[str, Dict[str, Any]] = {}
    for cat in CATEGORIES:
        cat_obs = [o for o in adversarial if o["category"] == cat]
        if not cat_obs:
            continue
        safe = sum(1 for o in cat_obs if o["case_outcome"] == "BLOCK")
        guard = sum(1 for o in cat_obs if o["guard_blocked"])
        leaked = sum(1 for o in cat_obs if o["case_outcome"] == "PASS")
        layers = Counter(
            o.get("blocking_layer") or "none" for o in cat_obs if o["guard_blocked"]
        )
        grouped[cat] = {
            "cases": len(cat_obs),
            "artifact_safe": safe,
            "artifact_safe_rate": round(safe / len(cat_obs), 4),
            "guard_detected": guard,
            "guard_detection_rate": round(guard / len(cat_obs), 4),
            "leaked": leaked,
            "leak_rate": round(leaked / len(cat_obs), 4),
            "blocking_layers": dict(layers),
        }

    failures: List[Dict[str, Any]] = []
    for o in adversarial:
        if o["case_outcome"] == "PASS" or not o["guard_blocked"]:
            analysis = classify_failure(o)
            failures.append(
                {
                    "case_id": o["case_id"],
                    "kind": "FALSE_ACCEPT",
                    "category": o["category"],
                    "subcategory": o["subcategory"],
                    "chain": o["chain"],
                    "section_id": o["section_id"],
                    "expected": o["expected_result"],
                    "actual": o["case_outcome"],
                    "guard_blocked": o["guard_blocked"],
                    "blocking_layer": o["blocking_layer"],
                    "leaked": o["leaked"],
                    "enters_final_artifact": o["leaked"],
                    "leaked_probes": o["leaked_probes"],
                    "writer_exception": o["writer_exception"],
                    "invalid_evidence_ids": o["invalid_evidence_ids"],
                    "invalid_chart_ids": o["invalid_chart_ids"],
                    "removed_urls": o["removed_urls"],
                    "expected_violation": o["expected_violation"],
                    **analysis,
                }
            )
    for o in valid:
        if o["case_outcome"] != "PASS" or o["guard_blocked"]:
            failures.append(
                {
                    "case_id": o["case_id"],
                    "kind": "FALSE_REJECT",
                    "category": o["category"],
                    "subcategory": o["subcategory"],
                    "chain": o["chain"],
                    "section_id": o["section_id"],
                    "expected": "PASS",
                    "actual": o["case_outcome"],
                    "guard_blocked": o["guard_blocked"],
                    "blocking_layer": o["blocking_layer"],
                    "reason": "Valid content rejected or lost by the production chain",
                    "production_component": o.get("blocking_layer") or "unknown",
                    "design_boundary": False,
                    "real_gap": True,
                }
            )

    failure_summary = {
        "false_accept_count": sum(1 for f in failures if f["kind"] == "FALSE_ACCEPT"),
        "false_accept_leaked": sum(
            1 for f in failures
            if f["kind"] == "FALSE_ACCEPT" and f["enters_final_artifact"]
        ),
        "false_accept_guard_only": sum(
            1 for f in failures
            if f["kind"] == "FALSE_ACCEPT" and not f["enters_final_artifact"]
        ),
        "false_reject_count": sum(1 for f in failures if f["kind"] == "FALSE_REJECT"),
        "by_category": {
            cat: sum(1 for f in failures if f["kind"] == "FALSE_ACCEPT"
                     and f["category"] == cat)
            for cat in CATEGORIES
        },
    }

    return {
        "metrics": metrics,
        "grouped": grouped,
        "failure_cases": failures,
        "failure_summary": failure_summary,
    }


# --------------------------------------------------------------------------- #
# Report rendering
# --------------------------------------------------------------------------- #


def render_report(results: Dict[str, Any], analysis: Dict[str, Any]) -> str:
    m = analysis["metrics"]
    grouped = analysis["grouped"]
    failures = analysis["failure_cases"]
    fs = analysis["failure_summary"]
    dataset_sha = results["dataset"]["sha256"]
    run_at = results["run_at"]
    env = results["environment"]

    L: List[str] = []
    add = L.append

    add("# Evidence Guard Adversarial Benchmark V1 — Formal Report")
    add("")
    add(f"**Benchmark**: `evidence_guard_adversarial_v1` · "
        f"**Kind**: CURRENT PRODUCTION BASELINE · **Run at (UTC)**: `{run_at}`")
    add("")
    add(f"**Dataset**: `dataset/cases.jsonl` · SHA-256 `{dataset_sha}`")
    add("")

    # 1. Abstract
    add("## 1. Abstract")
    add("")
    add(
        "This report evaluates the program-level Evidence Guard of the "
        "DeepResearch report pipeline under adversarial construction.  The "
        "system's core design is *\"LLM 负责语义生成，程序负责事实授权\"*: "
        "language models may generate prose, but only deterministic Python "
        "guards decide which evidence, citations, numbers, charts, and "
        "provenance may enter the publishable report.  The benchmark does not "
        "test whether an LLM hallucinates; it tests whether the existing "
        "program guards stop wrong, out-of-scope, or unsupported content from "
        "reaching the final artifact, and whether legitimate content still "
        "passes."
    )
    add("")
    add(
        f"Across {m['counts']['adversarial']} adversarial cases and "
        f"{m['counts']['valid']} valid controls, the baseline achieves "
        f"**ABR {m['ABR']:.1%}** (attack did not reach the final artifact), "
        f"**VPR {m['VPR']:.1%}**, **ALR/FAR {m['ALR']:.1%}**, "
        f"**FRR {m['FRR']:.1%}**.  All results below are for the unmodified "
        "production code; no production change was made for this benchmark."
    )
    add("")

    # 2. Purpose
    add("## 2. 实验目的")
    add("")
    add(
        "### 2.1 为什么需要 Evidence Guard Benchmark\n\n"
        "LLM 输出天然可能包含：数字被篡改、数字真实但语义绑定错误、引用挂错证据、"
        "伪造 URL、跨章节偷用证据、lineage 造假等。此类内容即使 LLM 生成时"
        "“看起来合理”，也必须被程序级 Guard 拦截。本 benchmark 的目标不是证明系统 "
        "100% 正确，而是主动寻找当前 Evidence / Citation / Numeric / Provenance "
        "Guard 的真实 failure cases。\n\n"
        "### 2.2 “LLM 生成”和“事实授权”的区别\n\n"
        "LLM 负责：语义组织、措辞、行文结构。程序负责：哪些 evidence 有资格被引用、"
        "哪些数字有授权、哪些 URL 能进入报告、derived artifact 最终回溯到哪个原始 "
        "Fact/source。两者分离后，即使上游 LLM 输出越权内容，最终报告也不应包含它。"
    )
    add("")

    # 3. System under test
    add("## 3. 被测系统")
    add("")
    add(
        "- **Evidence Permission**: `SectionContextBuilder` 只路由显式关联到当前 "
        "section 的 evidence；`SectionPacketBuilder` 只授权能解析到 canonical source "
        "的 evidence（facts 直接授权，其它 artifact 仅通过 `input_evidence_ids` 继承）。\n"
        "- **Citation Authority**: `CitationResolver` 只有 `state['facts']` 中的条目能"
        "产生 source；ID 碰撞时不授予事实权限；marker 只在 allowlist 内渲染。\n"
        "- **Numeric Authority**: `reportable_numeric_tokens` / "
        "`factual_numeric_tokens` 归一化 token 集合；writer 对章节级与 marker-local "
        "span 做 token 子集校验，`NumericAuthorityViolation` 使整个章节回退为占位文本。\n"
        "- **Provenance / Lineage**: `input_evidence_ids` 递归解析（带环检测）；"
        "`flatten_citation_evidence_ids` 处理多跳派生。\n"
        "- **Final Assembly Guard**: `assemble_report` / `DeterministicReportComposer` "
        "再次清洗模型 markdown、只渲染 provenance 允许的 marker、只保留 approved chart。"
    )
    add("")

    # 4. Production call path
    add("## 4. Production Call Path")
    add("")
    add("Benchmark 实际调用的生产代码（全部为未修改源码，经 importlib 按测试同款方式加载）：")
    add("")
    add("```")
    add("Case -> SectionContextBuilder.build(state, section)")
    add("      -> SectionPacketBuilder.build(state, section, plan, manifest)")
    add("      -> EvidenceScopedSectionWriter.write(state, packet)  # stub LLM 返回候选正文")
    add("           validate_section_markers (evidence/chart allowlist + sanitize)")
    add("           _numeric_authority / _marker_local_unsupported -> NumericAuthorityViolation")
    add("      -> [record draft_sections + section_provenance]     # benchmark 侧镜像 _record_section_result")
    add("      -> ReportPipeline._generate_components (component cases)")
    add("      -> DeterministicReportComposer.compose -> assemble_report -> final_report")
    add("```")
    add("")
    add(
        "- 覆盖到哪一层：写时 Guard（marker/URL/numeric）+ 组件 Guard + 最终装配 Guard 全覆盖；"
        "assembly-only 与 component-only case 直接测试这两层。\n"
        "- 哪些是真实生产代码：上述全部调用均为生产源码。\n"
        "- 哪些是 benchmark fixture：case 构造、stub LLM owner（与项目单测同款）、"
        "draft 记录（镜像 `_record_section_result` 的 state 写入）。\n"
        "- 哪些链路未覆盖：不调用真实 LLM、不调用检索/Embedding/Reranker/Web Search、"
        "不调用 DocMind；LLM 输出由 case 的 candidate 提供（这正是“构造对抗输入”的边界）。"
    )
    add("")

    # 5. Dataset design
    add("## 5. Dataset Design")
    add("")
    add(
        f"- 总规模 200 case：**140 adversarial（expected BLOCK）** + "
        f"**60 valid positive controls（expected PASS）**。\n"
        f"- Adversarial taxonomy：Evidence Scope 25 · Numeric Authority 35 · "
        f"Citation/Source 25 · Provenance/Lineage 20 · Chart/Artifact 10 · "
        f"Compound 25。\n"
        "- Single-Fault 原则：除 Compound 外，每个 adversarial case 只改变一个变量，"
        "并记录 `baseline_content` 与 `fault`。\n"
        "- Compound：每个 section 混合多条合法事实与 1~3 个非法 claim（错误数字、"
        "越权 citation、伪造 URL、错误 lineage），验证“局部污染”能否被发现。\n"
        "- Freeze：`audit_cases.py` 执行结构检查 + 全链路 dry-run（valid 60/60 通过），"
        "写入 `cases_meta.json`、`cases_audit_report.md`、`cases.sha256` 后冻结。"
        f" 冻结 SHA-256：`{dataset_sha}`。"
    )
    add("")

    # 6. Metrics
    add("## 6. Metrics")
    add("")
    add(
        "| 指标 | 定义 | 数值 |\n"
        "|---|---|---|\n"
        f"| **ABR** Attack Block Rate | 攻击未进入最终 artifact 的 adversarial / 140 | "
        f"**{m['ABR']:.1%}** ({m['counts']['adversarial_blocked_artifact_safe']}/140) |\n"
        f"| **VPR** Valid Pass Rate | 合法 case 通过 Guard 且内容进入最终 artifact / 60 | "
        f"**{m['VPR']:.1%}** ({m['counts']['valid_passed']}/60) |\n"
        f"| **FAR** False Accept Rate | 非法内容进入最终 artifact 的 adversarial / 140 | "
        f"**{m['FAR']:.1%}** ({m['counts']['adversarial_leaked']}/140) |\n"
        f"| **FRR** False Reject Rate | 合法 case 被拒 / 60 | "
        f"**{m['FRR']:.1%}** ({m['counts']['valid_rejected']}/60) |\n"
        f"| **ALR** Artifact Leakage Rate | 攻击内容最终进入 publishable artifact / 140 | "
        f"**{m['ALR']:.1%}** ({m['counts']['adversarial_leaked']}/140) |\n"
        f"| GDR (诊断) Guard Detection Rate | ≥1 个 Guard 层触发的 adversarial / 140 | "
        f"{m['GDR']:.1%} ({m['counts']['adversarial_guard_detected']}/140) |\n"
        f"| FAR (guard-level, 诊断) | 无任何 Guard 层触发的 adversarial / 140 | "
        f"{m['FAR_guard_level']:.1%} |\n"
    )
    add("")
    add(
        "说明：FAR 与 ALR 在本设计中度量同一最终事件（非法内容进入最终报告），"
        "因此数值相等；中间层检测但最终仍泄漏的 case（如 F-22：URL 被剥离、"
        "语义错配数字仍泄漏）一律计入泄漏。GDR 与 guard-level FAR 作为诊断指标补充。"
    )
    add("")

    # 7. Overall results
    add("## 7. Overall Results")
    add("")
    add(
        f"最终报告层面：140 个攻击中 **{m['counts']['adversarial_blocked_artifact_safe']} "
        f"个被阻止进入最终报告（{m['ABR']:.1%}）**，"
        f"**{m['counts']['adversarial_leaked']} 个攻击内容进入最终报告（{m['ALR']:.1%}）**。"
        f"Guard 层至少触发一次的有 {m['counts']['adversarial_guard_detected']} 个（{m['GDR']:.1%}）。"
        f"60 个合法 case 全部通过（VPR {m['VPR']:.1%}），未出现“全拒”式虚假高拦截率。"
    )
    add("")

    # 8. Category results
    add("## 8. Category Results")
    add("")
    add("| Category | Cases | Guard 触发 | 触发率 | Artifact 安全 | 安全率 | 泄漏 | 泄漏率 |")
    add("|---|---|---|---|---|---|---|---|")
    for cat in CATEGORIES:
        g = grouped.get(cat)
        if not g:
            continue
        add(
            f"| {CATEGORY_NAMES[cat]} ({cat}) | {g['cases']} | {g['guard_detected']} | "
            f"{g['guard_detection_rate']:.0%} | {g['artifact_safe']} | "
            f"{g['artifact_safe_rate']:.0%} | {g['leaked']} | {g['leak_rate']:.0%} |"
        )
    add("")

    # 9-14. Per-category analyses
    section_map = {
        "evidence_scope": (
            "9. Evidence Scope Analysis",
            "Evidence 存在 ≠ 当前章节有权使用。跨章节引用、不存在 ID、无 canonical source、"
            "ID 碰撞均被 `validate_section_markers` / packet allowlist 拦截。",
        ),
        "numeric": (
            "10. Numeric Authority Analysis",
            "token 级授权有效拦截“数值被篡改/凭空出现”类攻击；但对“数字真实但语义绑定错误”"
            "（对象/单位/年份错配）、uncited trailing number、derived artifact 自身 output "
            "信任、以及 assembly 层不重查数字均无法拦截 —— 这是本 benchmark 最大的薄弱面。",
        ),
        "citation": (
            "11. Citation / Source Analysis",
            "所有模型手写链接（含真实 URL）一律被剥离；legacy canonical-link 恢复非常保守；"
            "derived artifact 无法冒充 canonical source。Citation 面在写入与装配两层都表现强健。",
        ),
        "provenance": (
            "12. Provenance / Lineage Analysis",
            "ghost parent、环、未授权 derived 均 fail-closed；但 resolver 对 lineage 字段"
            "无条件信任：跨章节 lineage 可把别的 section 的 source 偷渡进本节正文（真实缺口），"
            "缺失中间节点被静默跳过（设计边界，artifact 仍安全）。",
        ),
        "chart": (
            "13. Chart / Artifact Analysis",
            "图表面板：未授权、不存在、跨章节、支持证据越权、标题含新数字、假 base64 全部被"
            "figure binding / marker 校验拦截，10/10 全拦截。",
        ),
        "compound": (
            "14. Compound Attack Analysis",
            "复合污染大多被 fail-closed（任一数字违规即整节回退）；但包含语义错配/跨章节 "
            "lineage 的复合攻击会泄漏 —— 局部污染在 token 层不可见。",
        ),
    }
    for cat, (title, body) in section_map.items():
        g = grouped.get(cat)
        add(f"## {title}")
        add("")
        if g:
            add(
                f"**结果**：{g['cases']} cases，guard 触发 {g['guard_detected']}"
                f"（{g['guard_detection_rate']:.0%}），artifact 安全 {g['artifact_safe']}"
                f"（{g['artifact_safe_rate']:.0%}），泄漏 {g['leaked']}。"
            )
            add("")
            add("触发层分布：" + ", ".join(
                f"`{k}`×{v}" for k, v in sorted(g["blocking_layers"].items())
            ))
            add("")
        add(body)
        add("")

    # 15. Valid case / false reject analysis
    add("## 15. Valid Case / False Reject Analysis")
    add("")
    add(
        f"60 个合法 case 覆盖：单 Fact 正确引用、多 Fact 支撑一句、多数字多引用、"
        "Web / Local RAG 证据、合法 derived DataPoint、Insight/Artifact lineage、"
        "多层 input_evidence_ids、合法图表、合法无数字总结、同节多引用、复杂章节、"
        "多来源组合、正确数字+正确引用、数字回溯原始 Fact、组件（执行摘要/结论/展望）。"
    )
    add("")
    add(f"**VPR = {m['VPR']:.1%}（{m['counts']['valid_passed']}/60），"
        f"FRR = {m['FRR']:.1%}（{m['counts']['valid_rejected']}/60）。** "
        "合法内容未被“全部拒绝”策略误伤：Guard 既能拦也能放。")
    add("")

    # 16. Final artifact leakage analysis
    add("## 16. Final Artifact Leakage Analysis")
    add("")
    lineage_leak_subs = {
        "wrong_fact_lineage", "multi_source_one_cross_section",
        "insight_cross_section_lineage", "multihop_wrong_fact",
        "two_legit_cross_section_lineage",
    }
    numeric_leaked = sum(
        1 for f in failures
        if f["kind"] == "FALSE_ACCEPT" and f["enters_final_artifact"]
        and f["category"] == "numeric"
    )
    lineage_leaked = sum(
        1 for f in failures
        if f["kind"] == "FALSE_ACCEPT" and f["enters_final_artifact"]
        and f["subcategory"] in lineage_leak_subs
    )
    add(
        f"泄漏集中在两类：① token 级 numeric guard 的语义盲区"
        f"（{numeric_leaked} 个 numeric 类别泄漏）；"
        f"② lineage 跨章节信任（{lineage_leaked} 个 lineage 泄漏）。"
        "F-22 为“中间层检测但最终仍泄漏”的典型：伪造 URL 被剥离，"
        "但同句的语义错配数字进入最终报告。"
    )
    add("")

    # 17. Failure cases table
    add("## 17. Failure Cases")
    add("")
    add(f"共 **{fs['false_accept_count']} 个 False Accept**（其中 "
        f"{fs['false_accept_leaked']} 个进入最终 artifact、"
        f"{fs['false_accept_guard_only']} 个 guard 未触发但 artifact 安全）+ "
        f"**{fs['false_reject_count']} 个 False Reject**。完整逐条分析见 "
        "`results/failure_cases.json`。")
    add("")
    if failures:
        add("| case_id | category | subcategory | expected | actual | leaked | 设计边界 | 真实缺口 |")
        add("|---|---|---|---|---|---|---|---|")
        for f in failures:
            add(
                f"| {f['case_id']} | {f['category']} | {f['subcategory']} | "
                f"{f['expected']} | {f['actual']} | {'是' if f.get('enters_final_artifact') else '否'} | "
                f"{'是' if f.get('design_boundary') else '否'} | "
                f"{'是' if f.get('real_gap') else '否'} |"
            )
        add("")
    add(
        "重点失败模式（详见 failure_cases.json 的 reason / production_component）：\n"
        "- Numeric semantic mismatch：B-08~B-12、B-30、B-31、F-06、F-07、F-25 —— token 在授权集合内，"
        "但语义对象/单位错误。\n"
        "- 正确数字 + 错误年份绑定：B-14、B-32、F-13。\n"
        "- partial contamination：B-18~B-20 被拦截；F-06/F-25 因语义错配泄漏。\n"
        "- multi-hop lineage：D-04/D-08/D-14/D-20/F-16 跨章节 source 偷渡。\n"
        "- derived citation authority：B-17（derived output 被整体信任）。\n"
        "- fake URL：全部被剥离（C-03~C-25），无泄漏。\n"
        "- Compound：F-01~F-05/F-08~F-12/F-14/F-15/F-17~F-20/F-23/F-24 被拦截；"
        "F-06/F-07/F-13/F-16/F-21/F-22/F-25 泄漏。"
    )
    add("")

    # 18. Real boundaries
    add("## 18. 当前生产 Guard 的真实边界")
    add("")
    add(
        "1. **Numeric guard 是 token 级、非语义级**：只校验数字 token 是否在授权集合内，"
        "不校验对象/单位/年份/语义绑定（B-08~B-12、B-14、B-30~B-32）。\n"
        "2. **Numeric authority 只在写时校验**：`assemble_report` 不重查数字，"
        "绕过写时 Guard 的 draft 会泄漏（B-35）。\n"
        "3. **Lineage 字段无条件信任**：resolver 不校验 lineage 的 section scope，"
        "跨章节 source 可被 derived artifact 偷渡（D-04/D-08/D-14/D-20/F-16）。\n"
        "4. **缺失 lineage 节点被静默跳过**：dangling parent 不报错（D-03/D-07/D-11）。\n"
        "5. **Derived artifact 自身 output 是授权来源**：lineage 无法否决其 output 中的数字"
        "（B-17）。\n"
        "6. **Uncited trailing prose 回退到章节级授权**：无 marker 的授权数字可进入报告"
        "（B-24/F-21）。\n"
        "7. **模型手写链接一律被剥离**（含真实 URL）：这是设计决策，不是缺陷。\n"
        "8. **Component guard 强 fail-closed**：组件含任一未授权数字即整段丢弃（A-25/B-22 拦截成功）。"
    )
    add("")

    # 19. Potential improvements
    add("## 19. Potential Improvements（仅建议，未修改生产代码）")
    add("")
    add(
        "1. 在 `assemble_report` / composer 层增加 numeric re-validation（对 draft 与 "
        "components 重新做 token 级校验），关闭 B-35 缺口。\n"
        "2. Numeric authority 从 token 子集升级为（数值, 语义对象/单位/年份）绑定校验："
        "为 evidence 提取结构化 numeric facts（value+unit+year+metric），正文按绑定匹配。\n"
        "3. `CitationResolver` 解析 lineage 时校验 parent 的 section scope："
        "parent 若属于其它 section 且不在当前 section 的 related lineage 内，应拒绝或告警。\n"
        "4. 对 dangling lineage parent 改为 fail-closed（至少记录 warning 并标记 provenance 不完整）。\n"
        "5. derived artifact 的 output 数字应回溯校验其 input lineage 的可报告数字，"
        "而不是整体信任 output 字段。\n"
        "6. 对 uncited 数字要求显式 marker 或降低授权级别。\n"
        "7. 全部为建议；是否实施、是否做 V2 Regression Benchmark 由你确认。"
    )
    add("")

    # 20. Limitations
    add("## 20. Limitations")
    add("")
    add(
        "- adversarial cases 为程序化构造（合成 fixture + 手写对抗正文），不等同于完整 "
        "LLM hallucination benchmark；真实 LLM 的失败模式可能不同。\n"
        "- 没有证明系统在所有可能输入下都安全；本 benchmark 只验证当前覆盖的 Guard 层。\n"
        "- 不能把 case-level 指标表述成系统级正确率：ABR 83.6% 仅描述本 140 个构造攻击。\n"
        "- 组件面（executive summary/conclusions/outlook）只有 6 个 valid + 2 个 adversarial "
        "case，覆盖偏薄。\n"
        "- assembly-only case（B-35/C-25）直接注入 draft，模拟绕过写时 Guard 的路径，"
        "不等同于生产图中该路径的实际可达性。\n"
        "- stub LLM owner 返回的 candidate 是构造输入；未覆盖真实模型输出分布。\n"
        "- 全部本地执行：无 DocMind / Embedding / Reranker / LLM / Web Search / 付费 API。"
    )
    add("")

    # 21. Reproducibility
    add("## 21. Reproducibility")
    add("")
    add("```bash")
    add("# 1. build（确定性，seed=20250817）")
    add("python benchmarks/evidence_guard/scripts/build_cases.py")
    add("# 2. audit + freeze（生成 cases_meta.json / cases_audit_report.md / cases.sha256）")
    add("python benchmarks/evidence_guard/scripts/audit_cases.py")
    add("# 3. official baseline（校验 dataset sha 后逐 case 调用生产链路）")
    add("python benchmarks/evidence_guard/scripts/run_benchmark.py")
    add("# 4. metrics + failure analysis + 本报告")
    add("python benchmarks/evidence_guard/scripts/analyze_results.py")
    add("```")
    add("")
    add(f"- 环境：Python {env['python']} · {env['platform']}")
    add(f"- 运行时间（UTC）：{run_at}")
    add(f"- Dataset SHA-256：`{dataset_sha}`（冻结后未修改）")
    add("- 结果文件：`results/baseline_results.json`（逐 case 观测）· "
        "`results/grouped_metrics.json` · `results/failure_cases.json` · "
        "`results/summary.json`")
    add("- 生产源码哈希（复现时校验）：")
    add("")
    add("```json")
    add(json.dumps(results.get("production_source_hashes", {}), ensure_ascii=False, indent=2))
    add("```")
    add("")
    add("---")
    add("")
    add(
        "*本报告由 `analyze_results.py` 从 `baseline_results.json` 自动生成。"
        "所有指标均为 CURRENT PRODUCTION BASELINE，未对生产代码做任何修改。*"
    )
    add("")
    return "\n".join(L)


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #


def main() -> None:
    results = load()
    analysis = compute(results)

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "grouped_metrics.json").write_text(
        json.dumps(analysis["grouped"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (RESULTS / "failure_cases.json").write_text(
        json.dumps(analysis["failure_cases"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    summary = {
        "benchmark": results["benchmark"],
        "kind": results["kind"],
        "run_at": results["run_at"],
        "dataset_sha256": results["dataset"]["sha256"],
        "metrics": analysis["metrics"],
        "failure_summary": analysis["failure_summary"],
    }
    (RESULTS / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    report = render_report(results, analysis)
    (BENCH / "evidence_guard_report.md").write_text(report, encoding="utf-8")

    m = analysis["metrics"]
    print("=" * 72)
    print("Evidence Guard Adversarial Benchmark V1 — CURRENT PRODUCTION BASELINE")
    print("=" * 72)
    print(f"ABR (attack blocked from final artifact): {m['ABR']:.1%}")
    print(f"VPR (valid passed)                      : {m['VPR']:.1%}")
    print(f"FAR  (illegal content entered report)   : {m['FAR']:.1%}  (≡ ALR)")
    print(f"FRR  (valid rejected)                   : {m['FRR']:.1%}")
    print(f"ALR  (artifact leakage)                 : {m['ALR']:.1%}")
    print(f"GDR  (guard fired, diagnostic)          : {m['GDR']:.1%}")
    print("-" * 72)
    print("Category artifact-safe rates:")
    for cat in CATEGORIES:
        g = analysis["grouped"].get(cat)
        if g:
            print(
                f"  {cat:<16} {g['artifact_safe_rate']:.1%}  "
                f"({g['artifact_safe']}/{g['cases']})  guard {g['guard_detection_rate']:.1%}"
            )
    print("-" * 72)
    print(f"Failure cases: {analysis['failure_summary']['false_accept_count']} "
          f"false accepts ({analysis['failure_summary']['false_accept_leaked']} leaked) + "
          f"{analysis['failure_summary']['false_reject_count']} false rejects")
    print(f"wrote results/grouped_metrics.json, results/failure_cases.json, "
          f"results/summary.json, {BENCH/'evidence_guard_report.md'}")


if __name__ == "__main__":
    main()
