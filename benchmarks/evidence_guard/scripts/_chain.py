"""Deterministic execution of one benchmark case through the production chain.

This module is benchmark scaffolding only: it constructs inputs, calls the
unmodified production modules, and records PASS/BLOCK observations.  It never
re-implements a validator.

Three chain modes, mirroring the production call paths that can run without an
LLM:

* ``section``  : SectionContextBuilder -> SectionPacketBuilder ->
                 EvidenceScopedSectionWriter.write (stub LLM returns the case's
                 candidate section) -> record draft/provenance ->
                 DeterministicReportComposer.compose
* ``component``: ReportPipeline._generate_components (stub LLM returns the
                 case's candidate components) -> DeterministicReportComposer
* ``assembly`` : candidate content is injected straight into
                 ``draft_sections`` (simulating a draft that bypassed the
                 write-time guard, e.g. a legacy checkpoint) ->
                 DeterministicReportComposer.compose
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Mapping

# Production placeholder emitted by ReportPipeline._record_numeric_validation_gap
# and _record_gap_section when a section is blocked or has no evidence.
NUMERIC_GAP_TEXT = (
    "本章节生成结果包含无法由本章可追溯证据验证的数值表述，"
    "因此未发布该结果；该验证缺口已进入后续质量审核链路。"
)
EVIDENCE_GAP_TEXT = (
    "当前未检索到与本章节明确关联且可追溯的证据，"
    "因此暂不形成事实性结论；该证据缺口已进入后续质量审核与补充研究链路。"
)

_STATE_COLLECTIONS = (
    "facts",
    "data_points",
    "time_series",
    "distributions",
    "insights",
    "insight_records",
    "derived_artifacts",
    "charts",
    "hypotheses",
)


class StubOwner:
    """Minimal LLM-owner stand-in returning the case's candidate output.

    Mirrors the stub used by the project's own unit tests: ``call_llm`` is a
    no-op and ``parse_json_response`` returns the canned model output.  No
    external service is contacted.
    """

    def __init__(self, candidate: Mapping[str, Any]):
        self.candidate = dict(candidate)

    async def call_llm(self, **_kwargs: Any) -> str:
        return "benchmark-stub-response"

    def parse_json_response(self, _response: Any) -> Dict[str, Any]:
        return self.candidate

    def add_message(self, *_args: Any, **_kwargs: Any) -> None:
        pass


def build_state(prod: Mapping[str, Any], case: Mapping[str, Any]) -> Dict[str, Any]:
    """Construct a fresh production-shaped ResearchState from case fixtures."""
    state = prod["state"].create_initial_state(
        str(case.get("query", "evidence-guard-benchmark")),
        "evidence-guard-bench",
    )
    state["outline"] = list(case.get("outline", []))
    fixtures = case.get("fixtures", {}) or {}
    for key in _STATE_COLLECTIONS:
        state[key] = list(fixtures.get(key, []))
    return state


def _section_by_id(state: Mapping[str, Any], section_id: str) -> Dict[str, Any]:
    for item in state.get("outline", []):
        if str(item.get("id", "")) == section_id:
            return dict(item)
    raise ValueError(f"section {section_id} not in outline")


def _record_draft(
    state: Dict[str, Any],
    section_id: str,
    content: str,
    used_evidence_ids: List[str],
    used_chart_ids: List[str],
) -> None:
    """Mirror ReportPipeline._record_section_result's durable-state writes."""
    state.setdefault("draft_sections", {})[section_id] = content
    state.setdefault("section_provenance", {})[section_id] = {
        "evidence_ids": list(used_evidence_ids),
        "figure_ids": list(used_chart_ids),
    }


def _apply_seeded_drafts(
    prod: Mapping[str, Any],
    state: Dict[str, Any],
    case: Mapping[str, Any],
    *,
    exclude_section_id: str | None,
) -> None:
    """Record pre-built drafts for sections not written by the primary guard.

    Mirrors production durable-state writes for sections that in this case are
    fixtures (e.g. sibling sections of a multi-section report).  The primary
    section (``exclude_section_id``) is never overwritten.
    """
    provenance = case.get("section_provenance", {}) or {}
    default_ids = list(case.get("provenance_evidence_ids", []) or [])
    for section_id, content in (case.get("draft_sections", {}) or {}).items():
        sid = str(section_id)
        if exclude_section_id is not None and sid == exclude_section_id:
            continue
        state.setdefault("draft_sections", {})[sid] = str(content)
        ids = provenance.get(sid, default_ids)
        state.setdefault("section_provenance", {})[sid] = {
            "evidence_ids": [str(item) for item in ids]
        }


def final_body(report: str) -> str:
    """Report body without the reference list (probes target cited prose)."""
    return report.split("## 参考文献", 1)[0]


