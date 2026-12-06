"""Deterministic witness/visibility/negative checks; never invoke a model."""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
import yaml

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from routing_benchmark.v4.artifacts.manifest import load_manifest, validate_artifact_pack
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.execution.adapters.common import read_json, write_json
from routing_benchmark.v4.execution.adapters.table_qa import ROLE_TO_TOOL
from routing_benchmark.v4.execution.registry import live_adapter_for_manifest
from routing_benchmark.v4.execution.final_evaluation import audit_domain

ROOT = PROJECT / "data/RoutingBench/structured_reasoning_v2_pilot12_20261202"


def resolve_aliases(value, bindings):
    if isinstance(value, str) and value.startswith("$") and value[1:] in bindings:
        return bindings[value[1:]]
    if isinstance(value, dict):
        return {k: resolve_aliases(v, bindings) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_aliases(x, bindings) for x in value]
    return value


def execute_reference(adapter, env, path):
    bindings, events = {}, []
    for step in read_json(path)["steps"]:
        arguments = resolve_aliases(step["arguments"], bindings)
        result = adapter.execute_tool(env, step["tool"], arguments)
        if result.status not in ("success", "no_progress"):
            raise ValueError(f"{env.manifest.base_workflow_id}: {step['tool']}: {result.output}")
        if step.get("bind"):
            bindings[step["bind"]] = result.output["artifact_id"]
        events.append({"tool": step["tool"], "arguments": arguments, "result": result.to_dict()})
    return events


