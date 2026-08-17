"""Deterministic building blocks for the DeepResearch quality pipeline."""

from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Mapping, MutableMapping, Sequence
from urllib.parse import quote, urlsplit, urlunsplit

from .content_safety import sanitize_model_markdown
from .transition_layer import current_transition_content


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# Published verbatim when a section's generated content fails the scoped
# numeric evidence validation (used by the pipeline's write-time fallback and
# by the final-artifact revalidation gate so both produce identical output).
NUMERIC_GAP_TEXT = (
    "本章节生成结果包含无法由本章可追溯证据验证的数值表述，"
    "因此未发布该结果；该验证缺口已进入后续质量审核链路。"
)


def _stable_id(prefix: str, value: str, length: int = 16) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}_{digest}"


def normalize_url(url: str) -> str:
    """Canonicalize a real HTTP URL without filling in missing metadata."""
    value = (url or "").strip()
    if not value:
        return ""
    if any(character.isspace() for character in value) or re.search(
        r"[<>\"'`()\[\]\\]", value
    ):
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
        source_ids: List[str] = []
        for item in context.facts:
            source = resolver.source_for_evidence(item, item_is_fact=True)
            if source is not None:
                source_ids.append(source["id"])
        for item in (
            *context.data_points,
            *context.insights,
            *context.derived_artifacts,
        ):
            # Non-fact collections inherit citation authority only through
            # their input lineage; a colliding ID must never reuse a fact's.
            source = resolver.source_for_evidence(item, item_is_fact=False)
            if source is not None:
                source_ids.append(source["id"])
        context.source_ids = list(dict.fromkeys(source_ids))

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
        # Collection provenance of the canonical (first) occurrence of each ID.
        # Direct citation authority may only originate from items whose
        # canonical occurrence lives in ``state['facts']``; every other
        # collection inherits exclusively through its input lineage.
        self._collection: Dict[str, str] = {}
        self._canonical_facts: Dict[str, Mapping[str, Any]] = {
            evidence_id(item): item
            for item in state.get("facts", [])
            if isinstance(item, Mapping) and evidence_id(item)
        }
        for field_name in (
            "facts",
            "data_points",
            "time_series",
            "distributions",
            "insights",
            "insight_records",
            "derived_artifacts",
        ):
            for item in state.get(field_name, []):
                if isinstance(item, Mapping) and evidence_id(item):
                    # A transient analysis product must never shadow a
                    # canonical fact that happens to reuse the same ID.
                    self._evidence.setdefault(evidence_id(item), item)
                    self._collection.setdefault(
                        evidence_id(item), field_name
                    )

    def evidence_by_id(self, item_id: str) -> Mapping[str, Any] | None:
        return self._evidence.get(item_id)

    def source_for_evidence(
        self,
        item: Mapping[str, Any],
        *,
        item_is_fact: bool | None = None,
        section_id: str | None = None,
    ) -> Dict[str, Any] | None:
        """Return the first canonical source reachable from ``item``.

        This compatibility helper intentionally delegates to the recursive
        resolver. Only entries in ``state['facts']`` may originate a source;
        data points, insights, charts, and derived artifacts merely inherit
        citation authority through ``input_evidence_ids``.

        When ``section_id`` is given, only canonical facts related to that
        section may originate a source (lineage scope enforcement).

        ``item_is_fact`` is an optional provenance hint for items whose
        collection the resolver cannot infer by identity (e.g. copied fact
        records inside section packets).
        """
        sources = self.sources_for_evidence(
            item, item_is_fact=item_is_fact, section_id=section_id
        )
        return sources[0] if sources else None

    def _source_for_canonical_fact(
        self, item: Mapping[str, Any]
    ) -> Dict[str, Any] | None:
        item_id = evidence_id(item)
        source_item = self._canonical_facts.get(item_id)
        if source_item is None:
            return None

        local = self._local_source(source_item)
        if local:
            kb_id = str(local.get("knowledge_base_id") or "")
            document_id = str(local.get("document_id") or "")
            chunk_id = str(local.get("chunk_id") or local.get("hit_chunk_id") or "")
            if not kb_id or not document_id or not chunk_id:
                return None
            locator = (
                f"local://kb/{quote(kb_id, safe='')}/document/"
                f"{quote(document_id, safe='')}?chunk={quote(chunk_id, safe='')}"
            )
            page = local.get("page_start")
            if page is not None:
                locator += f"&page={quote(str(page), safe='')}"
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
            or source_item.get("source")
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

    def _item_is_fact(self, item: Mapping[str, Any] | None) -> bool:
        """True only when ``item`` is the canonical fact object itself.

        Identity plus collection provenance, never the ID string alone: a
        data point or other transient artifact that reuses a canonical fact's
        ID is a different object and therefore gets no direct fact authority.
        """
        if item is None:
            return False
        item_id = evidence_id(item)
        canonical = self._evidence.get(item_id)
        return (
            bool(item_id)
            and self._collection.get(item_id) == "facts"
            and canonical is not None
            and item is canonical
        )

    def sources_for_evidence(
        self,
        item: Mapping[str, Any] | None,
        _visited: set[str] | None = None,
        *,
        item_is_fact: bool | None = None,
        section_id: str | None = None,
    ) -> List[Dict[str, Any]]:
        """Return every canonical source reachable through evidence lineage.

        Derived/data artifacts retain writing authority inside their section,
        but never gain independent citation authority. Their citations resolve
        recursively to canonical web/local evidence.

        Direct source origination is reserved for entries in ``state['facts']``
        and is granted by collection provenance (explicit ``item_is_fact``
        hint, or identity with the canonical fact object), never by the ID
        string alone. A non-fact artifact that happens to reuse a canonical
        fact's ID therefore cannot inherit that fact's citation permission;
        it resolves exclusively through its own ``input_evidence_ids``.

        ``section_id`` enforces lineage scope: a canonical fact may originate a
        source only when it is related to that section.  A derived artifact may
        therefore inherit citation authority only from upstream evidence that
        the current section is itself allowed to cite; ``有真实来源 ≠ 当前章节有
        引用权限``.  Callers without a section context keep the historical
        behavior (no scope filter).
        """
        if not item:
            return []
        visited = set(_visited or ())
        item_id = evidence_id(item)
        if item_id and item_id in visited:
            return []
        if item_id:
            visited.add(item_id)

        if item_is_fact is None:
            item_is_fact = self._item_is_fact(item)

        sources: Dict[str, Dict[str, Any]] = {}
        if item_is_fact and self._collection.get(item_id) == "facts":
            canonical = self._canonical_facts.get(item_id)
            scope_source = canonical if canonical is not None else item
            in_section_scope = (
                section_id is None or section_id in _section_ids(scope_source)
            )
            if in_section_scope:
                direct = self._source_for_canonical_fact(item)
                if direct:
                    sources[direct["canonical_key"]] = direct
        for parent_id in item.get("input_evidence_ids", []) or []:
            parent = self._evidence.get(str(parent_id))
            for source in self.sources_for_evidence(
                parent, visited, section_id=section_id
            ):
                sources.setdefault(source["canonical_key"], source)
        return list(sources.values())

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

    def marker_ids(self, content: str) -> List[str]:
        """Extract marker IDs in document order without granting authority."""
        return list(
            dict.fromkeys(
                (match.group(1) or match.group(2) or "").strip()
                for match in self.EVIDENCE_MARKER.finditer(content or "")
                if (match.group(1) or match.group(2) or "").strip()
            )
        )

    def recover_legacy_citation_markers(
        self, content: str, allowed_ids: Iterable[str]
    ) -> str:
        """Recover citations already bound by older Python composers.

        Legacy checkpoints may contain the exact Markdown emitted by
        ``render_markers`` instead of opaque evidence markers. Recovery is
        deliberately narrow: the complete rendered source group must match,
        its canonical-source signature must identify exactly one allowed
        evidence item, and image/nested-link contexts are ignored. Everything
        else remains model-authored markup for the sanitizer to remove.
        """

        candidates: Dict[tuple[str, ...], List[tuple[str, str]]] = {}
        source_link_candidates: Dict[str, set[str]] = {}
        for item_id in dict.fromkeys(str(value) for value in allowed_ids if value):
            if not re.fullmatch(r"[A-Za-z0-9_.:-]+", item_id):
                continue
            item = self._evidence.get(item_id)
            sources = self.sources_for_evidence(item)
            signature = tuple(
                sorted(
                    str(source.get("canonical_key", ""))
                    for source in sources
                    if source.get("canonical_key")
                )
            )
            if not signature:
                continue
            rendered = " ".join(
                f"[{self._markdown_label(source['institution'])}]"
                f"({source['url']})"
                for source in sources
            )
            candidates.setdefault(signature, []).append((item_id, rendered))
            for source in sources:
                source_link = (
                    f"[{self._markdown_label(source['institution'])}]"
                    f"({source['url']})"
                )
                source_link_candidates.setdefault(source_link, set()).add(item_id)

        replacements = [
            (rendered, f"[[evidence:{entries[0][0]}]]")
            for entries in candidates.values()
            if len(entries) == 1
            for rendered in [entries[0][1]]
            if rendered
            and (
                rendered not in source_link_candidates
                or len(source_link_candidates[rendered]) == 1
            )
        ]
        replacements.extend(
            (rendered, f"[[evidence:{next(iter(item_ids))}]]")
            for rendered, item_ids in source_link_candidates.items()
            if len(item_ids) == 1
        )
        replacements = list(dict.fromkeys(replacements))
        # A multi-source rendering can contain a single-source rendering, so
        # consume the longest exact token first.
        replacements.sort(key=lambda item: (-len(item[0]), item[0], item[1]))

        recovered = content or ""
        for rendered, marker in replacements:
            pattern = re.compile(re.escape(rendered))

            def replace(match: re.Match[str]) -> str:
                start, end = match.span()
                preceding = recovered[start - 1] if start else ""
                following = recovered[end : end + 2]
                if preceding in {"!", "\\", "["} or following == "](":
                    return match.group(0)
                return marker

            recovered = pattern.sub(replace, recovered)
        return recovered

    def render_markers(
        self,
        content: str,
        allowed_ids: Iterable[str],
        section_id: str | None = None,
    ) -> str:
        allowed = set(allowed_ids)

        def replace(match: re.Match[str]) -> str:
            item_id = (match.group(1) or match.group(2) or "").strip()
            if item_id not in allowed:
                return "[unresolved evidence]"
            item = self._evidence.get(item_id)
            sources = self.sources_for_evidence(item, section_id=section_id)
            if not sources:
                return "[unresolved evidence]"
            return " ".join(
                f"[{self._markdown_label(source['institution'])}]"
                f"({source['url']})"
                for source in sources
            )

        return self.EVIDENCE_MARKER.sub(replace, content or "")

    @staticmethod
    def _markdown_label(value: Any) -> str:
        return html.escape(str(value or "Unknown source"), quote=True).replace(
            "[", "\\["
        ).replace("]", "\\]")

    def references_for(
        self,
        evidence_ids: Iterable[str],
        section_id: str | None = None,
    ) -> List[Dict[str, Any]]:
        references: Dict[str, Dict[str, Any]] = {}
        for item_id in evidence_ids:
            item = self._evidence.get(str(item_id))
            if not item:
                continue
            for source in self.sources_for_evidence(
                item, section_id=section_id
            ):
                key = source["canonical_key"]
                existing = references.setdefault(
                    key, {**source, "evidence_ids": []}
                )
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
                f"{index}. [{CitationResolver._markdown_label(reference.get('title'))}]"
                f"({reference.get('url')})"
                f"{html.escape(suffix, quote=True)}"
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
    drafts = state.get("draft_sections", {})
    drafts = drafts if isinstance(drafts, Mapping) else {}
    for figure in state.get("figure_manifest", []):
        if not isinstance(figure, Mapping):
            continue
        chart_id = str(figure.get("chart_id", ""))
        section_id = str(figure.get("section_id", ""))
        if (
            figure.get("eligible_for_report") is True
            and chart_id
            and chart_id in standalone_chart_markers(
                str(drafts.get(section_id, ""))
            )
        ):
            ids.extend(figure.get("input_evidence_ids", []) or [])
    return list(dict.fromkeys(ids))


