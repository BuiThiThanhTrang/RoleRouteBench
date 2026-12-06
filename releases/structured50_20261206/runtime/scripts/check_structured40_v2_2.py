"""Check cohort/reserves through live tools, public role contracts and independent audit."""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import sys
import yaml

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from routing_benchmark.v4.artifacts.manifest import load_manifest, validate_artifact_pack
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.execution.adapters.common import read_json, write_json
from routing_benchmark.v4.execution.registry import live_adapter_for_manifest
from scripts.build_structured40_v2_2 import ROOT, RESERVES
from scripts.check_structured_reasoning_v2 import resolve_aliases
from scripts.review_structured40_v2_2 import CONFIGS, REPORT

ROLE = {"select_evidence":"Evidence Selector","select_text":"Evidence Selector","analyze_table":"Numerical Analyst",
        "calculate":"Numerical Analyst","submit_answer":"Answer Composer","verify_answer":"Evidence Verifier",
        "inspect_table":"Table Inspector","inspect_text":"Table Inspector","resolve_headers":"Header Resolver"}
ROLES = ["Table Inspector","Header Resolver","Evidence Selector","Numerical Analyst","Answer Composer","Evidence Verifier","Failure Diagnoser","Table QA Agent"]


def check_bank(root, checks, expected):
    paths=sorted((root/"packs/structured_data_processing").glob("*/manifest.json"))
    assert len(paths)==expected
    records=[]
    for path in paths:
        assert validate_artifact_pack(path.parent)["valid"]
        folder=checks/path.parent.name
        adapter=live_adapter_for_manifest(load_manifest(path));env=adapter.materialize(path,folder/"workspace")
        assert {p.relative_to(env.workspace_dir).as_posix() for p in env.workspace_dir.rglob("*") if p.is_file()} == {
            "state.json","public/task.json","public/tables.json","public/documents.json","public/execution_contract.json"}
        for role in ROLES:
            context=adapter.executor_context(env,role)
            assert context["public_execution_contract"]==read_json(path.parent/"public/execution_contract.json")
            encoded=json.dumps(context)
            assert not any(k in encoded for k in ('"source_answer"','"answer_formulas"','"modality_necessity"','"scope_checks"','"expressions"'))
            assert adapter.tool_spec(env,role)
        encoded=json.dumps(adapter.public_observation(env))
        assert not any(k in encoded for k in ('"source_answer"','"answer_formulas"','"modality_necessity"','"scope_checks"','"expressions"'))
        bindings={};events=[]
        for step in read_json(path.parent/"private/reference_actions.json")["steps"]:
            args=resolve_aliases(step["arguments"],bindings);role=ROLE[step["tool"]]
            assert adapter.public_preconditions(env,role).executable
            allowed={x.name for x in adapter.tool_spec(env,role)}
            assert step["tool"] in allowed
            result=adapter.execute_tool(env,step["tool"],args)
            if result.status not in ("success","no_progress"):
                raise AssertionError((path.parent.name,step,result.to_dict()))
            if step.get("bind"):bindings[step["bind"]]=result.output["artifact_id"]
            events.append({"role":role,"tool":step["tool"],"arguments":args,"result":result.to_dict()})
        assert len(events)<=12
        positive=adapter.final_audit(path,folder)
        assert adapter.terminal_status(env)["terminal"] and positive["hard_pass"],(path.parent.name,positive)
        write_json(folder/"reference_events.json",events);write_json(folder/"positive_audit.json",positive)
        state=adapter._state(env);candidate=state["history"][state["current"]["answer"]]
        refs=candidate["depends_on"]
        # Every wrong candidate is freshly submitted and therefore exercises the
        # current checker, not merely stale-candidate rejection.
        gold=read_json(path.parent/"private/answer.json")["answer"]
        negatives=[("wrong_value",[{"type":"text","value":"__negative_candidate__"}])]
        if all(v["type"]=="number" for v in gold):
            wrong=[{**v,"value":str(Decimal(str(v["value"]))+Decimal(17))} for v in gold]
            negatives.append(("numeric_offset",wrong))
            negatives.append(("wrong_unit",[{**v,"unit":"__wrong_dimension__"} for v in gold]))
            if any(Decimal(str(v["value"]))!=0 for v in gold):
                negatives.append(("wrong_scale",[{**v,"value":str(Decimal(str(v["value"]))*100)} for v in gold]))
                negatives.append(("wrong_sign",[{**v,"value":str(-Decimal(str(v["value"])))} for v in gold]))
        for label,answer in negatives:
            result=adapter.execute_tool(env,"submit_answer",{"answer":answer,"evidence_ids":refs})
            assert result.status=="success",(path.parent.name,result.output)
            assert not adapter.terminal_status(env)["terminal"]
            audit=adapter.final_audit(path,folder)
            assert not audit["passed"],(path.parent.name,label,audit)
            write_json(folder/f"negative_{label}.json",audit)
        before=adapter._state(env)
        invalid=adapter.execute_tool(env,"submit_answer",{"answer":gold,"evidence_ids":["__not_public_evidence__"]})
        assert invalid.status=="invalid_output"
        assert adapter._state(env)["current"]==before["current"]
        assert adapter._state(env)["history"]==before["history"]
        # Revisit a bounded read and show the same fragment in every role.
        ref=refs[0];read=adapter.execute_tool(env,"read_artifact",{"artifact_id":ref,"offset":0,"max_chars":83})
        assert read.status=="success"
        for role in ROLES:assert adapter.executor_context(env,role)["last_read"]==read.output
        inspection_reread=False
        if path.parent.name=="structuredv2-37-hitab":
            first=None
            for offset in (0,12,24,36,0):
                result=adapter.execute_tool(env,"inspect_table",{"table_id":"table","offset":offset})
                assert result.status in ("success","no_progress")
                ref=result.output["artifact_id"]
                for role in ROLES:
                    context=adapter.executor_context(env,role)
                    assert ref in context["artifacts"]
                    assert context["artifacts"][ref]["data"]["offset"]==offset
                if first is None:first=ref
            assert ref==first
            inspection_reread=True
        records.append({"packet_id":path.parent.name,"positive_pass":True,"negative_controls":len(negatives),
                        "public_contexts_checked":8,"role_contracts_checked":True,"witness_calls":len(events),
                        "latest_read_handoff":True,"unknown_evidence_rejected":True,
                        "inspection_offsets_0_12_24_36_0":inspection_reread})
        manifest=read_json(path);manifest["execution_readiness"]="runtime_verified";write_json(path,manifest)
        print("PASS",path.parent.name,len(events),flush=True)
    return records


