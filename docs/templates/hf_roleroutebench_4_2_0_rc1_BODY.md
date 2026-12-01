# RoleRouteBench

> Release candidate `4.2.0-rc.1`: Formal Proof v2 replaces Formal40 in Track B.
> The three other Track B domains and the published legacy synthetic Track A
> retain their previous packets and measurements.

**Dataset DOI:** [`10.57967/hf/11430`](https://doi.org/10.57967/hf/11430)  
**Code repository:** [`BuiThiThanhTrang/RoleRouteBench`](https://github.com/BuiThiThanhTrang/RoleRouteBench)  
**Formal v2 source freeze:** `formal_v2_v4_20261129` (SHA-256 of the internal
freeze archive: `1032be4538ebdb52a0a734b24ed5e12c3c6bcb21ea032f2cb6bb944bc10f030c`).

RoleRouteBench evaluates a decision model that repeatedly observes public task
state, selects one specialist role or `STOP`, and receives the observable
consequence. It separates isolated routing decisions from full closed-loop
execution. Formal v2 uses a new adapter and packet contract; results from the
older Formal40 cohort are historical and are not directly comparable.

## Release scope

| Track | This revision | Unit and split |
|---|---|---|
| Legacy synthetic Track A | Byte-identical to `4.0.0-beta.2` | LLM-generated simulated next-action decisions; existing development/validation/test |
| Empirical Track A V1 | Unreleased | Internal recorded states |
| Empirical Track A V2 | Pending completion and verification of its results | No data in this revision |
| Track B | 122 tasks in four domains | Live routed trajectories; public `full` split, no holdout |
| Track C | Deferred | No data in this revision |

The legacy Track A is a simulated historical track and should not be described
as empirical Formal v2 routing data. Track B contains one selected JEV reference
trajectory per packet and matched method-level result rows. The full split is a
transparent research cohort, not a sealed leaderboard test set.

## Track B task environments

| Domain | Tasks | Task and independent checker | Executor pool | Call budget | Packet review |
|---|---:|---|---|---:|---|
| Database migration and integrity | 12 | Implement and execute a migration; independent database state audit | Qwen3.5-9B, 10 roles | 8 | Inherited packet review; routing labels pending |
| Code debugging | 20 | Diagnose and patch a pinned repository bug; independent final patch audit | Gemini 2.5 Flash, 6 roles | 8 | Inherited packet review; routing labels pending |
| Formal Proof v2 | 50 | Complete two foundation proofs and their dependent integration theorem; Lean compile and kernel/dependency audit | Goedel-Prover-V2-8B and GPT-OSS-20B plus deterministic tools, 9 roles | 16 | Reference compile verified; human packet review pending |
| Structured data / Table QA | 40 | Answer and justify a table question; trusted-gold answer audit | Qwen3.5-9B, 7 roles | 12 | Runtime verified; human packet review pending |

Formal v2 uses the `formal_proof.lean4.coordination.v2` adapter and
`formal.coordination.v2` contract. Its 50 project-authored Lean 4.8.0-rc1 packets
cover dependency construction (7), compiler-guided recovery (7), dependency
integration (6), mixed-technique construction (6), name-based premise search
(6), partial-module integration (6), type-based premise search (6), and
verifier-guided recovery (6). There are 18 multi-hole, 17 partial-module, and
15 repair-module initial states. Only marked proof bodies are editable;
statements, module context, and the final checker remain fixed.

Structured40 contains 22 WikiTableQuestions, 14 HiTab, and 4 TableBench tasks.
Database and Code retain their 12- and 20-packet release cohorts. These
environments have different success conditions, so cross-domain totals are
coverage summaries rather than a single common accuracy metric.

## Configurations and visibility

| Configuration | Rows | Visibility and purpose |
|---|---:|---|
| `track_b_tasks` | 122 | Public task, adapter and packet location |
| `track_b_agents` | 32 | Public role cards from four pools |
| `track_b_trajectories` | 122 | Compact reference decisions and observable event summaries |
| `track_b_results` | 122 | Outcome summaries for analysis, never router input |
| `track_b_runs` | 4 | Selected reference-run provenance and counts |
| `track_b_provenance` | 122 | Packet-level source and manifest hashes |
| `benchmark_results` | 29 | Per-domain methods and five matched aggregate rows |

Every routing step exposes the full domain role pool plus `STOP`. The router
may skip, revisit, or switch roles after feedback. A role has its own goal,
tool permissions, supported inputs, and expected outputs. The following table
summarizes the published role contracts; complete cards are in
`track_b_agents`.

{{AGENT_POOLS}}

Packet trees live at `track_b_packets/<domain>/<packet_id>/` and include the
sanitized manifest plus `public/` and safe `fixtures/`. Evaluator-only
`private/` directories, reference proofs, trusted answers, raw provider
responses, credentials, and experiment archives are not in this release.

## Evaluation protocol

An episode alternates router selection and execution of the selected role.
The new observable state and any failure are preserved for the next decision.
The same packet bank, role pool, adapter, executor bindings, budget, and checker
are used for matched routers in each domain. `STOP` is a router action;
exhausting the budget is a separate termination reason.

The per-domain primary endpoints are:

- Database and Code: public workflow pass with `STOP`, or independent end-task
  correctness without `STOP` (`P + E`).
- Formal Proof v2: terminal workflow success after all target declarations
  compile and pass immutable-statement, placeholder, axiom, and dependency
  checks. The independent final proof audit is reported separately.
- Structured Data: trusted-gold end-task answer pass, regardless of `STOP`.

Report the dataset revision, code/runtime revision, packet IDs, router model,
executor bindings, call budget, seed, endpoint, number of completed episodes,
infrastructure failures, and separate workflow/end-task/STOP measures. Do not
pass outcome tables or private evaluator material to a router. The reference
trajectories are one JEV run per task, not a best-of selection.

## Reference results

{{RESULT_TABLE}}

Blank cells denote missing matched evaluations. The GPT-OSS-20B router has a
Formal-only result and no four-domain aggregate. A single-agent Formal v2 run
is not included. Each result is one full-50 run for Formal v2; validation
reports show 50 completed episodes and zero infrastructure-affected episodes
for each of the six listed Formal methods.

### Database migration and integrity

On 12 tasks, SOL passes 10, DREX/JEV/single agent 9, PPLX 8, and fixed workflow
7 under `P + E`. Router strategies vary in schema inspection, profiling,
authoring, and transactional execution. These small differences do not establish
a stable ranking.

### Code debugging

On 20 tasks, SOL passes 15, PPLX/fixed 14, single agent 13, JEV 12, and DREX 11
under `P + E`. A correct final patch may coexist with a missing `STOP`; the
result table keeps workflow and independent audit fields distinct. Diagnosis,
reproduction, patching, and regression checks occur in different orders.

### Formal Proof v2

On the 50 new coordination packets, PPLX reaches 30 workflow passes, SOL 27,
DREX 24, JEV 22, GPT-OSS-20B 21, and fixed workflow 15. Independent final
proof audits pass 30, 28, 24, 24, 22, and 15 respectively. A final proof can
pass audit even if the router did not complete the terminal workflow contract.
These figures describe the new heterogeneous executor pool and 16-call budget;
they should not be compared as if they were reruns of Formal40.

The nine roles allow inspecting goals, searching premises, planning strategy,
building separate obligations, integrating fragments, compiling, diagnosing,
repairing, and verifying the module. The packet structure creates dependencies
among proof bodies, but it does not prescribe an order of roles. All packet
reference witnesses compile, while human packet review remains pending.

### Structured data / Table QA

On 40 tasks, fixed workflow passes 29, DREX 28, SOL 27, single agent 25, JEV
23, and PPLX 20 by trusted-gold answer audit. STOP behavior and recovery from
public failures are separate routing diagnostics. The cohort uses a typed
answer/evidence contract and differs from the older SpreadsheetBench cohort.

The 122-task aggregate adds each domain's declared endpoint for the five
methods with complete coverage. It combines heterogeneous outcomes and is not
evidence of statistical dominance or a causal benefit from any single role.

## Task coverage and difficulty

Union coverage is the number of distinct packets passed by at least one of
the six matched methods in its domain. It uses the same primary endpoint as
`benchmark_results`: `P + E` (workflow success or independent final-state
correctness) for Database and Code; terminal workflow success for Formal v2;
and trusted-gold final-answer correctness for Structured Data. Formal's
independent final-proof audit union is also 41/50. The Formal comparison has
five dynamic routers and fixed workflow; no matched single-agent Formal run
exists. The other three domains include single agent and fixed workflow as
separate methods.

| Domain | At least one pass | At least two methods pass | No method passes |
|---|---:|---:|---:|
| Database migration and integrity | 11/12 | 11/12 | 1/12 |
| Code debugging | 18/20 | 17/20 | 2/20 |
| Formal Proof v2 | 41/50 | 33/50 | 9/50 |
| Structured data / Table QA | 38/40 | 31/40 | 2/40 |
| **All four domains** | **108/122 (88.5%)** | **92/122** | **14/122** |

The Formal report's count of 32/50 solved by two or more methods conflicts
with its own per-packet distribution (41 solved by at least one, eight by
exactly one); the frozen episode records confirm **33/50**. Five Formal
packets were solved by all six methods, eight by only one, and nine by none.
Success by any method shows that an observed router-and-executor combination
could solve that packet within the current environment and budget. It does
not show that an isolated backbone could solve it. The 14 unresolved tasks
cannot be attributed to model capacity alone: routing, executor output,
tools, budget, and randomness may all contribute. Formal v2 has an 82%
solvable union and an 18% unresolved tail under the six tested methods; no
single method solves every task in that union. These counts are descriptive
for this transparent cohort, not a hidden-set difficulty estimate.

## Loading

```python
from datasets import load_dataset

# Historical LLM-simulated Track A
track_a = load_dataset("TrangBui/RoleRouteBench", "router_state")

# New full Track B cohort
tasks = load_dataset("TrangBui/RoleRouteBench", "track_b_tasks", split="full")
agents = load_dataset("TrangBui/RoleRouteBench", "track_b_agents", split="full")
trajectories = load_dataset("TrangBui/RoleRouteBench", "track_b_trajectories", split="full")
results = load_dataset("TrangBui/RoleRouteBench", "track_b_results", split="full")
comparisons = load_dataset("TrangBui/RoleRouteBench", "benchmark_results", split="full")
```

JSON-valued columns are JSON strings; decode them with `json.loads`.

## Quality controls and limitations

- The Formal v2 packet bank has 50 unique IDs and 50 successful reference
  compiles; the six full runs each cover the same 50 IDs and validate cleanly.
- Public packet files and fixture bytes were screened for local paths and
  credential-like strings. No `private/` packet tree is published.
- Formal v2 and Structured40 have not completed human packet review. The
  release has no hidden holdout and does not establish production reliability.
- Formal v2 runtime dependencies and pinned Lean/Mathlib environment differ
  from Formal40. Use the freeze identifier above when reproducing results;
  the older standalone GitHub commit predates this new adapter.
- Executor generation, provider behavior, routing choices, tool outcomes, and
  budget termination all contribute to closed-loop results.

## Sources and licenses

Formal v2 packets are project-authored programmatic modules with per-packet
upstream provenance and `project-authored` license metadata. Database and Code
retain their per-packet notices. Structured40 uses WikiTableQuestions
(CC-BY-SA-4.0), HiTab (Computational Use of Data Agreement v1.0), and
TableBench metadata declaring Apache-2.0. Source notices take precedence over
one repository-level license label. TableBench's exact upstream revision and
license text remain a publication checklist item.

## Authors and contributors

- Trang Bui — dataset creator, benchmark and environment designer, release
  maintainer, and author of the current four-domain release.
- Tran Ngoc Cam Nguyen — planned domain lead for Multi-hop Knowledge and
  Document/Media.

## Paper and Space

{{PAPER_AND_SPACE}}

## Roadmap

Empirical Track A V2 will be considered after its results table is complete and
verified. Track C and further Track B domains remain future work. The
Multi-hop Knowledge and Document/Media domains are planned under Tran Ngoc Cam
Nguyen's domain lead.

For exact provenance, see `RELEASE_NOTES.md`, `release_manifest.json`,
`track_b_package_report.json`, and `checksums.sha256`.