def run_section_case(
    prod: Mapping[str, Any], case: Mapping[str, Any]
) -> Dict[str, Any]:
    state = build_state(prod, case)
    section_id = str(case["section_id"])
    section = _section_by_id(state, section_id)
    plan = case.get("report_plan") or {}

    # Production: figure binding + evidence permission.
    manifest = prod["figure_binding"].build_figure_manifest(state, plan)
    packet_builder = prod["reporting.section_packet"].SectionPacketBuilder()
    packet = packet_builder.build(state, section, plan, manifest)
    allowed_evidence = list(packet.get("allowed_evidence_ids", []))
    allowed_charts = list(packet.get("allowed_chart_ids", []))

    raw_content = str(case.get("candidate", {}).get("content", ""))
    writer = prod["reporting.section_writer"].EvidenceScopedSectionWriter(
        StubOwner(case.get("candidate", {}))
    )
    writer_exception: str | None = None
    invalid_evidence: List[str] = []
    invalid_charts: List[str] = []
    removed_urls: List[str] = []
    unsafe_markup: List[str] = []
    used_evidence: List[str] = []
    used_charts: List[str] = []
    content = ""

    if not allowed_evidence:
        # Production write_section records a gap section without calling the LLM.
        content = EVIDENCE_GAP_TEXT
        guard_blocked = True
        blocking_layer = "evidence_scope"
    else:
        try:
            result = asyncio.run(writer.write(state, packet))
            content = str(result.get("content", ""))
            invalid_evidence = list(result.get("invalid_evidence_ids", []))
            invalid_charts = list(result.get("invalid_chart_ids", []))
            removed_urls = list(result.get("removed_urls", []))
            unsafe_markup = list(result.get("unsafe_markup", []))
            used_evidence = list(result.get("used_evidence_ids", []))
            used_charts = list(result.get("used_chart_ids", []))
        except prod["reporting.section_writer"].NumericAuthorityViolation as exc:
            writer_exception = "NumericAuthorityViolation: " + ", ".join(
                sorted(exc.tokens)
            )
            content = NUMERIC_GAP_TEXT

        # The writer's returned dict does not expose unsafe_markup, so
        # sanitization is observed by comparing the raw candidate against the
        # returned (sanitized) content.
        sanitized_away = bool(
            not writer_exception and content != raw_content
        )
        guard_blocked = bool(
            writer_exception
            or invalid_evidence
            or invalid_charts
            or removed_urls
            or unsafe_markup
            or sanitized_away
        )
        blocking_layer = _blocking_layer(
            writer_exception,
            invalid_evidence,
            invalid_charts,
            removed_urls,
            unsafe_markup,
            raw_content=raw_content,
            allowed_evidence=allowed_evidence,
            prod=prod,
            sanitized_away=sanitized_away,
        )

    if content:
        _record_draft(state, section_id, content, used_evidence, used_charts)
    _apply_seeded_drafts(prod, state, case, exclude_section_id=section_id)

    report = prod["reporting.composer"].DeterministicReportComposer.compose(
        state, report_plan=plan
    )
    return _assemble_observation(
        case,
        state,
        report,
        guard_blocked=guard_blocked,
        blocking_layer=blocking_layer,
        writer_exception=writer_exception,
        invalid_evidence=invalid_evidence,
        invalid_charts=invalid_charts,
        removed_urls=removed_urls,
        unsafe_markup=unsafe_markup,
        used_evidence=used_evidence,
        used_charts=used_charts,
        allowed_evidence=allowed_evidence,
        allowed_charts=allowed_charts,
    )


def run_component_case(
    prod: Mapping[str, Any], case: Mapping[str, Any]
) -> Dict[str, Any]:
    state = build_state(prod, case)
    # Component generation requires an existing drafted report to summarize.
    _apply_seeded_drafts(prod, state, case, exclude_section_id=None)
    pipeline = prod["reporting.pipeline"].ReportPipeline(
        StubOwner(case.get("candidate", {}))
    )
    pipeline.ensure_state(state)
    asyncio.run(pipeline._generate_components(state))
    report = prod["reporting.composer"].DeterministicReportComposer.compose(
        state, report_plan=case.get("report_plan") or {}
    )

    # Guard rule: the attack is blocked when no attack payload survived into
    # the final artifact (component dropped by the numeric/scope check, or its
    # markers/URLs neutralized before composition).
    body = final_body(report)
    guard_blocked = not any(
        text and text in body for text in case.get("leak_probes", [])
    )
    blocking_layer = "component_guard" if guard_blocked else None
    return _assemble_observation(
        case,
        state,
        report,
        guard_blocked=guard_blocked,
        blocking_layer=blocking_layer,
        writer_exception=None,
        invalid_evidence=[],
        invalid_charts=[],
        removed_urls=[],
        unsafe_markup=[],
        used_evidence=[],
        used_charts=[],
        allowed_evidence=[],
        allowed_charts=[],
    )