CHART_MARKER_ID = r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"
_CHART_MARKER_LINE = re.compile(
    rf"^ {{0,3}}\[\[chart:({CHART_MARKER_ID})\]\][ \t]*$"
)
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _walk_marker_lines(content: str) -> List[tuple[int, str | None]]:
    """Index lines, annotating recognized standalone chart markers.

    The single backend implementation of the chart marker contract shared
    with ``frontend/src/components/report-content/parser.ts``: a line carries
    a chart ID only when it is a standalone ``[[chart:id]]`` marker (up to
    three leading spaces, optional trailing spaces/tabs) outside any fenced
    code block. Inline code, inline prose, and fenced occurrences are never
    recognized.
    """
    result: List[tuple[int, str | None]] = []
    fence_char = ""
    fence_length = 0
    for index, line in enumerate(content.split("\n")):
        chart_id: str | None = None
        fence_match = _FENCE_OPEN.match(line)
        if not fence_char:
            marker_match = _CHART_MARKER_LINE.match(line)
            if marker_match:
                chart_id = marker_match.group(1)
        result.append((index, chart_id))
        if fence_match:
            marker_char = fence_match.group(1)[0]
            if not fence_char:
                fence_char = marker_char
                fence_length = len(fence_match.group(1))
            elif (
                marker_char == fence_char
                and len(fence_match.group(1)) >= fence_length
                and line[fence_match.end():].strip() == ""
            ):
                fence_char = ""
                fence_length = 0
    return result


