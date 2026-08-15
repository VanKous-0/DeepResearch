"""Evidence-scoped reporting foundations for Writer V2.

The LangGraph-facing ``LeadWriter`` remains the integration facade.  This
package owns compact synthesis, planning validation, section packets, figure
binding, structured editorial actions, and deterministic composition helpers.
"""

from .composer import DeterministicReportComposer
from .figure_binding import (
    build_figure_manifest,
    flatten_citation_evidence_ids,
    has_valid_chart_render_config,
    related_sections_for_lineage,
)
from .global_editor import GlobalEditor
from .models import (
    REPORT_PLAN_VERSION,
    canonical_digest,
    json_safe_copy,
)
from .narrative_planner import NarrativePlanner
from .section_packet import SectionPacketBuilder
from .synthesis import build_research_synthesis
from .validators import (
    validate_editorial_actions,
    validate_section_markers,
)

__all__ = [
    "REPORT_PLAN_VERSION",
    "DeterministicReportComposer",
    "GlobalEditor",
    "NarrativePlanner",
    "SectionPacketBuilder",
    "build_figure_manifest",
    "build_research_synthesis",
    "canonical_digest",
    "flatten_citation_evidence_ids",
    "has_valid_chart_render_config",
    "json_safe_copy",
    "related_sections_for_lineage",
    "validate_editorial_actions",
    "validate_section_markers",
]
