"""Deterministic credibility scoring and hypothesis evidence aggregation.

LLMs may extract the semantic fields defined here, but all numeric scoring,
duplicate suppression, and hypothesis status decisions are made by Python.
Only JSON-compatible primitive values are written back to ``ResearchState``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class EvidenceStance(str, Enum):
    SUPPORTS = "supports"
    REFUTES = "refutes"
    NEUTRAL = "neutral"


class EvidenceStrength(str, Enum):
    NONE = "NONE"
    WEAK = "WEAK"
    MODERATE = "MODERATE"
    STRONG = "STRONG"


class CredibilitySemanticFeatures(BaseModel):
    """Small, auditable set of semantic features that an LLM may judge."""

    model_config = ConfigDict(extra="ignore")

    is_primary_source: bool = False
    contains_original_data: bool = False
    has_clear_methodology: bool = False
    is_opinion_or_commentary: bool = False
    claim_is_directly_attributed: bool = False
    evidence_spans: Dict[str, str] = Field(default_factory=dict)


class EvidenceAssessment(BaseModel):
    """Structured local judgment about one fact and one hypothesis."""

    model_config = ConfigDict(extra="ignore")

    stance: EvidenceStance = EvidenceStance.NEUTRAL
    strength: EvidenceStrength = EvidenceStrength.NONE
    evidence_span: str = ""
    reason: str = ""


class ExtractedFactAssessment(BaseModel):
    """Validated subset of an LLM-extracted fact.

    Extra fields are retained because existing prompts also return data points
    and source binding compatibility fields.
    """

    model_config = ConfigDict(extra="allow")

    content: str = Field(min_length=1)
    used_candidate_id: Optional[str] = None
    source_result_index: Optional[int] = None
    source_type: str = "news"
    credibility_features: CredibilitySemanticFeatures = Field(
        default_factory=CredibilitySemanticFeatures
    )
    related_hypothesis: Optional[str] = None
    evidence_assessment: EvidenceAssessment = Field(
        default_factory=EvidenceAssessment
    )
    data_points: List[Dict[str, Any]] = Field(default_factory=list)


SOURCE_TYPE_ADJUSTMENTS: Dict[str, float] = {
    "official": 0.25,
    "academic": 0.22,
    "report": 0.12,
    "news": 0.05,
    "self_media": -0.15,
}

CREDIBILITY_WEIGHTS: Dict[str, float] = {
    "base": 0.35,
    "has_source_url": 0.05,
    "has_publication_date": 0.04,
    "has_author_metadata": 0.04,
    "has_doi": 0.08,
    "is_primary_source": 0.12,
    "contains_original_data": 0.10,
    "has_clear_methodology": 0.08,
    "is_opinion_or_commentary": -0.18,
    "claim_is_directly_attributed": 0.06,
}

STRENGTH_WEIGHTS: Dict[str, float] = {
    EvidenceStrength.NONE.value: 0.0,
    EvidenceStrength.WEAK.value: 0.25,
    EvidenceStrength.MODERATE.value: 0.65,
    EvidenceStrength.STRONG.value: 1.0,
}

_TRACKING_QUERY_KEYS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
}
_DOI_PATTERN = re.compile(r"\b10\.\d{4,9}/[-._;()/:a-z0-9]+", re.IGNORECASE)


def normalize_llm_fact(raw: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Validate LLM output and return a checkpoint-safe dictionary.

    Flattened V1 stance/strength keys are accepted as an ingestion
    compatibility layer, but invalid free-text values become neutral/NONE and
    therefore cannot control aggregation branches.
    """

    payload = dict(raw)
    assessment = payload.get("evidence_assessment")
    if not isinstance(assessment, Mapping):
        assessment = {
            "stance": payload.get(
                "hypothesis_stance", payload.get("hypothesis_support", "neutral")
            ),
            "strength": payload.get("evidence_strength", "NONE"),
            "evidence_span": payload.get("evidence_span", ""),
            "reason": payload.get("evidence_reason", ""),
        }
    payload["evidence_assessment"] = dict(assessment)

    try:
        parsed = ExtractedFactAssessment.model_validate(payload)
    except ValidationError:
        # A malformed stance/strength is not allowed to become a branch value.
        payload["evidence_assessment"] = {
            "stance": EvidenceStance.NEUTRAL.value,
            "strength": EvidenceStrength.NONE.value,
            "evidence_span": str(assessment.get("evidence_span", "")),
            "reason": str(assessment.get("reason", "")),
        }
        try:
            parsed = ExtractedFactAssessment.model_validate(payload)
        except ValidationError:
            return None

    result = parsed.model_dump(mode="json")
    evidence = result["evidence_assessment"]
    if evidence["stance"] == EvidenceStance.NEUTRAL.value:
        evidence["strength"] = EvidenceStrength.NONE.value
    return result


