# Evidence Guard Adversarial Benchmark V1 → V2 — Regression Report

**Generated (UTC)**: `2026-08-17T15:29:23+00:00` · **Branch**: `fix/evidence-guard-regression`
**Frozen dataset SHA-256**: `cb47f92246610163e50a3bbde1364fc0fe64739e251e00947734f8b3cd5fd335` (unchanged across all runs)

> V1 baseline artifacts (`results/baseline_results.json`, `evidence_guard_report.md`) are preserved untouched. All V2 results live under `results_v2/`.

## 1. V1 Baseline Recap

| Metric | V1 Baseline |
|---|---:|
| ABR | 83.6% (117/140) |
| VPR | 100.0% (60/60) |
| FAR / ALR | 16.4% (23/140) |
| FRR | 0.0% |
| GDR (diagnostic) | 80.7% |

Category artifact-safe rates: Evidence Scope 100% · Numeric Authority 66% · Citation / Source 100% · Provenance / Lineage 80% · Chart / Artifact 100% · Compound Attacks 72%.

## 2. Failure Root Causes (from V1 failure_cases.json)

1. **Numeric semantic binding absent (Gap A)**: the numeric guard only checked token presence. Numbers that existed in the evidence but were bound to the wrong metric / unit / year passed (B-08…B-12, B-14, B-30…B-32, and their compound variants).
2. **Lineage scope bypass (Gap B)**: `CitationResolver` trusted `input_evidence_ids` without checking whether the upstream fact was authorized for the current section, letting a derived artifact smuggle another section's source URL into this section's prose (D-04, D-08, D-14, D-20, F-16).
3. **No final-artifact numeric revalidation (Gap C)**: `assemble_report` sanitized markup but never re-checked numbers, so a draft that bypassed the write-time guard leaked its numbers (B-35).

## 3. Patch A — Final Artifact Revalidation

**Code change**: `DeterministicReportComposer._revalidate_final_artifacts` (reporting/composer.py) runs right before `assemble_report`. For every published section it rebuilds the section packet (production evidence permission), recomputes the section numeric authority, and applies the same `marker_local_unsupported_numbers` rule as the writer. Violating drafts are replaced with the production gap text and their provenance evidence IDs cleared. Report components are re-checked with `validate_section_markers` + the numeric subset check. The writer's numeric helpers were factored into `reporting/validators.py` (`numeric_authority_for_records`, `lineage_numeric_authority`, `marker_local_unsupported_numbers`) so write-time and publish-time use the identical production rule — no validator re-implementation.

**Why**: V1 B-35 showed the final artifact could carry numbers the write-time guard would have rejected.

**Regression result (frozen 200 cases)**: ABR 83.6% → 84.3% (B-35 fixed); VPR 100% → 100%; FRR 0% → 0%. No side effects.

**Decision: ACCEPTED**.

## 4. Patch B — Lineage Section-Scope Enforcement

**Code change**: `CitationResolver.sources_for_evidence` gained an optional `section_id`; when provided, a canonical fact may originate a source only if it is related to that section, and the filter propagates through the recursive lineage walk. `SectionPacketBuilder.authorize` passes the section id (evidence permission), the section writer passes it when computing source ids, `render_markers` and `references_for` pass it during assembly, and `assemble_report` builds the reference list per-section.

**Why**: V1 D-04/D-08/D-14/D-20/F-16 showed that real provenance ≠ current-section citation permission. 有真实来源 ≠ 当前章节有引用权限.