def standalone_chart_markers(content: Any) -> List[str]:
    """IDs of recognized standalone ``[[chart:id]]`` lines in document order.

    Deduplicated in first-occurrence order. IDs must match
    ``[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}``; occurrences inside fenced code
    blocks, inline code, or inline prose are not recognized.
    """
    if not isinstance(content, str):
        return []
    result: List[str] = []
    seen: set[str] = set()
    for _, chart_id in _walk_marker_lines(content):
        if chart_id is not None and chart_id not in seen:
            seen.add(chart_id)
            result.append(chart_id)
    return result


def replace_standalone_chart_markers(
    content: str, replace: Callable[[str], str]
) -> str:
    """Rewrite recognized standalone ``[[chart:id]]`` lines via ``replace``.

    Every recognized marker line (leading spaces and trailing whitespace
    included) is replaced by ``replace(chart_id)``; fenced code, inline code,
    and inline prose occurrences are returned byte-identical.
    """
    if not isinstance(content, str):
        return "" if content is None else str(content)
    walk = _walk_marker_lines(content)
    lines = content.split("\n")
    for index, chart_id in walk:
        if chart_id is not None:
            lines[index] = replace(chart_id)
    return "\n".join(lines)


_CHART_LIKE_TOKEN = re.compile(r"\[\[chart:[^\]]+\]\]")