def observable_credibility_features(
    candidate: Mapping[str, Any], source_url: str
) -> Dict[str, bool]:
    """Extract non-semantic credibility inputs without another LLM call."""

    doi_text = " ".join(
        str(candidate.get(key, "")) for key in ("doi", "url", "identifier")
    )
    return {
        "has_source_url": bool(str(source_url).strip()),
        "has_publication_date": bool(
            candidate.get("date")
            or candidate.get("publication_date")
            or candidate.get("published_at")
        ),
        "has_author_metadata": bool(
            candidate.get("author")
            or candidate.get("authors")
            or candidate.get("byline")
        ),
        "has_doi": bool(_DOI_PATTERN.search(doi_text)),
    }


def build_credibility_features(
    semantic: Mapping[str, Any],
    candidate: Mapping[str, Any],
    source_url: str,
    source_type: str,
) -> Dict[str, Any]:
    """Merge LLM semantic features with Python-observable features."""

    try:
        semantic_features = CredibilitySemanticFeatures.model_validate(semantic)
    except ValidationError:
        semantic_features = CredibilitySemanticFeatures()
    return {
        "source_type": str(source_type or "news").lower(),
        **observable_credibility_features(candidate, source_url),
        **semantic_features.model_dump(mode="json"),
    }


def score_credibility(features: Mapping[str, Any]) -> float:
    """Return a deterministic, explainable score in the inclusive [0, 1] range."""

    score = CREDIBILITY_WEIGHTS["base"]
    score += SOURCE_TYPE_ADJUSTMENTS.get(
        str(features.get("source_type", "news")).lower(), 0.0
    )
    for name, weight in CREDIBILITY_WEIGHTS.items():
        if name == "base":
            continue
        if bool(features.get(name, False)):
            score += weight
    return round(min(1.0, max(0.0, score)), 6)


def normalize_source_url(url: str) -> str:
    """Canonicalize only mechanically safe URL differences."""

    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    if not parts.scheme or not parts.netloc:
        return raw.rstrip("/")
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_")
        and key.lower() not in _TRACKING_QUERY_KEYS
    ]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            path,
            urlencode(sorted(query)),
            "",
        )
    )


def canonical_source_id(
    fact: Mapping[str, Any], candidate: Optional[Mapping[str, Any]] = None
) -> str:
    """Return a conservative source identity for exact duplicate suppression."""

    candidate = candidate or {}
    metadata = fact.get("metadata")
    if not isinstance(metadata, Mapping):
        metadata = {}
    for key in (
        "canonical_source_id",
        "parent_source_id",
        "source_id",
        "document_id",
    ):
        value = fact.get(key) or metadata.get(key) or candidate.get(key)
        if value:
            return f"{key}:{value}"
    url = normalize_source_url(str(fact.get("source_url", "")))
    if not url:
        url = normalize_source_url(str(candidate.get("url", "")))
    if url:
        return f"url:{url}"
    return f"fact:{fact.get('id', '')}"


@dataclass(frozen=True)
class AggregationConfig:
    decisive_score: float = 1.0
    meaningful_opposition_score: float = 0.75
    dominance_ratio: float = 1.5
    decisive_margin: float = 0.5
    contested_balance_ratio: float = 0.5
    minimum_independent_sources: int = 2


DEFAULT_AGGREGATION_CONFIG = AggregationConfig()