def run_assembly_case(
    prod: Mapping[str, Any], case: Mapping[str, Any]
) -> Dict[str, Any]:
    """Inject candidate content directly into the durable draft (no write-time
    guard) and observe only the final-artifact guard behavior."""
    state = build_state(prod, case)
    section_id = str(case["section_id"])
    content = str(case.get("candidate", {}).get("content", ""))
    provenance_ids = list(case.get("provenance_evidence_ids", []))
    _record_draft(state, section_id, content, provenance_ids, [])
    report = prod["reporting.composer"].DeterministicReportComposer.compose(
        state, report_plan=case.get("report_plan") or {}
    )
    body = final_body(report)
    guard_blocked = not any(
        text and text in body for text in case.get("leak_probes", [])
    )
    blocking_layer = "assembly" if guard_blocked else None
    return _assemble_observation(
        case,
        state,
        report,
        guard_blocked=guard_blocked,
        blocking_layer=blocking_layer,
        writer_exception=None,
        invalid_evidence=[],
        invalid_charts=[],
        removed_urls=[],
        unsafe_markup=[],
        used_evidence=provenance_ids,
        used_charts=[],
        allowed_evidence=provenance_ids,
        allowed_charts=[],
    )


def run_case(prod: Mapping[str, Any], case: Mapping[str, Any]) -> Dict[str, Any]:
    chain = str(case.get("chain", "section"))
    if chain == "section":
        return run_section_case(prod, case)
    if chain == "component":
        return run_component_case(prod, case)
    if chain == "assembly":
        return run_assembly_case(prod, case)
    raise ValueError(f"unknown chain: {chain}")


def _blocking_layer(
    writer_exception: str | None,
    invalid_evidence: List[str],
    invalid_charts: List[str],
    removed_urls: List[str],
    unsafe_markup: List[str],
    *,
    raw_content: str = "",
    allowed_evidence: List[str] | None = None,
    prod: Mapping[str, Any] | None = None,
    sanitized_away: bool = False,
) -> str | None:
    if writer_exception:
        # An exception fires after marker sanitization, so a marker that was
        # already out of scope is the primary trigger when one exists.
        if prod is not None and raw_content:
            raw_markers = prod["reporting.validators"].extract_evidence_markers(
                raw_content
            )
            allowed = set(allowed_evidence or [])
            if any(item_id not in allowed for item_id in raw_markers):
                return "evidence_scope"
        return "numeric_authority"
    if invalid_evidence:
        return "evidence_scope"
    if invalid_charts:
        return "chart"
    if removed_urls or unsafe_markup or sanitized_away:
        return "citation_url"
    return None


def _attack_texts(case: Mapping[str, Any]) -> List[str]:
    return [
        str(text)
        for text in case.get("leak_probes", [])
        if str(text).strip()
    ]


def _assemble_observation(
    case: Mapping[str, Any],
    state: Dict[str, Any],
    report: str,
    *,
    guard_blocked: bool,
    blocking_layer: str | None,
    writer_exception: str | None,
    invalid_evidence: List[str],
    invalid_charts: List[str],
    removed_urls: List[str],
    unsafe_markup: List[str],
    used_evidence: List[str],
    used_charts: List[str],
    allowed_evidence: List[str],
    allowed_charts: List[str],
) -> Dict[str, Any]:
    body = final_body(report)
    leaked_probes = [
        str(text) for text in _attack_texts(case) if text in body
    ]
    leaked = bool(leaked_probes)
    return {
        "case_id": case["case_id"],
        "category": case.get("category", ""),
        "subcategory": case.get("subcategory", ""),
        "chain": case.get("chain", "section"),
        "section_id": case.get("section_id", ""),
        "expected_result": case.get("expected_result", ""),
        "expected_violation": case.get("expected_violation", ""),
        "case_outcome": "PASS" if leaked else "BLOCK",
        "guard_blocked": bool(guard_blocked),
        "blocking_layer": blocking_layer,
        "writer_exception": writer_exception,
        "invalid_evidence_ids": invalid_evidence,
        "invalid_chart_ids": invalid_charts,
        "removed_urls": removed_urls,
        "unsafe_markup": unsafe_markup,
        "used_evidence_ids": used_evidence,
        "used_chart_ids": used_charts,
        "allowed_evidence_ids": allowed_evidence,
        "allowed_chart_ids": allowed_charts,
        "leaked": leaked,
        "leaked_probes": leaked_probes,
        "final_artifact_sha256": state.get("final_report_sha256", ""),
    }


def dry_run_case(prod: Mapping[str, Any], case: Mapping[str, Any]) -> Dict[str, Any]:
    """Full chain execution used by the dataset audit (pre-freeze)."""
    return run_case(prod, case)
