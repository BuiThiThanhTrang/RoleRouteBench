# RoleRouteBench: Evaluating the Decisions Behind Multi-Agent Success

Multi-agent benchmarks usually ask whether the system solved a task. That
matters, but it does not isolate the quality of the decisions that selected
and sequenced specialist agents. RoleRouteBench evaluates dynamic role routing
in a reproducible tool environment: a router sees public state, selects a role
or `STOP`, observes the outcome, and decides again.

The current dataset candidate, `4.2.0-rc.1`, updates Formal Proof to a new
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

## Current results

The table uses each domain's declared primary endpoint. Database and Code use
public workflow pass or independently correct final state (`P + E`); Formal v2
uses terminal workflow success after proof checks; Structured Data uses the
trusted-gold end-task answer. Aggregates combine unlike endpoints and serve
only as coverage summaries.

| Method | Database / 12 | Code / 20 | Formal v2 / 50 | Structured / 40 | Total / 122 |
|---|---:|---:|---:|---:|---:|
| SOL | 10 | 15 | 27 | 27 | 79 |
| DREX 9B | 9 | 11 | 24 | 28 | 72 |
| JEV | 9 | 12 | 22 | 23 | 66 |
| PPLX Decider Flash | 8 | 14 | 30 | 20 | 72 |
| Fixed workflow | 7 | 14 | 15 | 29 | 65 |
| Single agent | 9 | 13 |  | 25 |  |
| GPT-OSS-20B router (Formal only) |  |  | 21 |  |  |

On Formal v2, independent final proof audit passes are PPLX 30/50, SOL
28/50, DREX 24/50, JEV 24/50, GPT-OSS-20B 22/50 and fixed workflow 15/50.
These are distinct from the workflow passes above. Every full-50 Formal run
passed its execution validation with zero infrastructure-affected episodes.
There is no matched single-agent Formal v2 run. Results are single runs on a
transparent cohort and do not establish statistical or causal superiority.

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
