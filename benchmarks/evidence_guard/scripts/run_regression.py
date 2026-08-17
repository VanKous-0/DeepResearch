"""Run the frozen 200-case dataset against the CURRENT production code.

This is the regression benchmark driver for the targeted-fix phase.  It uses
the exact same frozen cases, expected labels, production call chain, and
observation schema as ``run_benchmark.py`` — only the output path differs so
the V1 baseline artifacts are never overwritten.

Usage:
    python scripts/run_regression.py results_v2/patch_a_results.json
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

SCRIPTS = Path(__file__).resolve().parent
BENCH = SCRIPTS.parent
DATASET = BENCH / "dataset"
sys.path.insert(0, str(SCRIPTS))

import _chain  # noqa: E402
import _prod_loader  # noqa: E402


def verify_frozen() -> None:
    digest_file = DATASET / "cases.sha256"
    payload = (DATASET / "cases.jsonl").read_text(encoding="utf-8")
    actual = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    recorded = digest_file.read_text(encoding="utf-8").split()[0]
    if actual != recorded:
        raise SystemExit(
            f"dataset integrity check FAILED: cases.jsonl sha256 {actual} "
            f"!= frozen {recorded}. Refuse to run a modified dataset."
        )


def run(out_path: Path, label: str) -> Dict[str, Any]:
    verify_frozen()
    prod = _prod_loader.load_production()
    cases = [
        json.loads(line)
        for line in (DATASET / "cases.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    observations: List[Dict[str, Any]] = []
    for index, case in enumerate(cases, 1):
        observations.append(_chain.run_case(prod, case))
        if index % 50 == 0 or index == len(cases):
            print(f"  processed {index}/{len(cases)} cases")

    payload = (DATASET / "cases.jsonl").read_text(encoding="utf-8")
    results = {
        "benchmark": "evidence_guard_adversarial_v1",
        "kind": label,
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": {
            "path": str(DATASET / "cases.jsonl"),
            "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
            "total_cases": len(cases),
        },
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "host": platform.node(),
        },
        "production_call_path": [
            "SectionContextBuilder.build (evidence routing)",
            "SectionPacketBuilder.build (evidence permission / allowlist)",
            "EvidenceScopedSectionWriter.write (marker validation + "
            "URL/markup sanitization + numeric authority)",
            "ReportPipeline._generate_components (component render + numeric check)",
            "DeterministicReportComposer.compose (PATCH A: final revalidation "
            "gate + assemble_report final artifact guard)",
        ],
        "production_source_hashes": _prod_loader.production_file_hashes(),
        "observations": observations,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {out_path} ({len(observations)} observations)")
    return results


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: run_regression.py <output.json> [label]")
    label = sys.argv[2] if len(sys.argv) > 2 else "REGRESSION"
    run(BENCH / sys.argv[1], label)
