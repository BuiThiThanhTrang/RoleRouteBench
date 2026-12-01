"""Refresh the existing static Explorer from the verified Formal v2 dataset candidate."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import pandas as pd


PROJECT = Path(__file__).resolve().parents[1]
DATASET = PROJECT / "hf_release" / "RoleRouteBench-4.2.0-rc1-final"
LABELS = {
    "database_migration_integrity": "Database migration & integrity",
    "code_debugging": "Code debugging",
    "formal_proof": "Formal Proof v2",
    "structured_data_processing": "Structured data / Table QA",
}


def load(name: str) -> pd.DataFrame:
    return pd.read_parquet(DATASET / "data" / name / "full.parquet")


def json_column(value: str) -> object:
    return json.loads(value)


def require_replace(text: str, before: str, after: str) -> str:
    if before not in text:
        raise ValueError(f"Expected Space content missing: {before}")
    return text.replace(before, after)


def build(source: Path, output: Path, revision: str) -> None:
    if output.exists():
        raise FileExistsError(output)
    for name in ("README.md", "index.html", "styles.css", "app.js", "benchmark.json"):
        if not (source / name).is_file():
            raise FileNotFoundError(source / name)
    if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
        raise ValueError("Provide the immutable 40-character dataset commit SHA")
    output.mkdir(parents=True)
    for name in ("styles.css", "app.js"):
        shutil.copy2(source / name, output / name)
    tasks, trajectories, results, runs, agents = (
        load(name) for name in ("track_b_tasks", "track_b_trajectories",
                                "track_b_results", "track_b_runs", "track_b_agents")
    )
    if len(tasks) != 122 or len(trajectories) != 122 or len(results) != 122:
        raise ValueError("Dataset candidate is not the verified 122-task release")
    trace = {(r.domain, r.packet_id): r for r in trajectories.itertuples()}
    outcome = {(r.domain, r.packet_id): r for r in results.itertuples()}
    packet_rows = []
    for task in tasks.itertuples():
        key = (task.domain, task.packet_id)
        trajectory = trace[key]
        result = outcome[key]
        events = {e["decision_id"]: e for e in json_column(trajectory.event_sequence_json)
                  if e.get("decision_id") and e.get("kind") == "role_execution"}
        steps = []
        for i, decision in enumerate(json_column(trajectory.decision_sequence_json), 1):
            event = events.get(decision["decision_id"], {})
            probabilities = decision.get("probabilities") or {}
            choices = sorted(probabilities.items(), key=lambda p: p[1], reverse=True)[:3]
            steps.append({
                "index": i, "decision_id": decision["decision_id"],
                "role": decision["agent_id"], "budget_before": decision["budget_before"],
                "confidence": decision.get("confidence"),
                "dispatch_status": decision.get("dispatch_status"),
                "event_status": event.get("status", "not_executed"),
                "semantic_delta": event.get("semantic_delta", "not_executed"),
                "state_before": event.get("state_before_hash"),
                "state_after": event.get("state_after_hash"),
                "top_choices": [{"role": role, "probability": probability}
                                for role, probability in choices],
            })
        packet_rows.append({
            "packet_id": task.packet_id, "domain": task.domain,
            "domain_label": LABELS[task.domain], "task": task.task,
            "source_type": task.source_type, "license": task.license,
            "packet_review_status": task.packet_review_status,
            "execution_readiness": task.execution_readiness,
            "run_id": trajectory.run_id, "router_model": trajectory.router_model,
            "executor_model": trajectory.executor_model,
            "max_calls": int(trajectory.max_calls),
            "trajectory_passed": bool(result.trajectory_passed),
            "independent_end_task_passed": bool(result.independent_end_task_passed),
            "terminal_reason": result.terminal_reason,
            "router_stop_selected": bool(result.router_stop_selected),
            "primary_routing_decisions": int(result.primary_routing_decisions or 0),
            "raw_routing_decisions": int(result.router_decision_count or 0),
            "suppressed_by_budget": int(result.suppressed_by_budget or 0),
            "steps": steps,
        })
    run_rows = []
    for r in runs.itertuples():
        run_rows.append({
            "domain": r.domain, "domain_label": LABELS[r.domain],
            "packet_count": int(r.packet_count),
            "trajectory_passed": int(r.trajectory_passed),
            "independent_end_task_passed": int(r.independent_end_task_passed),
            "primary_routing_decisions": int(r.primary_routing_decisions),
            "raw_routing_decisions": int(r.router_decisions),
            "suppressed_by_budget": int(r.suppressed_by_budget),
        })
    role_cards = {}
    for r in agents.itertuples():
        role_cards.setdefault(r.domain, []).append({
            "role": r.role_name, "goal": r.role_goal,
            "use_when": json_column(r.use_when_json),
            "avoid_when": json_column(r.avoid_when_json),
        })
    data = {
        "metadata": {"name": "RoleRouteBench", "version": "4.2.0-rc.1",
                     "doi": "10.57967/hf/11430", "dataset_revision": revision,
                     "dataset_url": "https://huggingface.co/datasets/TrangBui/RoleRouteBench",
                     "router": "typesafe/jev-1.13", "packet_count": 122,
                     "domain_count": 4},
        "runs": run_rows, "role_cards": role_cards, "packets": packet_rows,
    }
    (output / "benchmark.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8", newline="\n",
    )
    html = (source / "index.html").read_text(encoding="utf-8")
    html = require_replace(html, "with 82 live trajectories across four domains",
                           "with 122 live reference trajectories across four domains")
    html = require_replace(html, '"version": "4.0.0-beta.2"',
                           '"version": "4.2.0-rc.1"')
    html = require_replace(html, '"alternateName": "RoutingBench V4-beta"',
                           '"alternateName": "RoleRouteBench 4.2.0-rc.1"')
    html = require_replace(html, "<strong>82</strong><span>live trajectories</span>",
                           "<strong>122</strong><span>live trajectories</span>")
    html = require_replace(html, "<strong>568</strong><span>primary decisions</span>",
                           f"<strong>{int(runs.primary_routing_decisions.sum())}</strong><span>primary decisions</span>")
    html = require_replace(html, "<strong>33</strong><span>specialized roles</span>",
                           f"<strong>{len(agents)}</strong><span>specialized roles</span>")
    html = require_replace(html, "Version 4.0.0-beta.2", "Version 4.2.0-rc.1")
    html = require_replace(html, "https://github.com/BuiThiThanhTrang/RACO_MAS",
                           "https://github.com/BuiThiThanhTrang/RoleRouteBench")
    html = require_replace(html, "/issues/new?template=router-result.yml", "/issues/new")
    html = require_replace(html, "/blob/main/puppeteer/CONTRIBUTING_ROUTER_RESULTS.md",
                           "/blob/main/README.md")
    html = require_replace(html, "Read the protocol", "Read the code README")
    html = require_replace(html,
        '<a href="https://huggingface.co/datasets/TrangBui/RoleRouteBench">Dataset</a><a href="https://github.com/BuiThiThanhTrang/RoleRouteBench">Code</a>',
        '<a href="https://huggingface.co/datasets/TrangBui/RoleRouteBench">Dataset</a><a href="https://huggingface.co/blog/TrangBui/roleroutebench">Article</a><a href="https://github.com/BuiThiThanhTrang/RoleRouteBench">Code</a>')
    html = require_replace(html, "Gold patches and proofs", "Evaluator-only gold artifacts")
    html = require_replace(html, "Answer workbooks and oracles", "Trusted answer and checker state")
    html = require_replace(html,
        "the artifacts remain downloadable for transparent reproduction.",
        "the public candidate withholds packet private directories.")
    html = require_replace(html, "JEV is the reference system. Submit reproducible results from another decision model under the frozen environment",
                           "JEV supplies the public reference trajectories. Report alternative routers against the same domain packet, executor, budget, and checker")
    (output / "index.html").write_text(html, encoding="utf-8", newline="\n")
    readme = (source / "README.md").read_text(encoding="utf-8")
    readme += ("\n## Current dataset revision\n\n"
               f"Explorer data is generated from RoleRouteBench `4.2.0-rc.1` at "
               f"dataset revision `{revision}`. The Formal Proof v2 cohort has "
               "50 packets under the nine-role coordination contract.\n")
    (output / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    print(json.dumps({"space_candidate": str(output), "packets": len(packet_rows),
                      "runs": len(run_rows), "roles": len(agents),
                      "dataset_revision": revision}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dataset-revision", required=True)
    args = parser.parse_args()
    build(args.source, args.output, args.dataset_revision)


if __name__ == "__main__":
    main()
