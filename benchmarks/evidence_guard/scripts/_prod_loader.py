"""Load the real production DeepResearch modules without touching infra.

The production package ``deep_research_v2/__init__.py`` eagerly imports the
LangGraph runtime which requires Redis/PostgreSQL.  The project's own unit
tests (``backend/app/tests/test_reporting_foundation.py``) therefore load the
reporting modules by file path into a synthetic package namespace.  This
benchmark uses the exact same technique so that every validator / guard /
composer call below is the unmodified production code.

Nothing in this module re-implements production logic; it only makes the
production modules importable in a DB-free environment.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from typing import Dict

_PROJECT_ROOT = Path(__file__).resolve().parents[3]  # benchmarks/evidence_guard/scripts -> project
_BACKEND_ROOT = _PROJECT_ROOT / "backend"
_MODULE_ROOT = _BACKEND_ROOT / "app" / "service" / "deep_research_v2"

_PACKAGE = "evidence_guard_prod_pkg"

_ROOT_MODULES = [
    ("state", "state.py"),
    ("content_safety", "content_safety.py"),
    ("transition_layer", "transition_layer.py"),
    ("quality_pipeline", "quality_pipeline.py"),
    ("chart_safety", "chart_safety.py"),
    ("transition_generator", "transition_generator.py"),
]

_REPORTING_MODULES = [
    "models",
    "validators",
    "figure_binding",
    "synthesis",
    "narrative_planner",
    "section_packet",
    "global_editor",
    "composer",
    "section_writer",
    "pipeline",
]

_loaded: Dict[str, types.ModuleType] | None = None


def load_production() -> Dict[str, types.ModuleType]:
    """Return the production modules keyed by short name.

    Keys: state, content_safety, transition_layer, quality_pipeline,
    chart_safety, transition_generator, and reporting.<name> for each
    reporting module.  Raises RuntimeError if loading fails.
    """
    global _loaded
    if _loaded is not None:
        return _loaded

    root_package = types.ModuleType(_PACKAGE)
    root_package.__path__ = [str(_MODULE_ROOT)]
    sys.modules[_PACKAGE] = root_package

    loaded: Dict[str, types.ModuleType] = {}

    def load(name: str, filename: str) -> types.ModuleType:
        spec = importlib.util.spec_from_file_location(
            f"{_PACKAGE}.{name}", _MODULE_ROOT / filename
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)  # type: ignore[union-attr]
        except Exception as exc:  # pragma: no cover - defensive
            raise RuntimeError(
                f"failed to load production module {name}: {exc}"
            ) from exc
        loaded[name] = module
        return module

    for name, filename in _ROOT_MODULES:
        load(name, filename)

    reporting_package = types.ModuleType(f"{_PACKAGE}.reporting")
    reporting_package.__path__ = [str(_MODULE_ROOT / "reporting")]
    sys.modules[reporting_package.__name__] = reporting_package

    for name in _REPORTING_MODULES:
        load(f"reporting.{name}", f"reporting/{name}.py")
        # Expose reporting modules under their short names too, mirroring the
        # ``deep_research_v2.reporting.<name>`` import style used in code.
        loaded[name] = loaded[f"reporting.{name}"]

    _loaded = loaded
    return loaded


def production_file_hashes() -> Dict[str, str]:
    """SHA-256 of every loaded production source file (for reproducibility)."""
    import hashlib

    result: Dict[str, str] = {}
    files = [
        _MODULE_ROOT / "state.py",
        _MODULE_ROOT / "content_safety.py",
        _MODULE_ROOT / "transition_layer.py",
        _MODULE_ROOT / "quality_pipeline.py",
        _MODULE_ROOT / "chart_safety.py",
        _MODULE_ROOT / "transition_generator.py",
    ]
    files.extend(_MODULE_ROOT / "reporting" / f"{name}.py" for name in _REPORTING_MODULES)
    for path in files:
        if path.exists():
            result[str(path.relative_to(_PROJECT_ROOT))] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return result
