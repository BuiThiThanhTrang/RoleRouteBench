# Structured50 results — 2026-12-06

Semantic scoring v1; seed42 + sorted packet ordinal; Qwen3.5-9B; budget12; reason1000; one action.

| Method | Passed | End-task pass | STOP F1 | Recovery | Router errors |
|---|---:|---:|---:|---:|---:|
| JEV | 21/50 | 26/50 | 87.5% | 12/32 (37.5%) | 0 |
| SOL | 18/50 | 25/50 | 92.3% | 8/30 (26.7%) | 0 |
| DREX | 16/50 | 18/50 | 80.0% | 15/43 (34.9%) | 0 |
| PPLX | 16/50 | 25/50 | 51.6% | 6/26 (23.1%) | 0 |
| DeepSeek / DeepInfra | 19/50 | 30/50 | 57.6% | 13/29 (44.8%) | 1 |
| Single-agent | 17/50 | 22/50 | 97.1% | 3/28 (10.7%) | 0 |
| Predefined | 15/50 | 22/50 | 46.2% | 7/31 (22.6%) | 0 |

DeepSeek is provisional. ROUTER_SERVICE_ERROR also covers output/repair failures; it does not prove an HTTP outage.
Passed = public completion with STOP AND independent semantic correctness. End-task pass does not require STOP.
STOP F1 includes the reserved zero-budget decision. Recovery opportunity sets depend on each policy.
Public verification is evidence consistency plus an agent review, not a gold oracle. One seed; development cohort; no human routing gold.
