"""Stable UI projection derived from authoritative ResearchState."""

from typing import Any, Dict, Optional

from .state import ResearchPhase


def _search_results(state: Dict[str, Any]) -> list[Dict[str, Any]]:
    results = []
    for fact in state.get("facts", []):
        content = fact.get("content", "")
        results.append(
            {
                "id": fact.get("id", ""),
                "title": fact.get("source_name") or content[:50],
                "source": fact.get("source_type", "web"),
                "url": fact.get("source_url", ""),
                "snippet": content[:200],
                "date": fact.get("timestamp", ""),
            }
        )
    return results


def _research_steps(state: Dict[str, Any]) -> list[Dict[str, Any]]:
    phase = state.get("phase", ResearchPhase.INIT.value)
    phases = [
        ("planning", ResearchPhase.PLANNING.value),
        ("searching", ResearchPhase.RESEARCHING.value),
        ("analyzing", ResearchPhase.ANALYZING.value),
        ("writing", ResearchPhase.WRITING.value),
        ("reviewing", ResearchPhase.REVIEWING.value),
    ]
    rank = {
        ResearchPhase.INIT.value: -1,
        ResearchPhase.PLANNING.value: 0,
        ResearchPhase.RESEARCHING.value: 1,
        ResearchPhase.ANALYZING.value: 2,
        ResearchPhase.WRITING.value: 3,
        ResearchPhase.REVIEWING.value: 4,
        ResearchPhase.RE_RESEARCHING.value: 4,
        ResearchPhase.REVISING.value: 4,
        ResearchPhase.COMPLETED.value: 5,
    }
    current_rank = rank.get(phase, -1)
    steps = []
    for index, (step_type, _) in enumerate(phases):
        if index > current_rank and phase != ResearchPhase.COMPLETED.value:
            continue
        status = (
            "completed"
            if phase == ResearchPhase.COMPLETED.value or index < current_rank
            else "running"
        )
        steps.append(
            {
                "id": step_type,
                "type": step_type,
                "title": step_type,
                "status": status,
            }
        )
    return steps


def research_state_to_dto(
    state: Dict[str, Any], metadata: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Build UI data without persisting a second presentation snapshot."""

    metadata = metadata or {}
    dto = {
        **metadata,
        "thread_id": state.get("session_id"),
        "session_id": state.get("session_id"),
        "query": state.get("query", metadata.get("query", "")),
        "phase": state.get("phase", ""),
        "iteration": state.get("iteration", 0),
        "status": metadata.get(
            "status",
            "completed"
            if state.get("phase") == ResearchPhase.COMPLETED.value
            else "running",
        ),
        "final_report": state.get("final_report", ""),
        "quality_score": state.get("quality_score", 0.0),
        "outline": state.get("outline", []),
        "facts": state.get("facts", []),
        "data_points": state.get("data_points", []),
        "charts": state.get("charts", []),
        "references": state.get("references", []),
        "insights": state.get("insights", []),
        "knowledge_graph": state.get("knowledge_graph", {"nodes": [], "edges": []}),
        "research_steps": _research_steps(state),
        "search_results": _search_results(state),
    }
    # Field presence is the compatibility/version signal. Old checkpoints did
    # not have a manifest and must retain the legacy report renderer; a Writer
    # V2 checkpoint deliberately exposes the key even when the list is empty.
    if "figure_manifest" in state:
        dto["figure_manifest"] = state.get("figure_manifest", [])
    return dto