def main(checks):
    checks.mkdir(parents=True,exist_ok=False)
    configs=sorted(CONFIGS.glob("*.yaml"));assert len(configs)==6
    loaded=[yaml.safe_load(p.read_text(encoding="utf-8")) for p in configs]
    common=("packet_root","output_root","domain","seed","max_calls","workers","executor")
    assert all(all(c[k]==loaded[0][k] for k in common) for c in loaded)
    assert loaded[0]["packet_root"]==ROOT.relative_to(PROJECT).as_posix()
    assert loaded[0]["max_calls"]==12 and loaded[0]["executor"]["max_tool_calls"]==3
    assert loaded[0]["executor"]["model"]=="qwen/qwen3.5-9b"
    for config,c in zip(configs,loaded):
        original=yaml.safe_load((PROJECT/"config/shared_environment/structured_reasoning_v2_2"/config.name).read_text(encoding="utf-8"))
        assert {k:v for k,v in c.items() if k not in ("packet_root","output_root")}=={k:v for k,v in original.items() if k not in ("packet_root","output_root")}
    legacy=read_json(PROJECT/"runs/structured_data/table_qa_jev_qwen9b_full40_b12/source_hashes.json")
    legacy={name:digest for name,digest in legacy.items() if name.replace("\\","/").startswith("data/RoutingBench/structured_table_qa_v1_40/")}
    assert legacy and all(sha256_file(PROJECT/name)==digest for name,digest in legacy.items())
    report={"core":check_bank(ROOT,checks/"core",40),"reserves":check_bank(RESERVES,checks/"reserves",12),
            "hosted_model_calls":0,"backbone_new28_calibration":"pending_user_run",
            "runtime_test":"source-driven reference with real role permissions; not model performance",
            "six_configs_same_engine_and_budget":True,"router_and_baseline_policies_unchanged":True,
            "legacy_official_bank_files_unchanged":len(legacy),"cohort_audit":read_json(REPORT/"cohort_audit.json")}
    paths=[Path(__file__),PROJECT/"scripts/build_structured40_v2_2.py",PROJECT/"scripts/structured40_sources.py",
           PROJECT/"scripts/review_structured40_v2_2.py",PROJECT/"tests/test_structured40_v2_2.py",*configs,
           *[PROJECT/"routing_benchmark/v4/execution/adapters"/(name+".py") for name in ("table_qa","table_qa_v2","table_qa_v2_1","table_qa_v2_2")],
           PROJECT/"routing_benchmark/v4/execution/shared_actor.py",PROJECT/"routing_benchmark/v4/execution/shared_runner.py"]
    report["implementation_sha256"]={p.relative_to(PROJECT).as_posix():sha256_file(p) for p in paths}
    write_json(checks/"report.json",report)
    for root,records in ((ROOT,report["core"]),(RESERVES,report["reserves"])):
        selection=read_json(root/"selection.json")
        for item in selection["packets"]:item["manifest_sha256"]=sha256_file(root/"packs/structured_data_processing"/item["packet_id"]/"manifest.json")
        selection["readiness"]="deterministic-ready; new28 model calibration pending"
        write_json(root/"selection.json",selection)
        write_json(root/"preparation_report.json",{"passed":True,"packets":records,"evidence_directory":str(checks),"hosted_model_calls":0})
        write_json(root/"integrity_manifest.json",{"files":{p.relative_to(root).as_posix():sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file() and p.name!="integrity_manifest.json"}})


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checks",type=Path,required=True)
    main(parser.parse_args().checks)
