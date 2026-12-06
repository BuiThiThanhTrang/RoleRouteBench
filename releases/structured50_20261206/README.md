# Structured50 — frozen source snapshot, 2026-12-06

This directory adds the Structured Data Track B revision without replacing the
root runtime used by other published domains. `runtime/` preserves the source
and config bytes used for the 50-packet, one-action, reason1000 experiments.
Shared adapter dependencies are included for import and source-hash parity;
this is not a new Formal/Code/Database release.

- Bank identity: `structured_reasoning_official50_20261205`, 12+18+20 packets.
- Online: `structured_single_action.v1`, adapter v2.4,
  `structured_public_review.v1.reason1000`.
- Offline: `structured50.semantic.v1`.
- Executor: Qwen3.5-9B through HF, 12 attempted role calls, one action per turn.
- Results: [Markdown](results.md), [CSV](results.csv), [JSON](results.json).
- Hub update text: [dataset-card fragment](../../docs/structured50_hf_release_notes.md).
- Preparation/integration: [Vietnamese instructions](../../docs/structured50_release_preparation_vi.md).

## Reproduction boundary

The public GitHub snapshot does not contain the trusted packet bank or the
answer-bearing semantic profile. The research staging package separates
`local_only/runtime` (full trusted inputs) from `public` (sanitized Hub content).
Provision the exact bank and scoring resource bytes at the paths recorded in
the existing harness/scoring manifests before running their checks. Merely
downloading public task files does not install an independent gold checker.
Runtime/config locks are retained rather than disabled to make an incomplete
installation appear runnable.

From this snapshot's `runtime` directory, after provisioning trusted resources:

```powershell
python -m pip install -r requirements-shared-environment.txt
python -B -m unittest discover -s tests -p "test_structured50*.py" -v
python scripts/run_structured50_review_reason1000.py --config config/shared_environment/structured50_review_reason1000_20261205/jev_qwen9b.yaml --run-id structured50_jev_reproduction
```

Set `HF_TOKEN` and `OPENROUTER_API_KEY` through environment variables or the
snapshot's local `.env`; never commit credentials. Use the explicit LLM wrapper
and versioned configs for SOL/DeepSeek; the historical pre-client-fix wrapper
is retained only because it appears in source/config freeze ancestry. Preferred
LLM entrypoint: `config/shared_environment/structured50_deepinfra_20261206/run.py`
with the DeepInfra DeepSeek config, or the clientfix wrapper for SOL.

The staged trusted runtime passed 39 offline tests without hosted calls.
Results comprise seven methods x 50 recorded episodes. DeepSeek remains
provisional because `structuredv2-25-sa-finqa` still has ROUTER_SERVICE_ERROR;
the label does not distinguish HTTP faults from output/repair failures.
Human packet review and routing labels remain pending. No best-of trajectory
selection or new Structured Data empirical Track A release is claimed.

## Update scope

The proposed Hub component lives under `updates/structured50_20261206/` and is
not a root-card replacement. No upload occurs in the preparation script.
Structured40 remains historical; full combined-table integration and loader
validation are required before describing the active Hub bank as Structured50.
