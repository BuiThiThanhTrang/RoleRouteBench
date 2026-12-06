# Structured50: difficulty rebalancing and varied routing requirements

Prepared on 2026-12-06 for `TrangBui/RoleRouteBench`. This is a Structured Data
Track B update component and dataset-card fragment, not a replacement for the
whole Hub README or a new global release number. It has not been uploaded.

## Scope and task composition

The versioned cohort `structured_reasoning_official50_20261205` contains **50
tasks**: 12 anchor tasks, 18 retained tasks, and 20 selected additional candidates.
The approved membership is frozen. This is a reselected cohort, not 50 additions
to Structured40 and not an assumption that the old 40 tasks are a subset.

| Source | Packets | Source notice retained |
|---|---:|---|
| WikiTableQuestions | 10 | CC-BY-SA-4.0 |
| HiTab | 16 | Computational Use of Data Agreement v1.0 |
| FinQA | 11 | Upstream MIT notice |
| TAT-QA | 11 | Upstream MIT notice |
| MultiHiertt | 2 | Upstream MIT notice |

Per-packet source IDs, splits, pinned revisions/archive hashes, and original
license texts accompany the component. Notices describe the supplied upstream
repositories; underlying tables/reports may retain their own rights. The
benchmark software license does not relicense source data. Historical metadata
with pending provenance/license review is preserved, not silently promoted.

Tasks include lookups, filtered counts/sums, extrema, hierarchical headers,
ratios and differences, text definitions, multiple answer spans, and cases
requiring table/text or multiple-table evidence. Short controls coexist with
longer evidence and repair paths. These requirements describe task diversity;
they do not prescribe a gold role sequence or require every task to use every
role. Router flexibility is examined through its actual decisions and public
states, separately from executor tool arguments and output correctness.

The tasks were selected and calibrated to support observable progress with a
small executor. This is an empirical design goal, not a guarantee that every
task is solved by Qwen or that dynamic routing must beat the baselines.

## Frozen environment and visibility

- Domain: `structured_data_processing`; adapter: `structured_data.table_qa.v2.4`.
- Executor: `Qwen/Qwen3.5-9B:primeintellect` through Hugging Face Inference
  Providers, max output 16,384 tokens, one tool action per selected-role turn.
- Budget: 12 attempted role calls; rejected preconditions consume a call.
  A reserved STOP decision remains available at zero remaining calls.
- Seven specialist roles: Table Inspector, Header Resolver, Evidence Selector,
  Numerical Analyst, Answer Composer, Evidence Verifier, Failure Diagnoser.
  The single-agent baseline receives the domain tool union.
- Routers select only a role or STOP. They do not pass subgoals/instructions to
  the selected executor. No observable rejection guard masks invalid choices.
- The same public state, task/input inventory, current artifacts, task status,
  precondition blockers, and error/review feedback are available under the
  domain visibility contract. Gold answers, reference actions, source answer
  formulas, task-family labels, and outcome tables are not router inputs.

Completion uses `structured_public_review.v1.reason1000`: evidence consistency
and an agent review of scope, coverage, calculation, and representation must
support the current fresh candidate. Each review reason allows 1,000 characters.
Negative reviews still require an issue; the harness does not synthesize one or
repair a verdict. A changed candidate invalidates prior readiness. Public
readiness is **not** independent task correctness and can still approve an
incorrect answer. Archived manifests retain adapter v2.4; the review protocol
is a separate explicit version, not an implicit adapter upgrade.

SOL and DeepSeek router requests both use reasoning effort `low`, temperature
0, a 4,096-token output cap, strict structured output, and one output-repair
attempt. DeepSeek uses `deepseek/deepseek-v4.1-flash-1017` through OpenRouter,
pinned to DeepInfra with no provider fallback. Equal effort labels do not
establish equal reasoning-token use or compute across models/providers.

## Scoring and metric definitions

Independent evaluation is `structured50.semantic.v1`. It accepts explicitly
reviewed complete text equivalents, constrained year-set representations,
unit aliases, and the documented explicit scale conversion. It does not accept
arbitrary substrings, reverse signs, or broadly relax numeric tolerances.
Scoring resources remain evaluator-only; no normalization reveals gold online.