def strip_chart_like_tokens(
    content: str, replacement: str = "[unavailable chart]"
) -> str:
    """Neutralize every chart-like token, wherever it appears.

    Chart-forbidden surfaces (executive summary, conclusions, outlook) can
    never render a chart, so any chart-like token there is inert output noise
    and is replaced regardless of placement. Section bodies instead use the
    recognition contract (``replace_standalone_chart_markers``), under which
    only standalone marker lines are real chart references.
    """
    if not isinstance(content, str):
        return "" if content is None else str(content)
    return _CHART_LIKE_TOKEN.sub(replacement, content)


def render_chart_markers(
    content: str,
    state: Mapping[str, Any],
    section_id: str,
    seen_chart_ids: set[str] | None = None,
) -> str:
    """Keep only approved, section-bound standalone chart references.

    Markdown never carries an ECharts option.  It carries an opaque ID which
    the UI may resolve exclusively through the approved figure manifest.
    Only standalone ``[[chart:id]]`` lines outside fenced code blocks are
    recognized; any other occurrence remains inert literal text.
    """
    seen = seen_chart_ids if seen_chart_ids is not None else set()
    approved = {
        str(item.get("chart_id")): item
        for item in state.get("figure_manifest", [])
        if isinstance(item, Mapping)
        and item.get("eligible_for_report") is True
        and str(item.get("section_id")) == section_id
        and item.get("chart_id")
    }

    def replace(chart_id: str) -> str:
        if chart_id not in approved:
            return f"[chart unavailable: {chart_id}]"
        if chart_id in seen:
            return f"[duplicate chart omitted: {chart_id}]"
        seen.add(chart_id)
        return f"[[chart:{chart_id}]]"

    return replace_standalone_chart_markers(content or "", replace)


