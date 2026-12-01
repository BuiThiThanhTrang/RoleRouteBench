"""Recompute per-domain task coverage from the frozen matched run reports.

Use the same primary endpoint as the published benchmark_results table:
P+E for database/code, audited answer for structured, and terminal workflow
success for Formal v2. Formal proof audits are also reported separately.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd


PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT.parent / "puppeteer"
DATA = PROJECT / "hf_release" / "RoleRouteBench-4.2.0-rc1-final" / "data"
DOMAIN_SOURCES = {
    "database_migration_integrity": ("database", 12),
    "code_debugging": ("code_debugging", 20),
}
FORMAL_RUNS = {
    "jev": "formal_v2_candidate_v4_jev_full50_20261129",
    "drex": "formal_v2_candidate_v4_drex_full50_20261129",
    "pplx": "formal_v2_candidate_v4_pplx_full50_20261129",
    "sol": "formal_v2_candidate_v4_sol_full50_20261129",
    "fixed": "formal_v2_candidate_v4_predefined_full50_20261129",
    "gpt_oss_20b": "formal_v2_candidate_v4_gpt_oss_20b_full50_20261201",
}


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def run_episodes(path: Path, *, allow_unselected_failures: bool = False) -> dict[str, dict]:
    report = read(path / "evaluation_report.json")
    if report["infrastructure_affected_episodes"] and not allow_unselected_failures:
        raise ValueError(f"Infrastructure failures in {path}")
    episodes = {str(e["packet_id"]): e for e in report["episodes"]}
    if len(episodes) != len(report["episodes"]):
        raise ValueError(f"Duplicate packet ID in {path}")
    return episodes


def collect() -> dict[str, dict[str, dict[str, bool]]]:
    outcomes: dict[str, dict[str, dict[str, bool]]] = defaultdict(lambda: defaultdict(dict))
    for domain, (folder, expected) in DOMAIN_SOURCES.items():
        manifest = read(SOURCE / "runs" / folder / "collection_manifest.json")
        for run in manifest["runs"]:
            method = run["method"]
            run_path = SOURCE / Path(run.get("new_path", f"{manifest['run_root']}/{run['run_id']}"))
            episodes = run_episodes(run_path, allow_unselected_failures=True)
            selected = run.get("selected_packets") or sorted(episodes)
            for packet in selected:
                e = episodes[str(packet)]
                if e["infrastructure_failure"]:
                    raise ValueError(f"Selected infrastructure failure: {run_path}/{packet}")
                if str(packet) in outcomes[domain][method]:
                    raise ValueError(f"Duplicate selection: {domain}/{method}/{packet}")
                outcomes[domain][method][str(packet)] = (
                    e["passed"] is True or e["end_task_audit"]["passed"] is True
                )

    report = read(SOURCE / "report" / "structured40_final_results.json")
    for e in report["Episodes"]:
        method = "fixed" if e["method"] == "predefined" else e["method"]
        outcomes["structured_data_processing"][method][str(e["packet_id"])] = (
            e["end_task_pass"] is True
        )

    for method, run in FORMAL_RUNS.items():
        for packet, e in run_episodes(SOURCE / "runs" / run).items():
            outcomes["formal_proof"][method][packet] = e["passed"] is True
    return outcomes


def summarize(outcomes: dict) -> dict:
    tasks = pd.read_parquet(DATA / "track_b_tasks" / "full.parquet")
    published = pd.read_parquet(DATA / "benchmark_results" / "full.parquet")
    domain_counts = {}
    for domain, group in tasks.groupby("domain"):
        packet_ids = set(group.packet_id.astype(str))
        methods = outcomes[domain]
        for method, values in methods.items():
            if set(values) != packet_ids:
                raise ValueError(f"Packet mismatch: {domain}/{method}")
            row = published[(published.domain == domain) & (published.method == method)]
            if len(row) != 1 or int(row.iloc[0].primary_pass) != sum(values.values()):
                raise ValueError(f"Score mismatch: {domain}/{method}")
        solved_by = {p: sum(bool(v[p]) for v in methods.values()) for p in packet_ids}
        freq = Counter(solved_by.values())
        domain_counts[domain] = {
            "tasks": len(packet_ids), "methods": sorted(methods),
            "solved_at_least_once": sum(k > 0 for k in solved_by.values()),
            "solved_at_least_twice": sum(k >= 2 for k in solved_by.values()),
            "never_solved": freq[0], "distribution": dict(sorted(freq.items())),
            "unresolved_packet_ids": sorted(p for p, n in solved_by.items() if n == 0),
        }
    formal_audit = {}
    for method, run in FORMAL_RUNS.items():
        formal_audit[method] = {
            p for p, e in run_episodes(SOURCE / "runs" / run).items()
            if e["end_task_audit"]["passed"] is True
        }
    formal_audit_union = set().union(*formal_audit.values())
    return {
        "dataset_revision": "2145ad7a694ffeaf7f73026beedddefdb6be6e17",
        "endpoint_policy": "Published benchmark_results.primary_metric per domain",
        "domains": domain_counts,
        "total_tasks": len(tasks),
        "total_solved_at_least_once": sum(d["solved_at_least_once"] for d in domain_counts.values()),
        "formal_independent_audit_union": len(formal_audit_union),
        "formal_audit_never_solved": sorted(set(outcomes["formal_proof"]["jev"]) - formal_audit_union),
    }


if __name__ == "__main__":
    print(json.dumps(summarize(collect()), indent=2, ensure_ascii=False))