- **Passed**: public completion with STOP **and** independent final-answer pass.
- **End-task pass**: a fresh final answer passes the independent semantic
  checker, whether or not the system verified it or selected STOP.
- **Public pass + STOP**: online workflow success alone; retained as a separate
  diagnostic and never substituted for independent correctness.
- **STOP F1**: STOP against a fresh gold-correct, publicly ready state; includes
  the zero-budget decision. Continuing in such a state is a false negative.
- **Recovery**: final independent correctness among episodes that encounter a
  public error/rejection before a correct candidate exists, with budget left.
  Opportunity sets are policy-dependent; this is system recovery, not a causal
  measure of router skill alone.

## Current results

Each method has 50 recorded episodes, seed 42 plus the full sorted packet
ordinal. Scores use the same bank and scoring revision. Current source/config
snapshots are preserved; wrappers differ explicitly for generic LLM routers.

| Method | Passed | End-task pass | STOP F1 | Recovery | Router-error episodes |
|---|---:|---:|---:|---:|---:|
| JEV | 21/50 | 26/50 | 87.5% | 12/32 (37.5%) | 0 |
| SOL | 18/50 | 25/50 | 92.3% | 8/30 (26.7%) | 0 |
| DREX | 16/50 | 18/50 | 80.0% | 15/43 (34.9%) | 0 |
| PPLX | 16/50 | 25/50 | 51.6% | 6/26 (23.1%) | 0 |
| DeepSeek / DeepInfra* | 19/50 | 30/50 | 57.6% | 13/29 (44.8%) | 1 |
| Single-agent | 17/50 | 22/50 | 97.1% | 3/28 (10.7%) | 0 |
| Predefined | 15/50 | 22/50 | 46.2% | 7/31 (22.6%) | 0 |

*DeepSeek remains provisional: `structuredv2-25-sa-finqa` ends in
`ROUTER_SERVICE_ERROR`. That label also covers structured-output/repair failures;
it does not prove a provider outage. Five error episodes were rerun once and
replaced regardless of pass/fail. Raw earlier overwritten attempts are no longer
available as complete archives; the retry log and attempt note are retained
locally. Do not describe the run as zero-error or best-of-selected. GLM has no
completed run and is not included.

All 23 DeepSeek and 26 PPLX PREMATURE_STOP episodes occur at zero budget. Their
low STOP F1 must not be summarized as abandoning tasks with unused calls.
Conversely, a wrong answer approved by the executor verifier is not sufficient
evidence that the router ignored its visible STOP signal.

JEV currently has the strongest verified completion count. DeepSeek reaches
more independently correct final candidates but often does not complete the
verification workflow. DREX has 118 rejected Verifier selections over 21 tasks;
PPLX often alternates diagnosis and execution; SOL favors repeated inspection
and numerical analysis. These are descriptive observations from one seed,
not statistical dominance or evidence of task-specific routing training.

The table supersedes neither historical Structured40 results nor their metric
definitions. In particular, its Passed column is the joint success metric;
historical public-only pass counts are not directly comparable.

## Files, review status, and later updates

The public component contains sanitized packet manifests, exact public task/
table/document/contract files, license notices, public provenance, role cards,
and sanitized result summaries. It also includes one compact JEV trajectory
per packet, selected independently of success (50 records), with separate
reference outcomes and no raw model messages. Trusted answers, reference actions, answer-
bearing provenance, raw prompts/responses, and machine-local run archives are
excluded. Full trusted packets and semantic profiles are prepared separately
for local evaluator use. Public packets alone are not a complete independent
grader installation; do not claim full private-evaluator reproduction from
this public export alone.

Human packet review and routing gold labels remain pending. The cohort is a
curated development/research full split, not a sealed held-out test set.
Published upstream test splits do not establish absence of model exposure.
This update does not add Structured Data empirical Track A states or labels.

Future revisions may add samples and sources after calibration, coverage,
deduplication, checker, and provenance review. No future quota or release date
is promised. Membership, online protocol, scorer, executor bindings, and
historical results must remain versioned separately.

For the current Hub dataset, replacement of Structured40 by Structured50 would
change Track B coverage from 122 to 132 tasks **only after** rebuilding the
combined tables and validating all untouched domains. Do not merely edit those
counts or overwrite the root README with this fragment. Upload the component
under `updates/structured50_20261206/` for review, then integrate deliberately.