def _merge_references(
    target: Dict[str, Dict[str, Any]], refs: Sequence[Mapping[str, Any]]
) -> None:
    for ref in refs:
        key = ref.get("canonical_key")
        if not key:
            continue
        existing = target.get(key)
        if existing is None:
            existing = {**ref, "evidence_ids": []}
            target[key] = existing
        for item_id in ref.get("evidence_ids", []) or []:
            if item_id not in existing["evidence_ids"]:
                existing["evidence_ids"].append(item_id)


def assemble_report(state: MutableMapping[str, Any]) -> str:
    """Assemble the publishable artifact without rewriting section bodies."""
    resolver = CitationResolver(state)
    references: Dict[str, Dict[str, Any]] = {}
    section_provenance = state.get("section_provenance", {})
    if isinstance(section_provenance, Mapping):
        for section_id, prov in section_provenance.items():
            if not isinstance(prov, Mapping):
                continue
            _merge_references(
                references,
                resolver.references_for(
                    prov.get("evidence_ids", []), section_id=str(section_id)
                ),
            )
    # Report-wide evidence (components, figures) has no single section scope.
    _merge_references(references, resolver.references_for([]))
    components_global = state.get("report_components", {})
    component_ids: List[str] = []
    for key in ("executive_summary", "conclusions", "outlook"):
        value = components_global.get(key, {})
        if isinstance(value, Mapping):
            component_ids.extend(value.get("evidence_ids", []) or [])
    for figure in state.get("figure_manifest", []):
        if not isinstance(figure, Mapping):
            continue
        chart_id = str(figure.get("chart_id", ""))
        section_id = str(figure.get("section_id", ""))
        if (
            figure.get("eligible_for_report") is True
            and chart_id
            and chart_id in standalone_chart_markers(
                str((state.get("draft_sections", {}) or {}).get(section_id, ""))
            )
        ):
            component_ids.extend(figure.get("input_evidence_ids", []) or [])
    _merge_references(references, resolver.references_for(component_ids))
    state["references"] = list(references.values())

    parts: List[str] = []
    components = state.get("report_components", {})
    summary = components.get("executive_summary", {})
    summary_content = (
        summary.get("content", "") if isinstance(summary, Mapping) else str(summary)
    )
    summary_ids = summary.get("evidence_ids", []) if isinstance(summary, Mapping) else []
    summary_content = sanitize_model_markdown(summary_content)["content"]
    summary_content = resolver.render_markers(summary_content, summary_ids)
    summary_content = strip_chart_like_tokens(summary_content)
    if summary_content:
        parts.extend(["## 执行摘要", summary_content.strip()])

    draft_sections = state.get("draft_sections", {})
    published_sections = [
        (index, section)
        for index, section in enumerate(state.get("outline", []), 1)
        if draft_sections.get(str(section.get("id", "")))
    ]
    seen_chart_ids: set[str] = set()
    for position, (outline_index, section) in enumerate(published_sections):
        section_id = str(section.get("id", ""))
        allowed_ids = (
            state.get("section_provenance", {})
            .get(section_id, {})
            .get("evidence_ids", [])
        )
        content = resolver.recover_legacy_citation_markers(
            str(draft_sections[section_id]), allowed_ids
        )
        content = sanitize_model_markdown(content)["content"]
        content = resolver.render_markers(
            content, allowed_ids, section_id=section_id
        )
        content = render_chart_markers(
            content, state, section_id, seen_chart_ids
        )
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
    conclusion_ids = (
        conclusions.get("evidence_ids", [])
        if isinstance(conclusions, Mapping)
        else []
    )
    conclusion_items = [
        strip_chart_like_tokens(
            resolver.render_markers(
                sanitize_model_markdown(str(item))["content"], conclusion_ids
            )
        )
        for item in conclusion_items or []
        if isinstance(item, str)
    ]
    outlook = components.get("outlook", {})
    outlook_content = (
        outlook.get("content", "") if isinstance(outlook, Mapping) else str(outlook)
    )
    outlook_ids = outlook.get("evidence_ids", []) if isinstance(outlook, Mapping) else []
    outlook_content = sanitize_model_markdown(outlook_content)["content"]
    outlook_content = resolver.render_markers(outlook_content, outlook_ids)
    outlook_content = strip_chart_like_tokens(outlook_content)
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

    parts.extend(
        ["## 参考文献", resolver.render_reference_list(list(references.values()))]
    )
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