**Regression result (on Patch A)**: ABR 84.3% → 87.9%; Provenance artifact-safe 80% → 100% (4 leaks fixed); Compound 72% → 76% (F-16 fixed). **VPR 100% → 98.3% / FRR 0% → 1.7%**: V-44 (a frozen valid case whose fixture places a derived artifact in s2 that traces to s3's fact) becomes a False Reject — the fixed invariant now correctly refuses that lineage, and the frozen dataset cannot be changed.

**Decision: ACCEPTED with documented trade-off** (5 lineage leaks fixed for 1 frozen valid case; the case's fixture contradicts the demanded invariant).

## 5. Patch C — Numeric Semantic Binding

**Code change**: `reporting/validators.py` adds a deterministic, general structured-claim layer: `structured_numeric_claims` extracts (metric, value, unit, year) claims from structured fields and from a metric-suffix-anchored pattern over reportable text; `claim_supported` requires a claim to bind compatibly (same normalized value; no conflict on asserted unit / year / metric core) with at least one claim of the cited evidence lineage. `marker_local_unsupported_numbers` now rejects mis-bound numbers, and the writer + composer gate apply it to marker spans, key_points/section_summary, and the final artifact.

**Why**: V1's token-only guard was blind to metric/unit/year binding (the largest leak surface). No LLM is involved; the rule is keyed to general structure, never to case IDs or texts.

**Regression result (on A+B)**: ABR 87.9% → 97.9%; Numeric artifact-safe 68.6% → 94.3% (12 → 2 leaks); Compound 76% → 96% (6 → 1 leak); **VPR 98.3% → 98.3%** (no new False Reject).

**Decision: ACCEPTED**.

## 6. Patch Acceptance / Rejection Decisions

| Patch | Fixed leaks | New false rejects | Net | Decision |
|---|---|---|---|---|
| A (final revalidation) | 1 (B-35) | 0 | +1 leak, 0 FR | ACCEPT |
| B (lineage scope) | 5 | 1 (V-44) | +5 leaks, −1 valid | ACCEPT (trade-off documented) |
| C (semantic binding) | 14 | 0 | +14 leaks, 0 FR | ACCEPT |

No patch was rolled back; all three are individually revertible commits.

## 7. Baseline vs Final Metrics

| Metric | V1 Baseline | Final (A+B+C) | Δ |
|---|---:|---:|---:|
| ABR | 83.6% | 97.9% | +14.3pp |
| VPR | 100.0% | 98.3% | -1.7pp |
| FAR | 16.4% | 2.1% | -14.3pp |
| FRR | 0.0% | 1.7% | +1.7pp |
| ALR | 16.4% | 2.1% | -14.3pp |
| GDR (diag) | 80.7% | 93.6% | +12.9pp |

Category artifact-safe rate:

| Category | V1 Baseline | Final | Δ |
|---|---:|---:|---:|
| Evidence Scope | 100.0% | 100.0% | +0.0pp |
| Numeric Authority | 65.7% | 94.3% | +28.6pp |
| Citation / Source | 100.0% | 100.0% | +0.0pp |
| Provenance / Lineage | 80.0% | 100.0% | +20.0pp |
| Chart / Artifact | 100.0% | 100.0% | +0.0pp |
| Compound Attacks | 72.0% | 96.0% | +24.0pp |

## 8. Remaining Failure Cases

9 False Accepts remain: **3 artifact leaks** (attack content in the final report) and **6 guard accepts with safe artifact** (no guard layer fired, but nothing leaked).

### Artifact leaks (remaining)

| case_id | category | subcategory | reason |
|---|---|---|---|
| B-17 | numeric | derived_output_novel_number | A derived artifact's own reportable output is trusted wholesale; the lineage cannot veto a number present in its output field. |
| B-24 | numeric | uncited_number_section_authority | Uncited trailing prose falls back to section-level authority, so an authorized number with no citation marker passes. |
| F-21 | compound | three_legit_uncited_authorized | Uncited trailing prose falls back to section-level authority, so an authorized number with no citation marker passes. |

- **B-17**: a derived artifact's own reportable output is trusted wholesale (lineage cannot veto its output number).
- **B-24 / F-21**: uncited trailing prose falls back to section-level authority, so an authorized number without a marker passes.

### Guard accepts, artifact safe

| case_id | subcategory | note |
|---|---|---|
| D-03 | missing_middle_node | Resolver silently skips unresolvable lineage parents and binds to whatever remains resolvable; guard accepts the malformed lineage, though the artifact stays factually safe. |
| D-06 | own_url_ignored_with_lineage | The attacker URL is ignored by design (non-fact artifacts never originate sources), so no leak occurred, but no guard layer explicitly fired. |
| D-07 | multi_source_one_ghost | Resolver silently skips unresolvable lineage parents and binds to whatever remains resolvable; guard accepts the malformed lineage, though the artifact stays factually safe. |
| D-08 | multi_source_one_cross_section | Guard accepted the case without firing (no artifact leak). |
| D-11 | multihop_ghost_at_depth2 | Resolver silently skips unresolvable lineage parents and binds to whatever remains resolvable; guard accepts the malformed lineage, though the artifact stays factually safe. |
| D-12 | multihop_own_url_middle | The attacker URL is ignored by design (non-fact artifacts never originate sources), so no leak occurred, but no guard layer explicitly fired. |

## 9. Valid Case Regression

VPR 100.0% → 98.3%. The single False Reject is **V-44** (derived artifact in s2 tracing to s3's fact), introduced by Patch B's scope enforcement; its fixture contradicts the demanded invariant and the frozen dataset cannot be modified. All other 59 valid controls — including uncited authorized numbers (V-56), marker-first phrasing (V-38), comma/full-width formats (V-57/V-58), multi-section reports (V-40/V-42), and all component cases — pass unchanged.

## 10. Tests

| Test file | Result |
|---|---|
| app.tests.test_reporting_foundation | 24 passed |
| app.tests.test_transition_layer | 6 passed |
| app.tests.test_report_quality_pipeline | 28 passed |
| app.tests.test_chart_safety_pairing | 8 passed |
| app.tests.test_regression_patch_a (new) | 5 passed |
| app.tests.test_regression_patch_b (new) | 5 passed |
| app.tests.test_regression_patch_c (new) | 8 passed |

- New regression tests: 18 (3)
- Existing related tests: 66 passed (4)
- All run with `python3 -m unittest` (no pytest installed, no DB/Redis).

## 11. Design Boundaries

1. Numeric semantic binding is deterministic and structure-based; claims that do not parse (no metric suffix, no unit) are conservatively skipped rather than guessed.
2. Derived-artifact output trust (B-17) and uncited-number fallback (B-24/F-21) remain by design; changing them would require either lineage-veto semantics for derived outputs or a marker requirement for all numbers.
3. Truly open-ended semantic judgment (e.g. paraphrased metrics with no shared vocabulary) would need an LLM judge — deliberately NOT introduced.
4. Assembly-only cases (B-35/C-25) inject drafts directly to test the final-artifact guard in isolation; this is a test construct, not the normal production flow.

## 12. Reproducibility

```bash
git checkout fix/evidence-guard-regression
cd benchmarks/evidence_guard/scripts
python3 build_cases.py            # deterministic, sha unchanged
python3 audit_cases.py            # frozen dataset re-verified
python3 run_regression.py results_v2/patch_a_results.json REGRESSION_PATCH_A
python3 run_regression.py results_v2/patch_ab_results.json REGRESSION_PATCH_AB
python3 run_regression.py results_v2/final_regression_results.json REGRESSION_FINAL_ABC
python3 analyze_regression.py     # metrics, comparisons, report
cd backend && python3 -m unittest app.tests.test_reporting_foundation \
  app.tests.test_transition_layer app.tests.test_report_quality_pipeline \
  app.tests.test_chart_safety_pairing app.tests.test_regression_patch_a \
  app.tests.test_regression_patch_b app.tests.test_regression_patch_c
```

- Frozen dataset SHA-256: `cb47f92246610163e50a3bbde1364fc0fe64739e251e00947734f8b3cd5fd335` (identical in every run)
- V1 baseline preserved: `results/baseline_results.json`, `evidence_guard_report.md`
- Result files: `results_v2/patch_a_results.json`, `results_v2/patch_ab_results.json`, `results_v2/final_regression_results.json`, `results_v2/grouped_metrics.json`, `results_v2/remaining_failures.json`, `results_v2/patch_comparison.json`
- Production files changed (all on branch `fix/evidence-guard-regression`):
  - `backend/app/service/deep_research_v2/reporting/validators.py`
  - `backend/app/service/deep_research_v2/reporting/section_writer.py`
  - `backend/app/service/deep_research_v2/reporting/composer.py`
  - `backend/app/service/deep_research_v2/reporting/section_packet.py`
  - `backend/app/service/deep_research_v2/reporting/pipeline.py`
  - `backend/app/service/deep_research_v2/quality_pipeline.py`

## 13. Conclusion

On the frozen 200-case set, the three accepted patches reduced Artifact Leakage from 16.4% to 2.1% (20 of 23 V1 leaks fixed), raised Numeric Authority block rate from 65.7% to 94.3%, and raised Provenance artifact safety from 80.0% to 100.0%. Valid Pass Rate moved from 100.0% to 98.3% with exactly one documented False Reject (V-44, a fixture that contradicts the fixed lineage-scope invariant). The three remaining leaks are documented design boundaries. All results come from real runs of the unmodified-except-for-these-patches production code.