def check(root, checks):
    checks.mkdir(parents=True, exist_ok=False)
    configs = sorted((PROJECT / "config/shared_environment").glob("structured_reasoning_v2_*_qwen9b.yaml"))
    assert len(configs) == 6
    loaded = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in configs]
    common = ("packet_root", "output_root", "domain", "seed", "max_calls", "workers", "executor")
    assert all(all(c[k] == loaded[0][k] for k in common) for c in loaded)
    assert loaded[0]["max_calls"] == 12 and loaded[0]["executor"]["max_tool_calls"] == 3
    assert loaded[0]["executor"]["model"] == "qwen/qwen3.5-9b"
    for c in loaded:
        cards = read_json(PROJECT / c["role_cards"])
        ids = [r["agent_id"] for r in cards]
        if c["router"]["type"] == "single_agent":
            assert ids == [c["router"]["agent_id"]] and cards[0]["tool_access"] == "all_domain_tools"
        else:
            assert set(ids) == set(ROLE_TO_TOOL)
        if c["router"]["type"] == "predefined_workflow":
            assert len(c["router"]["sequence"]) <= 12
            assert set(c["router"]["sequence"]) <= set(ids)
    # Compare the legacy bank to hashes recorded by its original official run.
    legacy_hashes = read_json(PROJECT / "runs/structured_data/table_qa_jev_qwen9b_full40_b12/source_hashes.json")
    legacy_files = {name: digest for name, digest in legacy_hashes.items()
                    if name.replace("\\", "/").startswith("data/RoutingBench/structured_table_qa_v1_40/")}
    assert legacy_files
    assert all(sha256_file(PROJECT / name) == digest for name, digest in legacy_files.items())
    manifests = sorted((root / "packs/structured_data_processing").glob("*/manifest.json"))
    if len(manifests) != 12:
        raise ValueError("Expected the 12-packet pilot")
    reports = []
    config = {"packet_root": str(root), "domain": "structured_data_processing"}
    for path in manifests:
        assert validate_artifact_pack(path.parent)["valid"]
        manifest = load_manifest(path)
        adapter = live_adapter_for_manifest(manifest)
        folder = checks / manifest.base_workflow_id
        env = adapter.materialize(path, folder / "workspace")
        assert {x.relative_to(env.workspace_dir).as_posix() for x in env.workspace_dir.rglob("*") if x.is_file()} == {
            "state.json", "public/task.json", "public/tables.json", "public/documents.json", "public/execution_contract.json"}
        for role in ROLE_TO_TOOL:
            context = adapter.executor_context(env, role)
            encoded = json.dumps(context)
            assert not any(key in encoded for key in ('"reference_actions"', '"gold_inds"', '"answer_formulas"', '"requirement_tag"'))
            assert adapter.tool_spec(env, role)
        events = execute_reference(adapter, env, path.parent / "private/reference_actions.json")
        assert adapter.terminal_status(env)["terminal"]
        positive = audit_domain(folder, config, PROJECT)
        assert positive["status"] == "PASS", positive
        write_json(folder / "reference_events.json", events)
        write_json(folder / "positive_audit.json", positive)
        state = adapter._state(env)
        refs = [ref for ref, item in state["history"].items()
                if item["kind"] in ("calculation", "inspection", "headers", "selection") and adapter._fresh(state, ref)]
        wrong = adapter.execute_tool(env, "submit_answer", {
            "answer": [{"type": "text", "value": "__negative_candidate__"}], "evidence_ids": refs[-1:]})
        assert wrong.status == "success"
        assert not adapter.terminal_status(env)["terminal"]
        negative = audit_domain(folder, config, PROJECT)
        assert negative["status"] == "FAIL", negative
        write_json(folder / "negative_audit.json", negative)
        reports.append({"packet_id": manifest.base_workflow_id, "reference_tool_calls": len(events),
                        "manifest_valid": True, "public_only": True, "role_contexts_checked": 7,
                        "reference_kernel_equivalent": "typed tools and independent gold pass",
                        "positive_pass": True, "negative_rejected": True, "new_candidate_stales_verification": True})
        print("PASS", manifest.base_workflow_id, flush=True)
    # No historical run uses this new bank: finalize runtime readiness only.
    selection = read_json(root / "selection.json")
    for path in manifests:
        manifest = load_manifest(path)
        write_json(path, replace(manifest, execution_readiness="runtime_verified").to_dict())
        next(x for x in selection["packets"] if x["packet_id"] == manifest.base_workflow_id)["manifest_sha256"] = sha256_file(path)
    selection["readiness"] = "deterministic-ready"
    write_json(root / "selection.json", selection)
    source_paths = [
        PROJECT / "scripts/build_structured_reasoning_v2.py", Path(__file__).resolve(),
        PROJECT / "routing_benchmark/v4/execution/adapters/table_qa.py",
        PROJECT / "routing_benchmark/v4/execution/adapters/table_qa_v2.py",
        PROJECT / "routing_benchmark/v4/execution/registry.py",
        PROJECT / "routing_benchmark/v4/execution/final_evaluation.py",
        PROJECT / "scripts/evaluate_shared_environment.py",
        PROJECT / "routing_benchmark/v4/execution/shared_actor.py",
        PROJECT / "routing_benchmark/v4/execution/shared_runner.py",
        PROJECT / "tests/test_structured_reasoning_v2.py",
        PROJECT / "config/shared_environment/structured_reasoning_v2_roles.json",
        PROJECT / "config/shared_environment/structured_reasoning_v2_single_agent_role.json",
        *configs,
    ]
    report = {"passed": True, "stage": "deterministic-ready", "packets": reports,
              "hosted_model_calls": 0, "backbone_calibration": "pending_user_run",
              "human_review": "pending", "routing_labels": "pending",
              "selection_uses_router_outcomes": False,
              "config_parity": True, "configs_checked": len(configs),
              "legacy_bank_files_unchanged": len(legacy_files),
              "code_hashes": {str(p.relative_to(PROJECT)): sha256_file(p) for p in source_paths}}
    write_json(checks / "report.json", report)
    write_json(root / "preparation_report.json", {**report, "evidence_directory": str(checks)})
    write_json(root / "integrity_manifest.json", {
        "files": {p.relative_to(root).as_posix(): sha256_file(p) for p in sorted(root.rglob("*"))
                  if p.is_file() and p.name != "integrity_manifest.json"}})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--checks", type=Path, default=PROJECT / "runs/structured_data/v2_preparation_20261202")
    args = parser.parse_args()
    check(args.root, args.checks)
