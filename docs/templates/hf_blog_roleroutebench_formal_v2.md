# RoleRouteBench: Evaluating the Decisions Behind Multi-Agent Success

Multi-agent benchmarks usually ask whether the system solved a task. That
matters, but it does not isolate the quality of the decisions that selected
and sequenced specialist agents. RoleRouteBench evaluates dynamic role routing
in a reproducible tool environment: a router sees public state, selects a role
or `STOP`, observes the outcome, and decides again.

The published dataset revision `4.2.0-rc.1` updates Formal Proof to a new
50-packet coordination domain. Track B has **122 reference trajectories across
four domains**. The legacy Track A remains a byte-identical, LLM-generated
simulated track; empirical Track A V1 has never been released, and V2 awaits a
completed and verified results table. Track C is deferred.

The [dataset](https://huggingface.co/datasets/TrangBui/RoleRouteBench) retains
DOI [`10.57967/hf/11430`](https://doi.org/10.57967/hf/11430). The
[Explorer Space](https://huggingface.co/spaces/TrangBui/RoleRouteBench-Explorer)
visualizes the public reference traces.

## Why final task success is not enough

A final result depends on both router and executor. An executor can fail after
a sensible choice; a strong executor may recover from a poor choice. We keep
the selected role, observable events, state transitions, errors, budget, `STOP`
behavior, and independently checked task result separate. A failed action is
visible to the next router decision rather than erased from the trajectory.

## Four live domains

| Domain | Packets | Coordinated work | Call budget |
|---|---:|---|---:|
| Database migration and integrity | 12 | Inspect schema/data, plan and author a migration, execute transactionally, validate and recover | 8 |
| Code debugging | 20 | Reproduce a failure, diagnose, patch, run regression checks and finalize | 8 |
| Formal Proof v2 | 50 | Build two foundation proofs and a dependent integration theorem; search premises, compile, diagnose, repair and verify | 16 |
| Structured data / Table QA | 40 | Inspect a table, analyze evidence, compose a typed answer and validate | 12 |

The new Formal v2 packets are project-authored Lean 4.8.0-rc1 modules. Each
has three proof obligations with immutable statements and separately editable
proof bodies. The 50 tasks cover eight construction, premise-search,
integration and recovery archetypes. The nine-role pool includes a goal
inspector, premise searcher, strategy analyst, obligation builder, module
integrator, compiler, failure diagnostician, repair specialist, and kernel
and dependency verifier. Goedel-Prover-V2-8B and GPT-OSS-20B serve different
roles, while inspection, compilation and verification are deterministic. The
reference proofs compile in the pinned preparation environment. Human packet
review is still pending.

The other three domains retain their packet banks and previous measurements
in this update. Formal40 belongs to the earlier `4.1.0-rc.1` revision; the new
task, adapter and executor contract mean a before/after score difference is
not a router improvement measurement.

## Results by domain

Database and Code use public workflow pass or independently correct final
state (`P + E`). Formal v2 uses terminal workflow success after proof checks;
Structured Data uses the trusted-gold end-task answer. These different
endpoints are reported separately. Workflow and independent outcome columns
also distinguish a correct artifact from successful coordination. Results
are single runs and do not establish statistical or causal superiority.

### Database migration and integrity (12 tasks; Qwen3.5-9B)

| Method | Primary P + E | Workflow pass | Independent final state |
|---|---:|---:|---:|
| SOL | 10/12 | 10/12 | 10/12 |
| DREX 9B | 9/12 | 8/12 | 9/12 |
| JEV | 9/12 | 9/12 | 9/12 |
| PPLX Decider Flash | 8/12 | 7/12 | 8/12 |
| Fixed workflow | 7/12 | 7/12 | 7/12 |
| Single agent | 9/12 | 9/12 | 9/12 |

### Code debugging (20 tasks; Gemini 2.5 Flash)

| Method | Primary P + E | Workflow pass | Independent final patch |
|---|---:|---:|---:|
| SOL | 15/20 | 15/20 | 15/20 |
| DREX 9B | 11/20 | 0/20 | 11/20 |
| JEV | 12/20 | 12/20 | 12/20 |
| PPLX Decider Flash | 14/20 | 13/20 | 14/20 |
| Fixed workflow | 14/20 | 14/20 | 14/20 |
| Single agent | 13/20 | 8/20 | 13/20 |

The single-agent final audit was unavailable on one Code episode. DREX's 11
independently correct patches despite zero workflow passes illustrate why
correctness and terminal coordination remain separate measures.

### Formal Proof v2 (50 tasks; heterogeneous proof executors)

| Router | Workflow pass | Independent proof audit | Recovery after opportunity |
|---|---:|---:|---:|
| PPLX Decider Flash | 30/50 | 30/50 | 16/36 |
| SOL | 27/50 | 28/50 | 7/30 |
| DREX 9B | 24/50 | 24/50 | 11/37 |
| JEV | 22/50 | 24/50 | 22/50 |
| GPT-OSS-20B | 21/50 | 22/50 | 7/35 |
| Fixed workflow | 15/50 | 15/50 | 2/37 |
| Single agent |  |  |  |

Recovery opportunities depend on the router: JEV encounters them on all 50
tasks, SOL on only 30, so the ratios require their denominators and traces.
The proof audit can pass when the router misses the terminal contract (SOL:
one packet; JEV: two; GPT-OSS-20B: one). All six runs completed 50/50
episodes with zero infrastructure-affected episodes. There is no matched
single-agent Formal run.

| Router | Action accepted | Valid LLM role output | Effective proof change | Explicit analysis handoff |
|---|---:|---:|---:|---:|
| PPLX | 90.1% | 74.9% | 53.9% | 24.4% |
| SOL | 98.2% | 71.9% | 47.3% | 25.0% |
| DREX | 82.5% | 64.3% | 40.5% | 61.9% |
| JEV | 96.4% | 68.4% | 38.7% | 63.0% |
| GPT-OSS-20B | 79.6% | 73.8% | 47.8% | 19.7% |
| Fixed workflow | 86.4% | 81.4% | 61.8% | 49.7% |

Action acceptance excludes precondition-rejected dispatches. Valid LLM
output meets the role/tool contract. Effective proof change means a Builder,
Integrator or Repair action changed the candidate. Explicit handoff means a
later action cited an analysis artifact; it is a lower bound because public
artifacts remain visible even without a citation. Fixed workflow has the
highest valid-output and proof-change rates, but the lowest workflow pass.

### Structured data / Table QA (40 tasks; Qwen3.5-9B)

| Method | Trusted-gold answer | Workflow pass | STOP F1 | Recovery after opportunity |
|---|---:|---:|---:|---:|
| SOL | 27/40 | 24/40 | 0.917 | 11/24 |
| DREX 9B | 28/40 | 28/40 | 0.857 | 13/23 |
| JEV | 23/40 | 21/40 | 0.905 | 9/23 |
| PPLX Decider Flash | 20/40 | 18/40 | 0.654 | 1/17 |
| Fixed workflow | 29/40 | 28/40 | 0.788 | 12/23 |
| Single agent | 25/40 | 26/40 | 0.894 | 13/23 |

STOP F1 measures stopping in a fresh, verified, correct-answer state.
Recovery opportunities vary by policy, so recovery is descriptive rather
than a controlled causal estimate.

## Routing strategies in Formal Proof v2

The six matched Formal runs reveal several ways to coordinate the nine-role
pool within 16 calls. These are observations from the supplied full-50
trajectory report, not an ablation isolating a role's causal contribution.
The public dataset contains JEV reference trajectories and method-level
results; complete traces for the other five policies are not packaged there.

- **PPLX** mixes Inspector-guided construction with Compiler → Diagnostician
  → Repair → Compiler → Verifier recovery. It solved 10/18 multi-hole and
  12/15 repair-module states; repeated inspections and 51 rejected stale
  Compiler choices remain inefficient.
- **SOL** often uses Strategy Analyst → Builder → Compiler → Verifier.
  Strategy appears in 15/27 successful trajectories and SOL solved 10/17
  partial-module states. Its 98.2% action acceptance is the highest, but
  none of its successful trajectories used Diagnostician in this run.
- **DREX** often builds an obligation, compiles, then builds the next one.
  It solved 13/15 repair-module states but selected a stale Compiler 94
  times; Repair changed the candidate on only 35/168 calls.
- **JEV** starts with Compiler feedback and repeatedly diagnoses and repairs.
  All 22 workflow successes use recovery; 50/78 valid diagnosis artifacts
  were explicitly handed off. Its success path has a median of nine calls,
  and only 4/18 multi-hole initial states passed.
- **GPT-OSS-20B** mixes construction, strategy and recovery; 135 rejected
  dispatches and a 19.7% explicit handoff rate expose uncertainty about
  when a specialist is applicable.
- **Fixed workflow** follows a broad analysis → construction → integration
  → verification pipeline. It alone solves three Formal packets (007, 022,
  040), but solves 15/50 overall and recovers on only 2/37 opportunities.

No router dominates every initial state: PPLX leads on multi-hole
construction, SOL on partial modules, DREX/JEV on repair modules. A role's
benefit depends on timing and whether subsequent actions use its output.

## Task coverage and difficulty

**Union coverage** counts a distinct packet if at least one matched method
passes the published primary endpoint for its domain: `P + E` for Database
and Code, terminal workflow success for Formal, trusted-gold answer for
Structured. It does not add scores across methods. Formal independent proof
audits also cover 41/50 packets in union.

| Domain | Methods | Solved at least once | Solved by at least two | Never solved |
|---|---:|---:|---:|---:|
| Database | 6 | 11/12 | 11/12 | 1/12 |
| Code | 6 | 18/20 | 17/20 | 2/20 |
| Formal Proof v2 | 6 | 41/50 | 33/50 | 9/50 |
| Structured Data | 6 | 38/40 | 31/40 | 2/40 |
| **Total** | **Domain-specific** | **108/122 (88.5%)** | **92/122** | **14/122** |

The Formal report's distribution gives **33/50** solved by at least two
policies: 41 solved by at least one minus eight solved by exactly one. The
run files confirm it. Five Formal packets are solved by all six policies;
eight by only one, and nine by none. A successful run demonstrates that
*some observed router and executor combination* can solve a task within
the current budget. It does not establish that a standalone backbone can.
The 14 unsolved packets cannot be attributed to insufficient model capacity
alone: routing, executor generation, tools, budget and stochasticity also
affect outcomes. Formal's 82% union coverage and 18% unresolved tail show
a substantial solvable core with room to distinguish routing strategies.

## Public and evaluator-only boundaries

Router and executor input consists of the task, current public artifacts,
role cards, prior observable consequences, and remaining budget. The public
dataset includes sanitized packet `public/` trees and safe provenance fixtures,
compact trajectories and analysis tables. New Formal v2 `private/` references,
raw provider outputs and credentials are withheld. Outcome tables and Track A
labels must not be fed into the router. Historical revisions remain available
in the Hub's version history.

## Reproduce and inspect

Load `track_b_tasks`, `track_b_agents`, `track_b_trajectories`,
`track_b_results`, `track_b_provenance` and `benchmark_results` from the
dataset's `full` split. The selected JEV run provides one reference trajectory
per packet. The Explorer shows the compact actions and outcomes in a browser;
it does not execute a router. Record the exact dataset revision, Formal v2
source freeze `formal_v2_v4_20261129`, executor bindings, budget and checker
when reporting a result. The [standalone code repository](https://github.com/BuiThiThanhTrang/RoleRouteBench)
contains the published benchmark code, but its earlier revision predates the
new Formal v2 adapter; that runtime publication is a separate pending step.

## Contribute another router

Run a different router against the same packet, role pool, executor bindings,
adapter, budget and evaluator. Share per-packet outcomes and traces with
the dataset/code revision and infrastructure failures. The full cohort is
public, so report exposure and do not claim a hidden test result.

RoleRouteBench is maintained by Trang Bui, creator of the dataset and current
four-domain release. Tran Ngoc Cam Nguyen is the planned domain lead for
Multi-hop Knowledge and Document/Media.
