# Pre-Fix State Record (fix/evidence-guard-regression)

- Branch: fix/evidence-guard-regression (from main @ e82f25b)
- Frozen dataset SHA-256: cb47f92246610163e50a3bbde1364fc0fe64739e251e00947734f8b3cd5fd335
- Frozen cases: 200 (140 adversarial / 60 valid) — NOT modified
- V1 Baseline (results/baseline_results.json, evidence_guard_report.md — preserved):
  - ABR 83.6% (117/140) · VPR 100.0% (60/60) · FAR/ALR 16.4% (23/140) · FRR 0.0% · GDR 80.7%
  - Category artifact-safe: evidence_scope 100% · numeric 65.7% · citation 100% · provenance 80% · chart 100% · compound 72%
- Targeted V1 failures (from results/failure_cases.json):
  - Gap A (numeric semantic binding): B-08..B-12, B-14, B-30..B-32 (12 numeric leaks)
  - Gap B (lineage scope bypass): D-04, D-08, D-14, D-20, F-16 (5 leaks) + D-03/D-07/D-11 (missing-node guard-accept)
  - Gap C (final assembly no numeric recheck): B-35 (assembly leak)
  - Derived-output trust: B-17 · uncited-number boundary: B-24, F-21
