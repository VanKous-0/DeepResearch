"""Structured global editorial review without report rewrite authority."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Mapping

from .models import EditorialAction, mapping_list, stable_id, unique_strings
from .validators import validate_editorial_actions


_SENTENCE = re.compile(r"[^。！？!?\n]+[。！？!?]?")
_MARKDOWN = re.compile(r"(?:\[\[[^\]]+\]\]|[#*_`>\-]+)")


def _normalized_sentence(value: str) -> str:
    value = _MARKDOWN.sub("", value)
    return "".join(value.casefold().split()).strip("。！？!?,，;；:：")


class GlobalEditor:
    """Validate model suggestions and add small deterministic coherence checks."""

    SYSTEM_PROMPT = (
        "You are a global report editor with review-only authority. Return only "
        "structured editorial actions targeting one existing section. Never "
        "return revised section prose or a rewritten report; never create facts, "
        "URLs, evidence IDs, or chart IDs."
    )

    @staticmethod
    def build_prompt(
        *,
        report_plan: Mapping[str, Any],
        draft_sections: Mapping[str, str],
        section_summaries: Mapping[str, Any],
        section_provenance: Mapping[str, Any],
        figure_manifest: Iterable[Mapping[str, Any]],
        hypothesis_synthesis: Iterable[Mapping[str, Any]],
    ) -> str:
        payload = {
            "report_plan": report_plan,
            "sections": [
                {
                    "section_id": section_id,
                    "content": content,
                    "summary": section_summaries.get(section_id, ""),
                    "evidence_ids": (
                        section_provenance.get(section_id, {}).get(
                            "evidence_ids", []
                        )
                        if isinstance(section_provenance.get(section_id, {}), Mapping)
                        else []
                    ),
                }
                for section_id, content in draft_sections.items()
            ],
            "hypothesis_synthesis": list(hypothesis_synthesis),
            "figure_manifest": list(figure_manifest),
        }
        return (
            "Inspect cross-section repetition, narrative jumps, report-plan and "
            "hypothesis coverage, contradictions, and figure placement/explanation. "
            "Return JSON {\"actions\":[...]}; each action has action_id, "
            "target_section, type, priority, instruction, related_claim_ids, "
            "allowed_evidence_ids, and optional chart_id. The target and every ID "
            "must already exist in the supplied payload.\n\n"
            + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )

    @staticmethod
    def _scope(
        section_packets: Mapping[str, Mapping[str, Any]],
        report_plan: Mapping[str, Any],
    ) -> tuple[Dict[str, List[str]], Dict[str, List[str]]]:
        evidence = {
            str(section_id): unique_strings(packet.get("allowed_evidence_ids", []))
            for section_id, packet in section_packets.items()
        }
        claims: Dict[str, List[str]] = {section_id: [] for section_id in evidence}
        for section in mapping_list(report_plan.get("sections", [])):
            section_id = str(section.get("section_id", ""))
            if section_id not in claims:
                continue
            claims[section_id] = [
                str(claim.get("claim_id"))
                for claim in mapping_list(section.get("planned_claims", []))
                if claim.get("claim_id")
            ]
        return evidence, claims

    @staticmethod
    def deterministic_actions(
        *,
        report_plan: Mapping[str, Any],
        draft_sections: Mapping[str, str],
        section_packets: Mapping[str, Mapping[str, Any]],
        figure_manifest: Iterable[Mapping[str, Any]],
    ) -> List[EditorialAction]:
        """Detect exact cross-section repetition and missing planned figures."""

        evidence_scope, claim_scope = GlobalEditor._scope(
            section_packets, report_plan
        )
        section_order = [
            str(item.get("section_id", ""))
            for item in mapping_list(report_plan.get("sections", []))
            if str(item.get("section_id", "")) in evidence_scope
        ]
        raw_actions: List[Dict[str, Any]] = []
        owner_by_sentence: Dict[str, str] = {}
        for section_id in section_order:
            content = str(draft_sections.get(section_id, ""))
            seen_in_section = set()
            for match in _SENTENCE.finditer(content):
                normalized = _normalized_sentence(match.group(0))
                if len(normalized) < 24 or normalized in seen_in_section:
                    continue
                seen_in_section.add(normalized)
                owner = owner_by_sentence.get(normalized)
                if owner and owner != section_id:
                    raw_actions.append(
                        {
                            "action_id": stable_id(
                                "edit",
                                {
                                    "type": "remove_redundancy",
                                    "target": section_id,
                                    "owner": owner,
                                    "sentence": normalized,
                                },
                            ),
                            "target_section": section_id,
                            "type": "remove_redundancy",
                            "priority": "major",
                            "instruction": (
                                f"This point already appears in {owner}; remove the "
                                "duplicate wording here while preserving any distinct analysis."
                            ),
                            "related_claim_ids": [],
                            "allowed_evidence_ids": [],
                        }
                    )
                    break
                owner_by_sentence.setdefault(normalized, section_id)

        for figure in figure_manifest:
            if not isinstance(figure, Mapping) or figure.get("eligible_for_report") is not True:
                continue
            section_id = str(figure.get("section_id", ""))
            chart_id = str(figure.get("chart_id", ""))
            if section_id not in evidence_scope or not chart_id:
                continue
            marker = f"[[chart:{chart_id}]]"
            if marker not in str(draft_sections.get(section_id, "")):
                raw_actions.append(
                    {
                        "target_section": section_id,
                        "type": "place_figure",
                        "priority": "major",
                        "instruction": (
                            "Place the assigned chart at the point where its evidence is "
                            "analyzed, and explain the implication in surrounding prose."
                        ),
                        "related_claim_ids": [],
                        "allowed_evidence_ids": [
                            item_id
                            for item_id in unique_strings(
                                figure.get("input_evidence_ids", [])
                            )
                            if item_id in set(evidence_scope[section_id])
                        ],
                        "chart_id": chart_id,
                    }
                )

        return validate_editorial_actions(
            raw_actions,
            allowed_evidence_by_section=evidence_scope,
            figure_manifest=figure_manifest,
            claim_ids_by_section=claim_scope,
            source="deterministic_editor",
        )

    @staticmethod
    def resolve(
        response: Any,
        *,
        report_plan: Mapping[str, Any],
        draft_sections: Mapping[str, str],
        section_packets: Mapping[str, Mapping[str, Any]],
        figure_manifest: Iterable[Mapping[str, Any]],
        max_actions: int = 12,
    ) -> List[EditorialAction]:
        """Return bounded validated actions; malformed editor output is harmless."""

        manifest = list(figure_manifest)
        evidence_scope, claim_scope = GlobalEditor._scope(
            section_packets, report_plan
        )
        model_actions = validate_editorial_actions(
            response,
            allowed_evidence_by_section=evidence_scope,
            figure_manifest=manifest,
            claim_ids_by_section=claim_scope,
            source="global_editor",
        )
        deterministic = GlobalEditor.deterministic_actions(
            report_plan=report_plan,
            draft_sections=draft_sections,
            section_packets=section_packets,
            figure_manifest=manifest,
        )
        result: List[EditorialAction] = []
        seen = set()
        for action in model_actions + deterministic:
            fingerprint = (
                action["target_section"],
                action["type"],
                action.get("chart_id", ""),
            )
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            result.append(action)
            if len(result) >= max_actions:
                break
        return result
