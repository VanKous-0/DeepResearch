"""Run the official Evidence Guard baseline benchmark on the frozen dataset.

Executes every frozen case through the UNMODIFIED production chain
(``_chain.run_case``) and records the per-case observation.  This script only
constructs inputs, calls production code, and records PASS/BLOCK — it never
re-implements a validator and never modifies production logic.

Input : benchmarks/evidence_guard/dataset/cases.jsonl (frozen, SHA verified)
Output: benchmarks/evidence_guard/results/baseline_results.json

Usage : python scripts/run_benchmark.py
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
RESULTS = BENCH / "results"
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


def run() -> Dict[str, Any]:
    verify_frozen()
    prod = _prod_loader.load_production()
    cases = [
        json.loads(line)
        for line in (DATASET / "cases.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    observations: List[Dict[str, Any]] = []
    for index, case in enumerate(cases, 1):
        obs = _chain.run_case(prod, case)
        observations.append(obs)
        if index % 25 == 0 or index == len(cases):
            print(f"  processed {index}/{len(cases)} cases")

    payload = (DATASET / "cases.jsonl").read_text(encoding="utf-8")
    dataset_sha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    results = {
        "benchmark": "evidence_guard_adversarial_v1",
        "kind": "CURRENT_PRODUCTION_BASELINE",
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": {
            "path": str(DATASET / "cases.jsonl"),
            "sha256": dataset_sha,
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
            "DeterministicReportComposer.compose / assemble_report "
            "(final artifact assembly guard)",
        ],
        "production_source_hashes": _prod_loader.production_file_hashes(),
        "observations": observations,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    target = RESULTS / "baseline_results.json"
    target.write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {target} ({len(observations)} observations)")
    return results


if __name__ == "__main__":
    run()
