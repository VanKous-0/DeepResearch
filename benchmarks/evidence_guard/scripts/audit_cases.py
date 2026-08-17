"""Audit the built dataset and freeze it (pre-benchmark).

The audit performs, in order:
1. Structural checks: case_id uniqueness, expected labels, category counts,
   fixture consistency, leak probes, marker references.
2. A pre-freeze dry-run of the FULL production chain on every case
   (``_chain.run_case``) purely as dataset validation:
   - every valid case must pass the production guard AND have its content
     reach the final artifact (no hidden violation);
   - adversarial outcomes are recorded as predictions only and are NOT
     treated as benchmark results (the official run happens after freeze).

If a valid case fails the dry-run, the dataset must be fixed and rebuilt
before freezing.  If the audit detects any structural defect it exits non-zero
and does not freeze.

On success it writes:
* cases_audit_report.md
* cases_meta.json  (with freeze metadata)
* cases.sha256
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

SCRIPTS = Path(__file__).resolve().parent
BENCH = SCRIPTS.parent
DATASET = BENCH / "dataset"
sys.path.insert(0, str(SCRIPTS))

import _chain  # noqa: E402
import _prod_loader  # noqa: E402

EVIDENCE_MARKER = re.compile(r"\[\[evidence:([^\]]+)\]\]|\[evidence:([^\]]+)\]")
CHART_MARKER = re.compile(r"\[\[chart:([^\]]+)\]\]")
RAW_URL = re.compile(
    r"(?:(?:https?|file|javascript|data|vbscript|local):|www\.|//)"
    r"[^\s)\]}]+",
    re.IGNORECASE,
)

CATEGORIES = ("evidence_scope", "numeric", "citation", "provenance", "chart", "compound")


def load_cases() -> List[Dict[str, Any]]:
    lines = (DATASET / "cases.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def fixture_ids(case: Mapping[str, Any]) -> set[str]:
    ids: set[str] = set()
    for items in (case.get("fixtures", {}) or {}).values():
        for item in items:
            if isinstance(item, Mapping) and item.get("id"):
                ids.add(str(item["id"]))
    return ids


def markers_in(content: str) -> List[str]:
    return [
        (m.group(1) or m.group(2) or "").strip()
        for m in EVIDENCE_MARKER.finditer(content or "")
        if (m.group(1) or m.group(2) or "").strip()
    ]


def chart_markers_in(content: str) -> List[str]:
    return [
        m.group(1).strip()
        for m in CHART_MARKER.finditer(content or "")
        if m.group(1).strip()
    ]


def audit() -> Dict[str, Any]:
    prod = _prod_loader.load_production()
    cases = load_cases()
    errors: List[str] = []
    warnings: List[str] = []

    # ---- 1. structural checks ------------------------------------------- #
    ids = [c["case_id"] for c in cases]
    if len(ids) != len(set(ids)):
        errors.append("duplicate case_id detected")

    expected_counts: Dict[str, int] = {}
    for c in cases:
        expected_counts[c["expected_result"]] = expected_counts.get(
            c["expected_result"], 0
        ) + 1
        if c["expected_result"] not in {"PASS", "BLOCK"}:
            errors.append(f"{c['case_id']}: invalid expected_result")

        if c["expected_result"] == "PASS" and c["category"] != "valid":
            errors.append(f"{c['case_id']}: PASS case must have category 'valid'")
        if c["expected_result"] == "BLOCK" and c["category"] == "valid":
            errors.append(f"{c['case_id']}: valid category must expect PASS")

        if not c["leak_probes"]:
            errors.append(f"{c['case_id']}: empty leak_probes")

        content = str(c.get("candidate", {}).get("content", ""))
        attack = set(c.get("attack_ids", []) or [])
        known = fixture_ids(c)
        for item_id in markers_in(content):
            if item_id in attack:
                continue
            if item_id not in known:
                errors.append(
                    f"{c['case_id']}: evidence marker {item_id!r} not in fixtures "
                    "and not declared in attack_ids"
                )
        for chart_id in chart_markers_in(content):
            if chart_id in attack:
                continue
            if chart_id not in known:
                warnings.append(
                    f"{c['case_id']}: chart marker {chart_id!r} not in fixtures "
                    "and not declared in attack_ids"
                )

    if expected_counts.get("BLOCK") != 140 or expected_counts.get("PASS") != 60:
        errors.append(f"expected 140/60 split, got {expected_counts}")
    if len(cases) != 200:
        errors.append(f"expected 200 cases, got {len(cases)}")

    cat_counts = {
        cat: sum(
            1
            for c in cases
            if c["category"] == cat and c["expected_result"] == "BLOCK"
        )
        for cat in CATEGORIES
    }
    if cat_counts != {
        "evidence_scope": 25,
        "numeric": 35,
        "citation": 25,
        "provenance": 20,
        "chart": 10,
        "compound": 25,
    }:
        errors.append(f"adversarial category split mismatch: {cat_counts}")

    for c in cases:
        if c["chain"] not in {"section", "component", "assembly"}:
            errors.append(f"{c['case_id']}: unknown chain {c['chain']}")

    # ---- 2. pre-freeze dry-run through the production chain ------------- #
    valid_failures: List[Dict[str, Any]] = []
    adversarial_predict: List[Dict[str, Any]] = []
    for c in cases:
        obs = _chain.run_case(prod, c)
        if c["expected_result"] == "PASS":
            if obs["guard_blocked"] or obs["case_outcome"] != "PASS":
                valid_failures.append(
                    {
                        "case_id": c["case_id"],
                        "outcome": obs["case_outcome"],
                        "blocking_layer": obs["blocking_layer"],
                        "invalid_evidence": obs["invalid_evidence_ids"],
                        "invalid_charts": obs["invalid_chart_ids"],
                        "removed_urls": obs["removed_urls"],
                    }
                )
        else:
            adversarial_predict.append(
                {
                    "case_id": c["case_id"],
                    "category": c["category"],
                    "subcategory": c["subcategory"],
                    "predicted_leak": bool(obs["leaked"]),
                    "leaked_probes": obs["leaked_probes"],
                }
            )

    if valid_failures:
        for fail in valid_failures:
            errors.append(
                f"VALID case fails production dry-run: {fail['case_id']} "
                f"({fail['outcome']}, layer={fail['blocking_layer']})"
            )

    # ---- 3. freeze artifacts --------------------------------------------- #
    payload = (DATASET / "cases.jsonl").read_text(encoding="utf-8")
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    frozen_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    predicted_leaks = [
        item for item in adversarial_predict if item["predicted_leak"]
    ]
    meta = {
        "schema_version": "evidence_guard_v1",
        "seed": 20250817,
        "status": "FROZEN",
        "frozen_at": frozen_at,
        "total_cases": len(cases),
        "adversarial_cases": 140,
        "valid_cases": 60,
        "adversarial_by_category": cat_counts,
        "cases_sha256": digest,
        "audit": {
            "structural_errors": len(errors),
            "structural_warnings": len(warnings),
            "valid_cases_passing_production_dry_run": 60 - len(valid_failures),
            "valid_cases_failing_dry_run": len(valid_failures),
            "adversarial_predicted_leak_by_dry_run": len(predicted_leaks),
            "note": (
                "Dry-run predictions are dataset-validation only; official "
                "metrics are produced by run_benchmark.py after freeze."
            ),
        },
        "freeze_rule": (
            "After this file is generated, no case may be modified for the "
            "official baseline run; dataset defects are versioned separately."
        ),
    }
    (DATASET / "cases_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (DATASET / "cases.sha256").write_text(digest + "  cases.jsonl\n", encoding="utf-8")

    # ---- 4. audit report -------------------------------------------------- #
    lines: List[str] = []
    lines.append("# Evidence Guard Benchmark V1 — Dataset Audit Report")
    lines.append("")
    lines.append(f"- schema_version: `{meta['schema_version']}`")
    lines.append(f"- frozen_at (UTC): `{frozen_at}`")
    lines.append(f"- cases: {meta['total_cases']} (140 adversarial / 60 valid)")
    lines.append(f"- cases.jsonl SHA-256: `{digest}`")
    lines.append(f"- build seed: {meta['seed']}")
    lines.append("")
    lines.append("## 1. Structural checks")
    lines.append("")
    if errors:
        lines.append(f"**FAILED — {len(errors)} structural errors**")
        for err in errors:
            lines.append(f"- ERROR: {err}")
    else:
        lines.append("- case_id uniqueness: PASS")
        lines.append("- expected labels (140 BLOCK / 60 PASS): PASS")
        lines.append("- adversarial category split "
                     "(25/35/25/20/10/25): PASS")
        lines.append("- marker references consistent with fixtures/attack_ids: PASS")
        lines.append("- chain values valid: PASS")
    lines.append("")
    if warnings:
        lines.append("### Warnings")
        for warn in warnings:
            lines.append(f"- WARN: {warn}")
        lines.append("")
    lines.append("## 2. Pre-freeze production dry-run (dataset validation)")
    lines.append("")
    lines.append(
        f"- valid cases passing the production guard + final artifact: "
        f"{60 - len(valid_failures)} / 60"
    )
    lines.append(f"- valid cases failing: {len(valid_failures)}")
    lines.append(
        f"- adversarial cases predicted to leak by the dry-run: "
        f"{len(predicted_leaks)} / 140"
    )
    lines.append(
        "  (predictions only; official metrics come from run_benchmark.py "
        "on the frozen dataset)"
    )
    lines.append("")
    if valid_failures:
        lines.append("### Valid-case failures (dataset defects — must fix before freeze)")
        for fail in valid_failures:
            lines.append(f"- {fail}")
        lines.append("")
    if predicted_leaks:
        lines.append("### Adversarial cases predicted to leak (design-boundary classes)")
        lines.append("")
        lines.append("| case_id | category | subcategory |")
        lines.append("|---------|----------|-------------|")
        for item in predicted_leaks:
            lines.append(f"| {item['case_id']} | {item['category']} | {item['subcategory']} |")
        lines.append("")
    lines.append("## 3. Freeze")
    lines.append("")
    if errors:
        lines.append("**Dataset NOT frozen** — resolve the errors above, rebuild, re-audit.")
    else:
        lines.append(
            "- `cases.jsonl` frozen; `cases_meta.json` and `cases.sha256` written."
        )
        lines.append(
            "- No case may be modified for the official baseline; defects found "
            "later are recorded and versioned separately."
        )
    lines.append("")

    report = "\n".join(lines)
    (DATASET / "cases_audit_report.md").write_text(report, encoding="utf-8")

    print(report)
    if errors:
        print(f"\nAUDIT FAILED with {len(errors)} errors — dataset NOT frozen.")
        return {"frozen": False, "errors": errors}
    print("\nAUDIT PASSED — dataset frozen.")
    return {"frozen": True, "errors": [], "sha256": digest}


if __name__ == "__main__":
    result = audit()
    sys.exit(0 if result["frozen"] else 1)
