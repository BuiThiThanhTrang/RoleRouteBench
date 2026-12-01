"""Prepare a public-safe Formal Proof v2 update from the published 4.1 candidate.

The previous candidate supplies the unchanged Track A and the three unchanged
Track B domains. This script replaces only Formal Proof packet and table rows.
It never copies a packet's private directory or unabridged model responses.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import pandas as pd

from scripts import prepare_roleroutebench_hf_4_1_rc1 as previous


PROJECT = Path(__file__).resolve().parents[1]
BASE = PROJECT / "hf_release" / "RoleRouteBench-4.1.0-rc1-upload"
SOURCE = PROJECT.parent / "puppeteer"
PACKETS = SOURCE / "data" / "RoutingBench" / "formal_v2_release_candidates_50_v4_20261129" / "packs" / "formal_proof_v2"
RUN_IDS = {
    "jev": "formal_v2_candidate_v4_jev_full50_20261129",
    "drex": "formal_v2_candidate_v4_drex_full50_20261129",
    "pplx": "formal_v2_candidate_v4_pplx_full50_20261129",
    "sol": "formal_v2_candidate_v4_sol_full50_20261129",
    "fixed": "formal_v2_candidate_v4_predefined_full50_20261129",
    "gpt_oss_20b": "formal_v2_candidate_v4_gpt_oss_20b_full50_20261201",
}
VERSION = "4.2.0-rc.1"
TABLES = (
    "track_b_tasks", "track_b_agents", "track_b_trajectories",
    "track_b_results", "track_b_runs", "track_b_provenance", "benchmark_results",
)


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def put(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def table(root: Path, name: str) -> pd.DataFrame:
    return pd.read_parquet(root / "data" / name / "full.parquet")


def replace_table(root: Path, name: str, old: pd.DataFrame, rows: list[dict]) -> None:
    additional = pd.DataFrame(rows)
    if set(additional.columns) != set(old.columns):
        raise ValueError(f"{name}: schema drift: {set(additional.columns) ^ set(old.columns)}")
    combined = pd.concat([old, additional[old.columns]], ignore_index=True)
    combined.to_parquet(root / "data" / name / "full.parquet", index=False)


def checked_runs() -> dict[str, Path]:
    packet_ids = {p.name for p in PACKETS.iterdir() if (p / "manifest.json").is_file()}
    if len(packet_ids) != 50:
        raise ValueError(f"Formal v2 bank has {len(packet_ids)} packets instead of 50")
    runs = {method: SOURCE / "runs" / run_id for method, run_id in RUN_IDS.items()}
    for method, path in runs.items():
        summary, evaluation, validation = (
            read(path / "summary.json"), read(path / "evaluation_report.json"),
            read(path / "execution_validation_report.json"),
        )
        for name, report in (("summary", summary), ("evaluation", evaluation)):
            ids = {str(e["packet_id"]) for e in report["episodes"]}
            if len(report["episodes"]) != 50 or ids != packet_ids:
                raise ValueError(f"{method}: incomplete or duplicate {name} episodes")
        if not validation["valid"] or evaluation["infrastructure_affected_episodes"]:
            raise ValueError(f"{method}: invalid validation or infrastructure failures")
    return runs


def formal_rows(output: Path, runs: dict[str, Path]) -> tuple[dict[str, list[dict]], list[dict]]:
    rows: dict[str, list[dict]] = {name: [] for name in TABLES}
    reference = runs["jev"]
    config = read(reference / "resolved_config.json")
    evaluation = previous.evaluation_by_packet(reference)
    roles = read(reference / "role_cards.json")
    for card in roles:
        rows["track_b_agents"].append({
            "domain": "formal_proof", "agent_id": card["agent_id"],
            "role_name": card.get("role_name") or card["agent_id"],
            "role_goal": card.get("role_goal", ""),
            "semantic_family": card.get("semantic_family"),
            "tools_json": previous.jdump(card.get("tools", [])),
            "use_when_json": previous.jdump(card.get("use_when", [])),
            "avoid_when_json": previous.jdump(card.get("avoid_when", [])),
            "supported_inputs_json": previous.jdump(card.get("supported_inputs", [])),
            "expected_outputs_json": previous.jdump(card.get("expected_outputs", [])),
        })
    models = sorted({
        binding["model"] for binding in config["executor"]["role_bindings"].values()
        if "model" in binding
    })
    for source in sorted(PACKETS.iterdir()):
        if not (source / "manifest.json").is_file():
            continue
        packet_id = source.name
        manifest = read(source / "manifest.json")
        destination = output / "track_b_packets" / "formal_proof" / packet_id
        previous.copy_public_packet(source, destination, manifest)
        if (destination / "private").exists():
            raise ValueError(f"private packet leaked: {packet_id}")
        provenance = read(source / "fixtures" / "upstream_provenance.json")
        rows["track_b_tasks"].append({
            "packet_id": packet_id, "domain": "formal_proof",
            "task": previous.task_text(source, manifest), "adapter_id": manifest["adapter_id"],
            "source_type": manifest["source_type"], "license": manifest["license"],
            "human_review_status": manifest["human_review_status"],
            "packet_review_status": manifest["packet_review_status"],
            "execution_readiness": manifest["execution_readiness"],
            "public_packet_path": f"track_b_packets/formal_proof/{packet_id}/public",
            "evaluator_packet_path": None,
            "public_manifest_json": previous.jdump(previous.public_manifest(manifest)),
            "split": "full",
        })
        rows["track_b_provenance"].append({
            "packet_id": packet_id, "domain": "formal_proof",
            "source_type": manifest["source_type"],
            "source_repository": provenance["source"],
            "source_revision": provenance["source_revision"],
            "source_split": None, "source_record_id": provenance["record_ids"][0],
            "license": manifest["license"],
            "generator_version": manifest["generator_version"],
            "manifest_sha256": previous.sha256(source / "manifest.json"), "split": "full",
        })
        episode = reference / "episodes" / packet_id
        result = read(episode / "result.json")
        assessed = evaluation[packet_id]
        rows["track_b_trajectories"].append({
            "packet_id": packet_id, "domain": "formal_proof", "run_id": reference.name,
            "router_model": config["router"]["model"],
            "executor_model": "heterogeneous role bindings; see track_b_runs",
            "max_calls": config["max_calls"], "seed": config["seed"],
            "decision_sequence_json": previous.jdump(previous.compact_decisions(episode / "decisions.jsonl")),
            "event_sequence_json": previous.jdump(previous.compact_events(episode / "trajectory.jsonl")),
            "raw_outputs_included": False, "split": "full",
        })
        rows["track_b_results"].append({
            "packet_id": packet_id, "domain": "formal_proof", "run_id": reference.name,
            "trajectory_passed": bool(assessed["passed"]),
            "independent_end_task_passed": assessed["end_task_audit"]["passed"],
            "terminal_contract_passed": bool(result["terminal_contract_passed"]),
            "terminal_reason": result["terminal_reason"],
            "router_stop_selected": bool(result["router_stop_selected"]),
            "primary_routing_decisions": result["primary_routing_decisions"],
            "router_decision_count": result["router_decision_count"],
            "suppressed_by_budget": result["suppressed_by_budget"],
            "dispatched": result["dispatched"], "executor_calls": result["executor_calls"],
            "metrics_json": previous.jdump(assessed["metrics"]), "split": "full",
        })
    formal_results = rows["track_b_results"]
    rows["track_b_runs"].append({
        "domain": "formal_proof", "packet_count": 50,
        "router_model": config["router"]["model"],
        "executor_models_json": previous.jdump(models),
        "run_ids_json": previous.jdump([reference.name]),
        "trajectory_passed": sum(r["trajectory_passed"] for r in formal_results),
        "independent_end_task_passed": sum(r["independent_end_task_passed"] is True for r in formal_results),
        "primary_routing_decisions": sum(r["primary_routing_decisions"] or 0 for r in formal_results),
        "router_decisions": sum(r["router_decision_count"] or 0 for r in formal_results),
        "suppressed_by_budget": sum(r["suppressed_by_budget"] or 0 for r in formal_results),
        "packet_human_review_status": "runtime_verified; human_packet_review_pending",
        "state_label_review_status": "pending",
        "metric_notes": "workflow success with terminal contract; independent proof audit shown separately",
        "split": "full",
    })
    for method, run_path in runs.items():
        report = read(run_path / "evaluation_report.json")
        rows["benchmark_results"].append({
            "method": method, "domain": "formal_proof", "packet_count": 50,
            "primary_metric": "workflow success with terminal contract; independent proof audit separate",
            "primary_pass": report["passed"], "primary_accuracy": report["passed"] / 50,
            "workflow_pass": report["passed"],
            "end_task_pass": report["end_task_passed"],
            "end_task_unavailable": report["end_task_unavailable"],
            "stop_f1": None, "recovery_success": None, "recovery_opportunities": None,
            "source_report": f"runs/{run_path.name}/evaluation_report.json",
            "coverage_status": "matched" if method != "gpt_oss_20b" else "formal_only",
            "split": "full",
        })
    return rows, roles


def update_tables(output: Path, formal: dict[str, list[dict]]) -> dict[str, pd.DataFrame]:
    updated: dict[str, pd.DataFrame] = {}
    for name in TABLES:
        current = table(output, name)
        if name == "benchmark_results":
            current = current[~current.domain.isin(["formal_proof", "all_primary_endpoints"])]
        else:
            current = current[current.domain != "formal_proof"]
        replace_table(output, name, current, formal[name])
        updated[name] = table(output, name)
    results = updated["benchmark_results"]
    aggregates = []
    for method in ("jev", "sol", "drex", "pplx", "fixed"):
        subset = results[(results.method == method) & (results.domain != "all_primary_endpoints")]
        if len(subset) != 4 or int(subset.packet_count.sum()) != 122:
            raise ValueError(f"{method}: incomplete four-domain 122-task comparison")
        passed = int(subset.primary_pass.sum())
        aggregates.append({
            "method": method, "domain": "all_primary_endpoints", "packet_count": 122,
            "primary_metric": "heterogeneous aggregate of each domain's declared primary endpoint",
            "primary_pass": passed, "primary_accuracy": passed / 122,
            "workflow_pass": None, "end_task_pass": None,
            "end_task_unavailable": int(subset.end_task_unavailable.sum()),
            "stop_f1": None, "recovery_success": None, "recovery_opportunities": None,
            "source_report": "derived from the four domain rows in this table",
            "coverage_status": "matched_122; heterogeneous_endpoint", "split": "full",
        })
    replace_table(output, "benchmark_results", results, aggregates)
    updated["benchmark_results"] = table(output, "benchmark_results")
    return updated


def documentation(output: Path, tables: dict[str, pd.DataFrame]) -> None:
    original = (BASE / "README.md").read_text(encoding="utf-8")
    front_matter = original.split("---", 2)[1]
    body = (PROJECT / "docs" / "templates" / "hf_roleroutebench_4_2_0_rc1_BODY.md").read_text(encoding="utf-8")
    labels = {
        "database_migration_integrity": "Database migration and integrity",
        "code_debugging": "Code debugging",
        "formal_proof": "Formal Proof v2",
        "structured_data_processing": "Structured data / Table QA",
    }
    role_sections = []
    for domain, label in labels.items():
        role_sections.extend([f"### {label} — {len(tables['track_b_agents'][tables['track_b_agents'].domain == domain])} roles",
                              "", "| Role | Contract boundary |", "|---|---|"])
        for row in tables["track_b_agents"][tables["track_b_agents"].domain == domain].itertuples():
            goal = str(row.role_goal).replace("|", "\\|").replace("\n", " ")
            role_sections.append(f"| {row.role_name} | {goal} |")
        role_sections.append("")
    body = body.replace("{{AGENT_POOLS}}", "\n".join(role_sections))
    results = tables["benchmark_results"]
    domains = list(labels)
    methods = [
        ("SOL", "sol"), ("DREX 9B", "drex"), ("JEV", "jev"),
        ("PPLX Decider Flash", "pplx"), ("Fixed workflow", "fixed"),
        ("Single agent", "single_agent"), ("GPT-OSS-20B router (Formal only)", "gpt_oss_20b"),
    ]
    lines = [
        "| Method | Database / 12 | Code / 20 | Formal v2 / 50 | Structured / 40 | Aggregate / 122 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for label, method in methods:
        cells = []
        for domain in domains + ["all_primary_endpoints"]:
            found = results[(results.method == method) & (results.domain == domain)]
            if len(found) > 1:
                raise ValueError(f"duplicate benchmark result: {method}/{domain}")
            cells.append(str(int(found.iloc[0].primary_pass)) if len(found) else "")
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    body = body.replace("{{RESULT_TABLE}}", "\n".join(lines))
    body = body.replace("{{PAPER_AND_SPACE}}", (
        "- [Research release article](https://huggingface.co/blog/TrangBui/roleroutebench) "
        "explains the benchmark design and the current four-domain release.\n"
        "- [RoleRouteBench Explorer](https://huggingface.co/spaces/TrangBui/RoleRouteBench-Explorer) "
        "displays the reference trajectories and domain-level outcomes.\n"
    ))
    if "{{" in body or "}}" in body:
        raise ValueError("Unresolved README template marker")
    (output / "README.md").write_text("---" + front_matter + "---\n\n" + body,
                                      encoding="utf-8", newline="\n")
    (output / "RELEASE_NOTES.md").write_text(
        "# RoleRouteBench 4.2.0-rc.1 release notes\n\n"
        "Formal Proof v2 replaces Formal40 with 50 project-authored three-obligation "
        "Lean packets and a nine-role heterogeneous executor environment (16 calls). "
        "The three other Track B domains retain their prior public packets and results. "
        "The legacy LLM-simulated Track A is byte-identical to beta.2; empirical "
        "Track A V1 remains unreleased and V2 awaits a verified results table.\n\n"
        "Formal v2 full-50 workflow passes: PPLX 30, SOL 27, DREX 24, JEV 22, "
        "GPT-OSS-20B router 21, fixed workflow 15. Independent proof audits are "
        "shown separately. JEV is the single selected reference trajectory for "
        "each new packet. All six full runs validate without infrastructure-affected "
        "episodes. Human packet review is pending.\n\n"
        "Only public packet and fixture material is included. The internal "
        "freeze archive contains evaluator-only references and is not uploaded. "
        "The new Formal v2 adapter is not present in the older standalone code "
        "commit; use the recorded freeze identity for source provenance.\n",
        encoding="utf-8", newline="\n",
    )
    (output / "PUBLICATION_CHECKLIST.md").write_text(
        "# Publication checks\n\n"
        "- [x] 50 Formal v2 packets with successful reference compiles.\n"
        "- [x] Six matched full-50 runs validate; no infrastructure-affected episodes.\n"
        "- [x] Track A byte-identical to previous public release.\n"
        "- [x] Three other Track B packet trees and tables preserved.\n"
        "- [x] No packet private directories or raw model responses.\n"
        "- [ ] Human packet review of Formal v2 and Structured40.\n"
        "- [ ] Publish the Formal v2 runtime in the standalone code repository.\n"
        "- [ ] Review exact TableBench upstream revision/license notice.\n",
        encoding="utf-8", newline="\n",
    )
    (output / "VERSION").write_text(VERSION + "\n", encoding="utf-8", newline="\n")
    put(output / "metadata.json", {
        "name": "RoleRouteBench", "version": VERSION,
        "date_released": "2026-12-01", "doi": "10.57967/hf/11430",
        "canonical_url": "https://huggingface.co/datasets/TrangBui/RoleRouteBench",
        "code_repository": "https://github.com/BuiThiThanhTrang/RoleRouteBench",
        "article": "https://huggingface.co/blog/TrangBui/roleroutebench",
        "space": "https://huggingface.co/spaces/TrangBui/RoleRouteBench-Explorer",
        "release_stage": "release_candidate", "public_research_preview": True,
        "sealed_test": False,
        "authorship": {
            "current_release_authors": [{"name": "Trang Bui", "orcid": None}],
            "planned_future_contributors": [{
                "name": "Tran Ngoc Cam Nguyen", "orcid": None,
                "planned_domains": ["multi_hop_knowledge", "document_media"],
                "included_in_current_release": False,
            }],
        },
        "tracks": {
            "A": {"status": "legacy_synthetic_unchanged_from_4.0.0-beta.2",
                  "state_origin": "llm_generated_simulation",
                  "empirical_v1": "unreleased", "empirical_v2": "pending_results_verification"},
            "B": {"status": "updated_live_trajectories", "split": "full",
                  "packet_count": 122,
                  "domains": {"database_migration_integrity": 12,
                              "code_debugging": 20, "formal_proof": 50,
                              "structured_data_processing": 40},
                  "formal_contract": "formal.coordination.v2",
                  "formal_freeze": "formal_v2_v4_20261129",
                  "packet_human_review": {
                      "database_migration_integrity": "inherited_packet_review",
                      "code_debugging": "inherited_packet_review",
                      "formal_proof": "pending",
                      "structured_data_processing": "pending",
                  }},
            "C": {"status": "not_included"},
        },
        "private_evaluator_artifacts_published_in_this_candidate": False,
        "formal_v2_code_repository_update": "pending",
    })
    (output / "CITATION.cff").write_text(
        "cff-version: 1.2.0\n"
        "message: If you use this dataset, please cite this dataset release.\n"
        "title: 'RoleRouteBench: A Reproducible Multi-Domain Environment for Evaluating Dynamic Multi-Agent Routing'\n"
        "type: dataset\nversion: 4.2.0-rc.1\ndoi: 10.57967/hf/11430\n"
        "authors:\n  - family-names: Bui\n    given-names: Trang\n"
        "date-released: 2026-12-01\n"
        "repository-code: https://github.com/BuiThiThanhTrang/RoleRouteBench\n"
        "url: https://huggingface.co/datasets/TrangBui/RoleRouteBench\n"
        "abstract: >-\n  RoleRouteBench 4.2.0-rc.1 provides 122 live reference "
        "trajectories in four domains, including 50 Formal Proof v2 coordination "
        "packets, with compact routing traces and per-domain outcomes.\n",
        encoding="utf-8", newline="\n",
    )
    (output / "AUTHORS.md").write_text(
        "# Authors and contributors\n\n"
        "- **Trang Bui** — dataset creator, benchmark and environment designer, "
        "release maintainer, and author of the current four-domain release.\n"
        "- **Tran Ngoc Cam Nguyen** — planned domain lead for Multi-hop "
        "Knowledge and Document/Media. Those domains are not included here.\n\n"
        "The current DOI and release are attributed to Trang Bui. Planned "
        "work is not retroactively attributed to this revision.\n",
        encoding="utf-8", newline="\n",
    )
    (output / "CHANGELOG.md").write_text(
        "# Changelog\n\n## 4.2.0-rc.1 (2026-12-01)\n\n"
        "- Replace Formal40 with Formal Proof v2: 50 three-obligation packets, "
        "nine roles, heterogeneous executors and a 16-call budget.\n"
        "- Publish six full-50 Formal method results and update the five "
        "four-domain aggregate rows to 122 tasks.\n"
        "- Preserve the historical synthetic Track A and three other current "
        "Track B domains.\n"
        "- Link the release article and Explorer Space; record pending human "
        "review and standalone Formal v2 runtime publication.\n\n"
        "## 4.1.0-rc.1 (2026-11-24)\n\n"
        "- Updated Track B to 112 tasks with Formal40 and Structured40, "
        "keeping the historical synthetic Track A.\n\n"
        "## 4.0.0-beta.2 (2026-11-03)\n\n"
        "- Published 82 live reference trajectories in four domains.\n",
        encoding="utf-8", newline="\n",
    )


def manifests(output: Path, tables: dict[str, pd.DataFrame], runs: dict[str, Path]) -> None:
    payload = sorted(p for p in output.rglob("*") if p.is_file()
                     and p.name not in {"release_manifest.json", "checksums.sha256"})
    files = [{"path": p.relative_to(output).as_posix(), "bytes": p.stat().st_size,
              "sha256": previous.sha256(p)} for p in payload]
    put(output / "release_manifest.json", {
        "schema_version": "roleroutebench.release_candidate.v1", "release": VERSION,
        "status": "HUB_RELEASE_CANDIDATE", "base_release": "4.1.0-rc.1",
        "formal_v2_freeze": "formal_v2_v4_20261129",
        "formal_v2_freeze_sha256": "1032be4538ebdb52a0a734b24ed5e12c3c6bcb21ea032f2cb6bb944bc10f030c",
        "formal_v2_reference_run_id": runs["jev"].name,
        "code_revision": "formal_v2_runtime_publication_pending",
        "dataset_revision": "assigned_by_hugging_face_commit",
        "track_a_provenance": previous.TRACK_A_PROVENANCE,
        "track_b_packet_count": len(tables["track_b_tasks"]),
        "private_evaluator_artifacts_published": False, "files": files,
    })
    (output / "checksums.sha256").write_text(
        "".join(f"{f['sha256']}  {f['path']}\n" for f in files), encoding="utf-8", newline="\n"
    )


def verify(output: Path) -> dict:
    counts = {name: len(table(output, name)) for name in TABLES}
    expected = {"track_b_tasks": 122, "track_b_agents": 32,
                "track_b_trajectories": 122, "track_b_results": 122,
                "track_b_runs": 4, "track_b_provenance": 122,
                "benchmark_results": 29}
    if counts != expected:
        raise ValueError(f"Unexpected release table counts: {counts}")
    tasks = table(output, "track_b_tasks")
    for name in ("track_b_trajectories", "track_b_results", "track_b_provenance"):
        frame = table(output, name)
        if set(zip(frame.domain, frame.packet_id)) != set(zip(tasks.domain, tasks.packet_id)):
            raise ValueError(f"{name}: packet coverage mismatch")
    if tasks.packet_id.duplicated().any():
        raise ValueError("Duplicate Track B packet IDs")
    private = list(output.glob("track_b_packets/*/*/private"))
    if private:
        raise ValueError(f"Published packet private directories: {private}")
    for config in previous.TRACK_A_CONFIGS:
        old = BASE / "data" / config
        new = output / "data" / config
        for source in old.rglob("*"):
            if source.is_file() and previous.sha256(source) != previous.sha256(new / source.relative_to(old)):
                raise ValueError(f"Track A changed: {source}")
    for name in ("database_migration_integrity", "code_debugging", "structured_data_processing"):
        old = BASE / "track_b_packets" / name
        new = output / "track_b_packets" / name
        for source in old.rglob("*"):
            if source.is_file() and previous.sha256(source) != previous.sha256(new / source.relative_to(old)):
                raise ValueError(f"Unaffected packet changed: {source}")
    report = read(output / "release_manifest.json")
    for item in report["files"]:
        file = output / item["path"]
        if not file.is_file() or previous.sha256(file) != item["sha256"]:
            raise ValueError(f"Manifest mismatch: {item['path']}")
    return {"valid": True, "counts": counts, "private_packet_directories": 0,
            "track_a_unchanged": True, "other_domain_packets_unchanged": True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    if not BASE.is_dir() or not PACKETS.is_dir():
        raise FileNotFoundError("Previous public candidate or new Formal v2 packet bank is missing")
    runs = checked_runs()
    shutil.copytree(BASE, output)
    old_packets = output / "track_b_packets" / "formal_proof"
    if len([p for p in old_packets.iterdir() if p.is_dir()]) != 40:
        raise ValueError("The copied release does not contain exactly 40 old Formal packets")
    shutil.rmtree(old_packets)
    formal, _roles = formal_rows(output, runs)
    tables = update_tables(output, formal)
    counts = {name: len(value) for name, value in tables.items()}
    domains = tables["track_b_tasks"].groupby("domain").size().to_dict()
    if domains != {"code_debugging": 20, "database_migration_integrity": 12,
                   "formal_proof": 50, "structured_data_processing": 40}:
        raise ValueError(f"Unexpected domain counts: {domains}")
    put(output / "track_b_split_manifest.json", {
        "schema_version": "roleroutebench.track_b_split.v2", "release": VERSION,
        "split": "full", "holdout": False, "packet_count": 122,
        "packets_by_domain": domains,
        "policy": "Transparent controlled-comparison cohort; not a sealed test set.",
    })
    report = read(output / "track_b_package_report.json")
    report.update({"release": VERSION, "counts": counts, "domain_packet_counts": domains})
    report["reference_run_ids"]["formal_proof"] = [runs["jev"].name]
    report["formal_v2_freeze"] = "formal_v2_v4_20261129"
    put(output / "track_b_package_report.json", report)
    documentation(output, tables)
    manifests(output, tables, runs)
    print(json.dumps({"candidate": str(output), "release": VERSION,
                      "counts": counts, "domains": domains, **verify(output)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
