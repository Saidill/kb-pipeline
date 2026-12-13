# Experiments

One line per evaluation run, appended by `kb eval`. Never edit or delete lines.

| Date (UTC) | Config | Hit@5 | MRR | Stale@1 | Leak | Alias Hit@5 | Version acc. | Dup. recall | Commit | Result file | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-13 03:55 | default | 1.000 | 0.937 | 0.023 | 0.000 | 1.000 | 0.875 | 1.000 | 061f82e484bb+dirty | 20261213T035540Z_default.json | baseline: default configuration |
| 2026-12-13 03:58 | vector | 1.000 | 0.856 | 0.116 | 0.000 | 1.000 | 0.750 | 1.000 | 0ca80091757d | 20261213T035818Z_vector.json | baseline: first full comparison |
| 2026-12-13 03:58 | hybrid | 1.000 | 0.900 | 0.093 | 0.000 | 1.000 | 0.875 | 1.000 | 0ca80091757d | 20261213T035819Z_hybrid.json | baseline: first full comparison |
| 2026-12-13 03:58 | rerank | 0.982 | 0.894 | 0.046 | 0.000 | 1.000 | 0.875 | 1.000 | 0ca80091757d | 20261213T035820Z_rerank.json | baseline: first full comparison |
| 2026-12-13 03:58 | aliases | 1.000 | 0.937 | 0.023 | 0.000 | 1.000 | 0.875 | 1.000 | 0ca80091757d | 20261213T035821Z_aliases.json | baseline: first full comparison |
| 2026-12-13 03:58 | naive | 0.982 | 0.725 | 0.233 | 0.000 | 1.000 | 0.250 | 1.000 | 0ca80091757d | 20261213T035827Z_naive.json | baseline: no version filter (reference only) |
| 2026-12-13 04:07 | default | 1.000 | 0.937 | 0.023 | 0.000 | 1.000 | 0.875 | 1.000 | 759ade223e74 | 20261213T040704Z_default.json | after kb refresh with no data change (should match baseline) |
| 2026-12-13 05:47 | aliases | 1.000 | 0.937 | 0.023 | 0.000 | 1.000 | 0.875 | 1.000 | 61eda355beb0 | 20261213T054714Z_aliases.json | second aliases run: trend data for the web UI (no code change) |
| 2026-12-13 06:09 | default | 1.000 | 0.937 | 0.023 | 0.000 | 1.000 | 0.875 | 1.000 | b5db0d573f61+dirty | 20261213T060909Z_default.json | via admin UI |
| 2026-12-13 06:16 | vector | 1.000 | 0.856 | 0.116 | 0.000 | 1.000 | 0.750 | 1.000 | 4eb8d484aa0f | 20261213T061628Z_vector.json | via admin UI |
| 2026-12-13 06:16 | hybrid | 1.000 | 0.900 | 0.093 | 0.000 | 1.000 | 0.875 | 1.000 | 4eb8d484aa0f+dirty | 20261213T061629Z_hybrid.json | via admin UI |
| 2026-12-13 06:16 | rerank | 0.982 | 0.894 | 0.046 | 0.000 | 1.000 | 0.875 | 1.000 | 4eb8d484aa0f+dirty | 20261213T061631Z_rerank.json | via admin UI |
| 2026-12-13 06:16 | aliases | 1.000 | 0.937 | 0.023 | 0.000 | 1.000 | 0.875 | 1.000 | 4eb8d484aa0f+dirty | 20261213T061632Z_aliases.json | via admin UI |
