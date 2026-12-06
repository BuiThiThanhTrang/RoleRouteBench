"""Prepare a versioned Structured50 code snapshot and separate local/Hub payloads.

No model calls, git operations, or uploads. Frozen runtime/bank files are copied,
never edited. Public exports contain no private answer, reference, or raw prompts.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from copy import deepcopy
import csv
import hashlib
import importlib.metadata
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from routing_benchmark.v4.artifacts.manifest import validate_artifact_pack
from routing_benchmark.v4.execution.structured_single_action import verify_freeze
from routing_benchmark.v4.structured_scoring import load_profile

VERSION = "structured50_20261206"
BANK = Path("data/RoutingBench/structured_reasoning_official50_20261205")
REPORT = Path("report/structured50_release_20261206")
SCORING = REPORT / "scoring/evaluation_report.json"
RELEASE = Path("releases") / VERSION
METHODS = {
    "typesafe/jev-1.13": "JEV", "gpt-6-sol-openrouter": "SOL",
    "nace-ai/drex-v1.5": "DREX", "perplexity/pplx-decider-flash-v1.2": "PPLX",
    "structured50-deepseek-openrouter": "DeepSeek / DeepInfra",
    "single_agent": "Single-agent", "predefined": "Predefined",
}
DOCS = ["structured50_hf_release_notes.md", "structured50_release_preparation_vi.md"]


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def jsonl(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in values), encoding="utf-8")


def python_closure(roots):
    """Follow local AST imports, including parent package initializers."""
    pending, found = list(roots), set()
    def module(name):
        path = PROJECT.joinpath(*name.split("."))
        return next((p for p in (path.with_suffix(".py"), path / "__init__.py") if p.is_file()), None)
    while pending:
        path = pending.pop().resolve()
        if path in found:
            continue
        if not path.is_relative_to(PROJECT) or path.is_symlink():
            raise ValueError("Source escaped the project")
        found.add(path)
        rel = path.relative_to(PROJECT)
        package = list(rel.parts[:-1])
        for i in range(1, len(rel.parts)):
            init = PROJECT.joinpath(*rel.parts[:i], "__init__.py")
            if init.is_file():
                pending.append(init)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            names = []
            if isinstance(node, ast.Import):
                names = [n.name for n in node.names]
            elif isinstance(node, ast.ImportFrom):
                parts = package[:len(package) - node.level + 1] if node.level else []
                parts += node.module.split(".") if node.module else []
                base = ".".join(parts)
                names = [base] + [f"{base}.{n.name}" for n in node.names if n.name != "*"]
            for name in names:
                candidate = module(name)
                if candidate:
                    pending.append(candidate)
    return found


def input_files():
    files = {PROJECT / p for p in (
        "config/shared_environment/structured50_deepinfra_20261206/harness_manifest.json",
        "benchmarks/structured50_scoring_v1_20261205/scoring_manifest.json",
        "tests/test_structured50_review_ready.py", "scripts/prepare_structured50_release.py",
        "requirements-shared-environment.txt",
    )}
    pending = [p for p in files if p.name.endswith("manifest.json")]
    while pending:
        p = pending.pop()
        for name in read(p).get("files", {}):
            child = PROJECT / name
            if child not in files:
                files.add(child)
                if child.name == "harness_manifest.json":
                    pending.append(child)
    files |= python_closure([p for p in files if p.suffix == ".py"])
    # Preserve the as-run source-hash inventory as well as the import closure.
    for run in selected_runs():
        for name in read(run / "source_hashes.json"):
            p = Path(name.replace("\\", "/"))
            p = p if p.is_absolute() else PROJECT / p
            if not p.resolve().is_relative_to(PROJECT):
                raise ValueError("Unknown as-run path")
            files.add(p.resolve())
    files |= {PROJECT / "docs" / name for name in DOCS}
    return sorted(files)


def selected_runs():
    report = read(PROJECT / SCORING)
    return sorted({PROJECT / x["run"] for x in report["episodes"]})


def results():
    source = read(PROJECT / SCORING)
    assert source["scoring_revision"] == "structured50.semantic.v1"
    assert source["raw_sources_unchanged"] and len(source["episodes"]) == 350
    rows, episodes, runs = [], [], []
    for method, label in METHODS.items():
        group = [x for x in source["episodes"] if x["method"] == method]
        assert len(group) == len({x["packet_id"] for x in group}) == 50
        stops = Counter(); recovery = recovered = calls = errors = rejected = 0
        for x in group:
            raw = read(PROJECT / x["run"] / "episodes" / x["packet_id"] / "result.json")
            metric = x["routing_metrics"]["semantic"]
            stops.update(metric["stop"])
            recovery += metric["recovery_opportunity"]; recovered += metric["recovered"]
            calls += raw["executor_calls"]; rejected += raw["precondition_rejected"]
            failed = raw["terminal_reason"] == "ROUTER_SERVICE_ERROR"
            errors += failed
            episodes.append(dict(method=label, packet_id=x["packet_id"], cohort=x["cohort"],
                run=x["run"], **x["semantic"], terminal_reason=raw["terminal_reason"],
                router_error=failed, calls=raw["executor_calls"], result_sha256=sha(PROJECT/x["run"]/"episodes"/x["packet_id"]/"result.json")))
        tp, fp, fn = (stops[k] for k in ("tp", "fp", "fn"))
        rows.append(dict(method=label, packets=50, passed=sum(x["semantic"]["passed"] for x in group),
            end_task_pass=sum(x["semantic"]["end_task_passed"] for x in group),
            public_pass_stop=sum(x["semantic"]["public_workflow_passed"] for x in group),
            stop_f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,
            stop_tp=tp, stop_fp=fp, stop_fn=fn, recovery_successes=recovered,
            recovery_opportunities=recovery, recovery=recovered/recovery if recovery else None,
            average_calls=calls/50, precondition_rejections=rejected, router_error_episodes=errors,
            status="provisional_router_error" if errors else "complete_no_router_error"))
    for run in selected_runs():
        cfg = read(run/"resolved_config.json")
        assert cfg["max_calls"] == 12 and cfg["seed"] == 42 and cfg["selected_packets"] == []
        assert cfg["executor"]["max_tool_calls"] == 1
        assert cfg["completion_review_protocol"] == "structured_public_review.v1.reason1000"
        assert read(run/"freeze_verification.json")["unchanged"]
        runs.append(dict(run=run.relative_to(PROJECT).as_posix(), config=cfg,
            config_sha256=sha(run/"resolved_config.json"), source_hashes_sha256=sha(run/"source_hashes.json")))
    out = PROJECT / REPORT
    write(out/"results.json", dict(revision=VERSION, scoring_revision=source["scoring_revision"],
        scoring_profile_sha256=source["scoring_profile_sha256"], rows=rows, episodes=episodes, runs=runs,
        attempt_policy="Five DeepSeek router-error episodes replaced once, regardless of outcome; one still errors. No best-of selection.",
        human_review="pending", hosted_model_calls=0))
    with (out/"results.csv").open("w", encoding="utf-8", newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    lines=["# Structured50 results — 2026-12-06", "", "Semantic scoring v1; seed42 + sorted packet ordinal; Qwen3.5-9B; budget12; reason1000; one action.", "",
        "| Method | Passed | End-task pass | STOP F1 | Recovery | Router errors |", "|---|---:|---:|---:|---:|---:|"]
    for x in rows:
        lines.append(f"| {x['method']} | {x['passed']}/50 | {x['end_task_pass']}/50 | {x['stop_f1']:.1%} | {x['recovery_successes']}/{x['recovery_opportunities']} ({x['recovery']:.1%}) | {x['router_error_episodes']} |")
    lines += ["", "DeepSeek is provisional. ROUTER_SERVICE_ERROR also covers output/repair failures; it does not prove an HTTP outage.",
        "Passed = public completion with STOP AND independent semantic correctness. End-task pass does not require STOP.",
        "STOP F1 includes the reserved zero-budget decision. Recovery opportunity sets depend on each policy.",
        "Public verification is evidence consistency plus an agent review, not a gold oracle. One seed; development cohort; no human routing gold."]
    (out/"results.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    return rows, episodes, runs


def copy_file(source, destination):
    if source.is_symlink() or not source.resolve().is_relative_to(PROJECT):
        raise ValueError("Unsafe copy source")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)


def build(output):
    output = output.resolve()
    if output.exists() or not output.is_relative_to(PROJECT/"hf_release_staging"):
        raise ValueError("Use a new child directory of hf_release_staging")
    load_profile()
    verify_freeze(PROJECT/"config/shared_environment/structured50_deepinfra_20261206/harness_manifest.json", PROJECT)
    selection = read(PROJECT/BANK/"selection.json")
    entries = selection["packets"]
    assert len(entries) == 50
    for entry in entries:
        assert validate_artifact_pack(PROJECT/BANK/"packs/structured_data_processing"/entry["packet_id"])["valid"]
    rows, episodes, runs = results()
    files = input_files()
    files += [PROJECT/REPORT/name for name in ("results.json", "results.csv", "results.md")]
    # Full trusted snapshot is local-only; no raw run archives are needed.
    runtime = output/"local_only/runtime"
    public = output/"public"
    for p in sorted(set(files)):
        copy_file(p, runtime/p.relative_to(PROJECT))
    # Source-only GitHub component. Private data/profile are provisioned separately.
    code = output/"github"/RELEASE/"runtime"
    for p in sorted(set(files)):
        rel=p.relative_to(PROJECT)
        if rel.parts[0] in ("data", "benchmarks", "report"):
            continue
        copy_file(p, code/rel)
    for name in ("results.json", "results.csv", "results.md"):
        copy_file(PROJECT/REPORT/name, output/"github"/RELEASE/name)
        copy_file(PROJECT/REPORT/name, public/"results"/name)
    for name in DOCS:
        copy_file(PROJECT/"docs"/name, public/"docs"/name)
    copy_file(PROJECT/"docs/structured50_hf_release_notes.md", public/"README.md")
    tasks, provenance = [], []
    for entry in entries:
        pid=entry["packet_id"];pack=PROJECT/BANK/"packs/structured_data_processing"/pid
        m=read(pack/"manifest.json")
        # Keep all public-file hashes/bytes; private and answer-bearing fixture
        # metadata are excluded, rather than copied and redacted heuristically.
        safe=deepcopy(m);safe["private_files"]=[];safe["metadata"]={}
        safe["fixture_files"]=[x for x in m["fixture_files"] if x["path"]=="fixtures/LICENSE"]
        write(public/"packets"/pid/"manifest.json",safe)
        for item in m["public_files"]:
            copy_file(pack/item["path"], public/"packets"/pid/item["path"])
        copy_file(pack/"fixtures/LICENSE",public/"packets"/pid/"fixtures/LICENSE")
        prov=read(pack/"fixtures/provenance.json")
        public_prov={k:prov[k] for k in ("source","split","source_id","document_group","source_lock") if k in prov}
        provenance.append(dict(packet_id=pid, original_manifest_sha256=sha(pack/"manifest.json"), **public_prov))
        tasks.append(dict(packet_id=pid,domain=m["domain"],task=m["task"],adapter_id=m["adapter_id"],
            packet_path=f"packets/{pid}",source=entry["source"],cohort=entry["cohort"],human_review_status=m.get("human_review_status","pending")))
    roles=read(PROJECT/"config/shared_environment/structured50_review_ready_v1_20261205/roles.json")
    jsonl(public/"records/tasks.jsonl",tasks);jsonl(public/"records/agents.jsonl",roles)
    jsonl(public/"records/provenance.jsonl",provenance)
    jsonl(public/"records/baseline_agents.jsonl",read(PROJECT/"config/shared_environment/structured50_review_ready_v1_20261205/single_agent_role.json"))
    jsonl(public/"records/runs.jsonl",runs)
    # One fixed JEV reference trajectory per task, independent of success.
    # Do not release router snapshots, raw provider responses, or gold audits.
    trajectories=[]
    for row in episodes:
        if row["method"] != "JEV": continue
        folder=PROJECT/row["run"]/"episodes"/row["packet_id"]
        decisions=[json.loads(line) for line in (folder/"decisions.jsonl").open(encoding="utf-8") if line.strip()]
        events=[json.loads(line) for line in (folder/"trajectory.jsonl").open(encoding="utf-8") if line.strip()]
        trajectories.append(dict(packet_id=row["packet_id"],method="JEV",run=row["run"],
            decisions=[{k:d[k] for k in ("agent_id","budget_before","dispatch_status")} for d in decisions],
            events=[{k:e[k] for k in ("kind","agent_id","status","semantic_delta") if k in e} for e in events],
            selection="one fixed JEV run per task; not selected by outcome",human_review="pending"))
    assert len(trajectories)==50
    jsonl(public/"records/reference_trajectories.jsonl",trajectories)
    jsonl(public/"records/reference_results.jsonl",[x for x in episodes if x["method"]=="JEV"])
    # Curated tags and upstream answers remain in the local trusted bank only.
    runtime_check = subprocess.run([sys.executable,"-B","-m","unittest","discover","-s","tests","-p","test_structured50*.py","-v"],
        cwd=runtime,capture_output=True,text=True,encoding="utf-8",timeout=180)
    if runtime_check.returncode:
        raise RuntimeError("Staged Structured50 tests failed:\n"+runtime_check.stderr[-5000:])
    (output/"staged_tests.log").write_text(runtime_check.stdout+runtime_check.stderr,encoding="utf-8")
    for base in (public,output/"github"):
        for p in base.rglob("*"):
            if not p.is_file(): continue
            if ".env" == p.name or "private" in p.relative_to(base).parts:
                raise ValueError("Private path in public payload")
            if re.search(rb"\b(?:hf_[A-Za-z0-9]{20,}|sk-(?:or-v1-)?[A-Za-z0-9_-]{20,})\b",p.read_bytes()):
                raise ValueError("Credential-like literal; value withheld: "+str(p.relative_to(base)))
    write(output/"integration_manifest.json",dict(version=VERSION,packets=50,sources=selection["source_counts"],
        cohorts=selection["cohort_counts"],hub_repo="TrangBui/RoleRouteBench",github_repo="BuiThiThanhTrang/RoleRouteBench",
        scope="Structured Data Track B component only; no Track A or other-domain changes",upload_performed=False,
        human_review="pending",deepseek_status="provisional_router_error",private_directory="local_only",
        public_directory="public",github_directory="github",runtime_files=len(files),hosted_model_calls=0))
    write(output/"validation_report.json",dict(packet_packs_valid=50,staged_tests_passed=True,
        staged_test_log="staged_tests.log",public_packet_count=len(tasks),public_gold_or_reference_files=0,
        original_bank_unchanged=True,scoring_manifest_valid=True,raw_runs_not_modified=True,
        secret_literal_scan_passed=True,hosted_model_calls=0))
    copy_file(output/"validation_report.json",public/"validation_report.json")
    write(public/"checksums.json",{p.relative_to(public).as_posix():sha(p) for p in sorted(public.rglob("*")) if p.is_file()})
    write(output/"runtime_inputs.json",{p.relative_to(PROJECT).as_posix():sha(p) for p in sorted(set(files))})
    write(output/"file_manifest.json",{p.relative_to(output).as_posix():sha(p) for p in sorted(output.rglob("*")) if p.is_file()})
    # Only the explicit public subtree is zipped for upload; never zip local_only.
    with ZipFile(output.with_name(output.name+"_public.zip"),"x",ZIP_DEFLATED) as z:
        for p in sorted(public.rglob("*")):
            if p.is_file():z.write(p,p.relative_to(public).as_posix())
    print(json.dumps(dict(output=str(output),public_packets=50,source_files=len(files),hosted_model_calls=0)))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=PROJECT/"hf_release_staging"/VERSION)
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    if args.verify:
        root=args.verify.resolve();manifest=read(root/"file_manifest.json")
        assert all((root/p).resolve().is_relative_to(root) and sha(root/p)==h for p,h in manifest.items())
        print(json.dumps(dict(verified_files=len(manifest),unchanged=True)))
    else:
        build(args.output)


if __name__ == "__main__":
    main()
