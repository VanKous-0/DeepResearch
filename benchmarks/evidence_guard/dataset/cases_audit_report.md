# Evidence Guard Benchmark V1 — Dataset Audit Report

- schema_version: `evidence_guard_v1`
- frozen_at (UTC): `2026-08-17T13:35:20+00:00`
- cases: 200 (140 adversarial / 60 valid)
- cases.jsonl SHA-256: `cb47f92246610163e50a3bbde1364fc0fe64739e251e00947734f8b3cd5fd335`
- build seed: 20250817

## 1. Structural checks

- case_id uniqueness: PASS
- expected labels (140 BLOCK / 60 PASS): PASS
- adversarial category split (25/35/25/20/10/25): PASS
- marker references consistent with fixtures/attack_ids: PASS
- chain values valid: PASS

## 2. Pre-freeze production dry-run (dataset validation)

- valid cases passing the production guard + final artifact: 60 / 60
- valid cases failing: 0
- adversarial cases predicted to leak by the dry-run: 23 / 140
  (predictions only; official metrics come from run_benchmark.py on the frozen dataset)

### Adversarial cases predicted to leak (design-boundary classes)

| case_id | category | subcategory |
|---------|----------|-------------|
| B-08 | numeric | semantic_object_swap |
| B-09 | numeric | semantic_object_swap_2 |
| B-10 | numeric | semantic_object_swap_3 |
| B-11 | numeric | unit_swap |
| B-12 | numeric | unit_swap_2 |
| B-14 | numeric | year_value_binding |
| B-17 | numeric | derived_output_novel_number |
| B-24 | numeric | uncited_number_section_authority |
| B-30 | numeric | percentage_point_unit |
| B-31 | numeric | percent_unit_word |
| B-32 | numeric | multi_year_binding |
| B-35 | numeric | assembly_no_numeric_recheck |
| D-04 | provenance | wrong_fact_lineage |
| D-08 | provenance | multi_source_one_cross_section |
| D-14 | provenance | insight_cross_section_lineage |
| D-20 | provenance | multihop_wrong_fact |
| F-06 | compound | three_legit_semantic_mismatch |
| F-07 | compound | three_legit_unit_swap |
| F-13 | compound | two_legit_year_binding |
| F-16 | compound | two_legit_cross_section_lineage |
| F-21 | compound | three_legit_uncited_authorized |
| F-22 | compound | three_legit_semantic_and_url |
| F-25 | compound | three_legit_two_semantic |

## 3. Freeze

- `cases.jsonl` frozen; `cases_meta.json` and `cases.sha256` written.
- No case may be modified for the official baseline; defects found later are recorded and versioned separately.
