"""Deterministic building blocks for the DeepResearch quality pipeline."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping, Sequence
from urllib.parse import urlsplit, urlunsplit

from .transition_layer import current_transition_content


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stable_id(prefix: str, value: str, length: int = 16) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}_{digest}"


def normalize_url(url: str) -> str:
    """Canonicalize a real HTTP URL without filling in missing metadata."""
    value = (url or "").strip()
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit(
        (parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.query, "")
    )


def _section_ids(item: Mapping[str, Any]) -> List[str]:
    related = item.get("related_sections", [])
    if isinstance(related, str):
        return [related]
    return [str(value) for value in related if value]


def evidence_id(item: Mapping[str, Any]) -> str:
    return str(item.get("id") or item.get("evidence_id") or "")


@dataclass
class SectionContext:
    section_id: str
    facts: List[Dict[str, Any]] = field(default_factory=list)
    data_points: List[Dict[str, Any]] = field(default_factory=list)
    insights: List[Dict[str, Any]] = field(default_factory=list)
    charts: List[Dict[str, Any]] = field(default_factory=list)
    derived_artifacts: List[Dict[str, Any]] = field(default_factory=list)
    evidence_ids: List[str] = field(default_factory=list)
    source_ids: List[str] = field(default_factory=list)
    budget_used: int = 0
    budget_limit: int = 24000
    gaps: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "section_id": self.section_id,
            "facts": self.facts,
            "data_points": self.data_points,
            "insights": self.insights,
            "charts": self.charts,
            "derived_artifacts": self.derived_artifacts,
            "evidence_ids": self.evidence_ids,
            "source_ids": self.source_ids,
            "budget_used": self.budget_used,
            "budget_limit": self.budget_limit,
            "gaps": self.gaps,
        }


class SectionContextBuilder:
    """Route only explicitly related evidence into a section context."""

    def __init__(self, char_budget: int = 24000):
        self.char_budget = char_budget

    @staticmethod
    def _relevant(item: Mapping[str, Any], section_id: str) -> bool:
        return section_id in _section_ids(item)

    @staticmethod
    def _size(item: Mapping[str, Any]) -> int:
        return len(json.dumps(item, ensure_ascii=False, default=str))

    def _within_budget(
        self, items: Iterable[Mapping[str, Any]], remaining: int
    ) -> tuple[List[Dict[str, Any]], int]:
        selected: List[Dict[str, Any]] = []
        used = 0
        for item in items:
            item_size = self._size(item)
            if selected and used + item_size > remaining:
                break
            if item_size > remaining and not selected:
                compact = dict(item)
                for key in ("content", "description", "output"):
                    if isinstance(compact.get(key), str):
                        compact[key] = compact[key][: max(256, remaining // 2)]
                item_size = self._size(compact)
                if item_size > remaining:
                    continue
                item = compact
            selected.append(dict(item))
            used += item_size
        return selected, used

    def build(
        self,
        state: MutableMapping[str, Any],
        section: Mapping[str, Any],
        *,
        record_gap: bool = True,
    ) -> SectionContext:
        section_id = str(section.get("id", ""))
        context = SectionContext(section_id=section_id, budget_limit=self.char_budget)
        remaining = self.char_budget

        facts = [
            item for item in state.get("facts", [])
            if isinstance(item, Mapping) and self._relevant(item, section_id)
        ]
        context.facts, used = self._within_budget(facts, remaining)
        remaining -= used
        context.budget_used += used

        fact_ids = {evidence_id(item) for item in context.facts}
        data_points = []
        for item in state.get("data_points", []):
            if not isinstance(item, Mapping):
                continue
            parent_ids = set(item.get("input_evidence_ids", []) or [])
            if self._relevant(item, section_id) or parent_ids.intersection(fact_ids):
                data_points.append(item)
        context.data_points, used = self._within_budget(data_points, remaining)
        remaining -= used
        context.budget_used += used

        insight_candidates: List[Mapping[str, Any]] = []
        for item in state.get("insight_records", []):
            if isinstance(item, Mapping) and self._relevant(item, section_id):
                insight_candidates.append(item)
        for item in state.get("insights", []):
            if isinstance(item, Mapping) and self._relevant(item, section_id):
                insight_candidates.append(item)
        context.insights, used = self._within_budget(insight_candidates, remaining)
        remaining -= used
        context.budget_used += used

        chart_candidates = [
            item for item in state.get("charts", [])
            if isinstance(item, Mapping) and item.get("section_id") == section_id
        ]
        context.charts, used = self._within_budget(chart_candidates, remaining)
        remaining -= used
        context.budget_used += used

        derived = [
            item for item in state.get("derived_artifacts", [])
            if isinstance(item, Mapping)
            and item.get("eligible_for_report") is True
            and self._relevant(item, section_id)
        ]
        context.derived_artifacts, used = self._within_budget(derived, remaining)
        context.budget_used += used

        ordered_evidence = (
            context.facts
            + context.data_points
            + context.insights
            + context.derived_artifacts
        )
        context.evidence_ids = list(
            dict.fromkeys(evidence_id(item) for item in ordered_evidence if evidence_id(item))
        )
        resolver = CitationResolver(state)
        context.source_ids = list(
            dict.fromkeys(
                source["id"]
                for item in ordered_evidence
                if (source := resolver.source_for_evidence(item)) is not None
            )
        )

        if not context.evidence_ids:
            gap_id = _stable_id(
                "gap", f"{section_id}|{section.get('title', '')}|no_relevant_evidence"
            )
            gap = {
                "id": gap_id,
                "section_id": section_id,
                "section_title": section.get("title", ""),
                "missing": "No explicitly related evidence is available",
                "status": "OPEN",
                "iteration": state.get("iteration", 0),
                "created_at": _now(),
            }
            context.gaps.append(gap)
            if record_gap:
                gaps = state.setdefault("evidence_gaps", [])
                existing = next((item for item in gaps if item.get("id") == gap_id), None)
                if existing:
                    existing.update(
                        {"status": "OPEN", "iteration": state.get("iteration", 0)}
                    )
                else:
                    gaps.append(gap)
        elif record_gap:
            for gap in state.setdefault("evidence_gaps", []):
                if gap.get("section_id") == section_id and gap.get("status") == "OPEN":
                    gap["status"] = "RESOLVED"
                    gap["resolved_at"] = _now()
        return context


class CitationResolver:
    """Resolve evidence to canonical sources and render references."""

    EVIDENCE_MARKER = re.compile(
        r"\[\[evidence:([^\]]+)\]\]|\[evidence:([^\]]+)\]"
    )

    def __init__(self, state: Mapping[str, Any]):
        self.state = state
        self._evidence: Dict[str, Mapping[str, Any]] = {}
        for field_name in (
            "facts", "data_points", "insights", "insight_records", "derived_artifacts"
        ):
            for item in state.get(field_name, []):
                if isinstance(item, Mapping) and evidence_id(item):
                    self._evidence[evidence_id(item)] = item

    def evidence_by_id(self, item_id: str) -> Mapping[str, Any] | None:
        return self._evidence.get(item_id)

    def source_for_evidence(
        self, item: Mapping[str, Any]
    ) -> Dict[str, Any] | None:
        source_item = item
        parent_ids = item.get("input_evidence_ids", []) or []
        if not normalize_url(str(item.get("source_url", ""))) and not self._local_source(item):
            for parent_id in parent_ids:
                parent = self._evidence.get(str(parent_id))
                if parent and (
                    normalize_url(str(parent.get("source_url", "")))
                    or self._local_source(parent)
                ):
                    source_item = parent
                    break

        local = self._local_source(source_item)
        if local:
            kb_id = str(local.get("knowledge_base_id") or "")
            document_id = str(local.get("document_id") or "")
            chunk_id = str(local.get("chunk_id") or local.get("hit_chunk_id") or "")
            if not kb_id or not document_id or not chunk_id:
                return None
            locator = f"local://kb/{kb_id}/document/{document_id}?chunk={chunk_id}"
            page = local.get("page_start")
            if page is not None:
                locator += f"&page={page}"
            filename = str(local.get("filename") or source_item.get("source_name") or "本地文档")
            page_label = f" · 第{page}页" if page is not None else ""
            title = f"《{filename}》{page_label}"
            return {
                "id": _stable_id("source_local", f"{document_id}|{chunk_id}"),
                "canonical_key": locator,
                "source_kind": "local",
                "title": title,
                "institution": title,
                "url": locator,
                "locator": locator,
                "knowledge_base_id": kb_id,
                "document_id": document_id,
                "chunk_id": chunk_id,
                "page_start": page,
                "page_end": local.get("page_end"),
                "section_path": list(local.get("section_path") or []),
                "filename": filename,
            }

        url = normalize_url(str(source_item.get("source_url", "")))
        if not url:
            return None
        institution = str(
            source_item.get("source_name")
            or source_item.get("institution")
            or item.get("source")
            or "Unknown source"
        ).strip()
        source_id = str(source_item.get("source_id") or _stable_id("source", url))
        return {
            "id": source_id,
            "canonical_key": url,
            "source_kind": "web",
            "title": str(source_item.get("source_title") or institution),
            "institution": institution,
            "url": url,
            "date": source_item.get("source_date") or source_item.get("date"),
        }

    @staticmethod
    def _local_source(item: Mapping[str, Any]) -> Dict[str, Any] | None:
        metadata = item.get("metadata", {})
        metadata = dict(metadata) if isinstance(metadata, Mapping) else {}
        if item.get("source_kind") == "local" or metadata.get("chunk_id"):
            merged = dict(item)
            merged.update(metadata)
            return merged
        return None

    def validate_evidence_ids(
        self, supplied_ids: Iterable[Any], allowed_ids: Iterable[str]
    ) -> List[str]:
        allowed = set(allowed_ids)
        return list(
            dict.fromkeys(
                str(item_id)
                for item_id in supplied_ids
                if str(item_id) in allowed and str(item_id) in self._evidence
            )
        )

    def render_markers(self, content: str, allowed_ids: Iterable[str]) -> str:
        allowed = set(allowed_ids)

        def replace(match: re.Match[str]) -> str:
            item_id = (match.group(1) or match.group(2) or "").strip()
            if item_id not in allowed:
                return f"[unresolved evidence: {item_id}]"
            item = self._evidence.get(item_id)
            source = self.source_for_evidence(item) if item else None
            if not source:
                return f"[evidence: {item_id}]"
            return f"[{source['institution']}]({source['url']})"

        return self.EVIDENCE_MARKER.sub(replace, content or "")

    def references_for(self, evidence_ids: Iterable[str]) -> List[Dict[str, Any]]:
        references: Dict[str, Dict[str, Any]] = {}
        for item_id in evidence_ids:
            item = self._evidence.get(str(item_id))
            if not item:
                continue
            source = self.source_for_evidence(item)
            if not source:
                continue
            key = source["canonical_key"]
            existing = references.setdefault(key, {**source, "evidence_ids": []})
            if item_id not in existing["evidence_ids"]:
                existing["evidence_ids"].append(item_id)
        return list(references.values())

    @staticmethod
    def render_reference_list(references: Sequence[Mapping[str, Any]]) -> str:
        if not references:
            return "（无可验证的外部来源）"
        lines = []
        for index, reference in enumerate(references, 1):
            suffix = (
                f" — {reference.get('institution')}"
                if reference.get("institution")
                else ""
            )
            lines.append(
                f"{index}. [{reference.get('title')}]({reference.get('url')}){suffix}"
            )
        return "\n".join(lines)


def collect_provenance_evidence_ids(state: Mapping[str, Any]) -> List[str]:
    ids: List[str] = []
    for provenance in state.get("section_provenance", {}).values():
        ids.extend(provenance.get("evidence_ids", []) or [])
    components = state.get("report_components", {})
    for key in ("executive_summary", "conclusions", "outlook"):
        value = components.get(key, {})
        if isinstance(value, Mapping):
            ids.extend(value.get("evidence_ids", []) or [])
    return list(dict.fromkeys(ids))


def assemble_report(state: MutableMapping[str, Any]) -> str:
    """Assemble the publishable artifact without rewriting section bodies."""
    resolver = CitationResolver(state)
    used_ids = collect_provenance_evidence_ids(state)
    references = resolver.references_for(used_ids)
    state["references"] = references

    parts: List[str] = []
    components = state.get("report_components", {})
    summary = components.get("executive_summary", {})
    summary_content = (
        summary.get("content", "") if isinstance(summary, Mapping) else str(summary)
    )
    if summary_content:
        parts.extend(["## 执行摘要", summary_content.strip()])

    draft_sections = state.get("draft_sections", {})
    published_sections = [
        (index, section)
        for index, section in enumerate(state.get("outline", []), 1)
        if draft_sections.get(str(section.get("id", "")))
    ]
    for position, (outline_index, section) in enumerate(published_sections):
        section_id = str(section.get("id", ""))
        content = str(draft_sections[section_id])
        parts.extend(
            [f"## {outline_index} {section.get('title', section_id)}", content.strip()]
        )
        if position + 1 < len(published_sections):
            next_section = published_sections[position + 1][1]
            next_section_id = str(next_section.get("id", ""))
            transition = current_transition_content(
                state, section_id, next_section_id
            )
            if transition:
                parts.append(transition)

    conclusions = components.get("conclusions", {})
    conclusion_items = (
        conclusions.get("items", [])
        if isinstance(conclusions, Mapping)
        else conclusions
    )
    outlook = components.get("outlook", {})
    outlook_content = (
        outlook.get("content", "") if isinstance(outlook, Mapping) else str(outlook)
    )
    if conclusion_items or outlook_content:
        parts.append("## 结论与展望")
        if conclusion_items:
            parts.append(
                "### 核心结论\n"
                + "\n".join(
                    f"{index}. {item}"
                    for index, item in enumerate(conclusion_items, 1)
                )
            )
        if outlook_content:
            parts.append("### 未来展望\n" + outlook_content.strip())

    parts.extend(["## 参考文献", resolver.render_reference_list(references)])
    report = "\n\n".join(part for part in parts if part).strip() + "\n"
    state["final_report"] = report
    state["final_report_sha256"] = hashlib.sha256(
        report.encode("utf-8")
    ).hexdigest()
    return report


def normalize_issue_text(value: Any) -> str:
    text = re.sub(r"[^\w\u4e00-\u9fff]+", " ", str(value or "").lower())
    return " ".join(text.split())


def issue_fingerprint(issue: Mapping[str, Any]) -> str:
    location = normalize_issue_text(issue.get("location"))
    description = normalize_issue_text(issue.get("description"))
    raw = "|".join(
        [
            normalize_issue_text(issue.get("target_section") or "global"),
            normalize_issue_text(issue.get("issue_type") or "incomplete"),
            location or description,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def transition_issue(
    issue: MutableMapping[str, Any], status: str, actor: str, note: str = ""
) -> None:
    previous = issue.get("status", "OPEN")
    issue["status"] = status
    issue["resolved"] = status == "RESOLVED"
    issue.setdefault("history", []).append(
        {
            "from": previous,
            "to": status,
            "actor": actor,
            "note": note,
            "at": _now(),
        }
    )


def artifact_digest(content: str) -> str:
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()