def _safe_credibility(value: Any) -> float:
    try:
        return min(1.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


def _evidence_fields(fact: Mapping[str, Any]) -> Tuple[str, str]:
    stance = str(
        fact.get("hypothesis_stance", fact.get("hypothesis_support", "neutral"))
    ).lower()
    strength = str(fact.get("evidence_strength", "NONE")).upper()
    if stance not in {EvidenceStance.SUPPORTS.value, EvidenceStance.REFUTES.value}:
        return EvidenceStance.NEUTRAL.value, EvidenceStrength.NONE.value
    if strength not in STRENGTH_WEIGHTS:
        return EvidenceStance.NEUTRAL.value, EvidenceStrength.NONE.value
    return stance, strength


def aggregate_hypothesis_status(
    hypothesis_id: str,
    facts: Sequence[Mapping[str, Any]],
    config: AggregationConfig = DEFAULT_AGGREGATION_CONFIG,
) -> Dict[str, Any]:
    """Aggregate canonical facts into an order-invariant hypothesis result.

    Every fact remains addressable by ID for audit. For scoring, facts from the
    same canonical source contribute at most their strongest item on each side.
    The returned scores are evidence weights, not probabilities.
    """

    facts_by_id: Dict[str, Mapping[str, Any]] = {}
    for fact in facts:
        fact_id = str(fact.get("id", "")).strip()
        if fact_id and fact.get("related_hypothesis") == hypothesis_id:
            facts_by_id[fact_id] = fact

    referenced: Dict[str, List[str]] = {
        EvidenceStance.SUPPORTS.value: [],
        EvidenceStance.REFUTES.value: [],
    }
    grouped: Dict[Tuple[str, str], Tuple[float, str]] = {}
    for fact_id in sorted(facts_by_id):
        fact = facts_by_id[fact_id]
        stance, strength = _evidence_fields(fact)
        strength_weight = STRENGTH_WEIGHTS[strength]
        if stance == EvidenceStance.NEUTRAL.value or strength_weight <= 0.0:
            continue
        referenced[stance].append(fact_id)
        source_key = canonical_source_id(fact)
        contribution = _safe_credibility(fact.get("credibility_score")) * strength_weight
        group_key = (stance, source_key)
        current = grouped.get(group_key)
        candidate = (contribution, fact_id)
        if current is None or candidate > current:
            grouped[group_key] = candidate

    side_scores: Dict[str, float] = {}
    source_counts: Dict[str, int] = {}
    for stance in (EvidenceStance.SUPPORTS.value, EvidenceStance.REFUTES.value):
        contributions = sorted(
            value[0]
            for (side, _), value in grouped.items()
            if side == stance and value[0] > 0.0
        )
        side_scores[stance] = round(math.fsum(contributions), 6)
        source_counts[stance] = len(contributions)

    support_score = side_scores[EvidenceStance.SUPPORTS.value]
    refute_score = side_scores[EvidenceStance.REFUTES.value]
    support_sources = source_counts[EvidenceStance.SUPPORTS.value]
    refute_sources = source_counts[EvidenceStance.REFUTES.value]

    status = "unverified"
    if support_score > 0.0 and refute_score > 0.0:
        balance = min(support_score, refute_score) / max(support_score, refute_score)
        if (
            min(support_score, refute_score) >= config.meaningful_opposition_score
            and balance >= config.contested_balance_ratio
        ):
            status = "contested"

    if status == "unverified":
        support_is_decisive = (
            support_sources >= config.minimum_independent_sources
            and support_score >= config.decisive_score
            and support_score - refute_score >= config.decisive_margin
            and (
                refute_score == 0.0
                or support_score >= refute_score * config.dominance_ratio
            )
        )
        refute_is_decisive = (
            refute_sources >= config.minimum_independent_sources
            and refute_score >= config.decisive_score
            and refute_score - support_score >= config.decisive_margin
            and (
                support_score == 0.0
                or refute_score >= support_score * config.dominance_ratio
            )
        )
        if support_is_decisive:
            status = "supported"
        elif refute_is_decisive:
            status = "refuted"

    return {
        "status": status,
        "supporting_fact_ids": sorted(referenced[EvidenceStance.SUPPORTS.value]),
        "refuting_fact_ids": sorted(referenced[EvidenceStance.REFUTES.value]),
        "support_score": support_score,
        "refute_score": refute_score,
        "independent_support_sources": support_sources,
        "independent_refute_sources": refute_sources,
    }


def aggregate_all_hypotheses(
    hypotheses: Iterable[Mapping[str, Any]], facts: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    """Return JSON-safe hypothesis dictionaries with refreshed V2 aggregates."""

    refreshed: List[Dict[str, Any]] = []
    for hypothesis in hypotheses:
        current = dict(hypothesis)
        hypothesis_id = str(current.get("id", ""))
        if hypothesis_id:
            current.update(aggregate_hypothesis_status(hypothesis_id, facts))
        current.setdefault("evidence_for", [])
        current.setdefault("evidence_against", [])
        refreshed.append(current)
    return refreshed
