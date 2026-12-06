"""Materialize reviewed source tasks, graph witnesses, and a separate reserve bank."""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import re
import shutil
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.domain_packets.builder import _Writer
from routing_benchmark.v4.execution.adapters.common import read_json, write_json
from routing_benchmark.v4.execution.adapters.table_qa_v2_2 import ADAPTER_ID
from scripts.structured40_sources import Sources, number, leaves, evaluate, graph_nodes, literal, operation

OLD = PROJECT / "data/RoutingBench/structured_reasoning_v2_2_pilot12_20261203"
ROOT = PROJECT / "data/RoutingBench/structured_reasoning_v2_2_cohort40_20261203"
RESERVES = PROJECT / "data/RoutingBench/structured_reasoning_v2_2_reserves_20261203"
REPORT = PROJECT / "report/structured40_preparation_20261203"
DOMAIN = "structured_data_processing"


def precision(value):
    return max(0, -Decimal(str(value)).as_tuple().exponent)


def policy(unit):
    base = read_json(next((OLD / "packs" / DOMAIN).glob("*/public/execution_contract.json")))
    groups = {"%": ["%", "percent", "percentage", "percentage points"],
              "million": ["million", "millions"], "thousand": ["thousand", "thousands"],
              "count": ["", "count", "counts"], "ratio": ["", "ratio", "dimensionless"], "": [""]}
    canonical = "" if unit == "ratio" else unit
    if unit not in groups: raise ValueError(f"Unsupported reviewed output unit {unit}")
    base["answer_policy"]["numeric_unit"] = {"canonical": canonical, "accepted": groups[unit]}
    base["answer_policy"]["text_mode"] = "label"
    return base


def prepare_record(sources, spec):
    record = sources.load(spec)
    unit = record.get("unit") or ""
    raw_gold = record["source_answer"]
    golds = raw_gold if isinstance(raw_gold, list) else [str(raw_gold).replace("%", "").replace(",", "")]
    roots = record["expressions"]
    if record.get("special"):
        record.update(unit=unit, digits=0, multiplier="1", gold={"answer": [
            {"type": "number", "value": str(golds[0]), "unit": unit} if record["special"]=="negative_count"
            else {"type": "text", "value": str(v)} for v in (golds[:1] if record["special"]=="negative_count" else golds)],
            "order": "sequence" if record["special"]=="negative_count" else "set"})
        return record
    values = [evaluate(root) for root in roots]
    record["source_arithmetic_operations"] = len({json.dumps(n,sort_keys=True) for root in roots for n in graph_nodes(root)})
    expected = [Decimal(str(g)) for g in golds]
    if len(values) != len(expected): raise ValueError("Source answer arity differs from source formula")
    multiplier = Decimal(1)
    if record["source"] == "finqa":
        executable = Decimal(record["source_executable_answer"])
        if abs(values[0]-executable) > Decimal("0.00001"):
            raise ValueError("Source program differs from executable annotation")
    source_precision = max(precision(g) for g in expected)
    tolerance = Decimal("0.5").scaleb(-source_precision) + Decimal("1e-12")
    if record["source"] == "hitab":
        if any(abs(v-g) > max(Decimal("0.00000051"), tolerance) for v,g in zip(values,expected)):
            raise ValueError("Source formula differs from annotated gold")
        # Source fractions are made explicit percentage points, never silently
        # relabelled. Non-ratio point differences retain their original scale.
        if unit == "%" and all(abs(g)<1 for g in expected) and any(n["op"]=="divide" for r in roots for n in graph_nodes(r)):
            multiplier = Decimal(100)
            expected = [g*100 for g in expected]
            record["adaptations"].append("Source fractional percent annotation converted to explicit percentage points (x100)")
    elif record["source"] in ("finqa", "tatqa"):
        if all(abs(v-g)<=tolerance for v,g in zip(values,expected)):
            pass
        elif unit == "%" and all(abs(v*100-g)<=tolerance for v,g in zip(values,expected)):
            multiplier=Decimal(100)
        else: raise ValueError("Executable arithmetic and written source gold disagree")
    elif any(abs(v-g)>Decimal("0.0000051") for v,g in zip(values,expected)):
        raise ValueError("MultiHiertt program and gold disagree")
    digits = spec.get("precision")
    if digits is None: digits = min(6, max(precision(g) for g in expected))
    if multiplier != 1:
        roots = [operation("multiply", [r, literal(multiplier)]) for r in roots]
    quantum = Decimal(1).scaleb(-digits)
    expected = [g.quantize(quantum, rounding=ROUND_HALF_UP) for g in expected]
    actual = [evaluate(r).quantize(quantum, rounding=ROUND_HALF_UP) for r in roots]
    if actual != expected: raise ValueError(f"Requested precision disagrees with source gold: {actual} vs {expected}")
    record.update(expressions=roots, unit=unit, digits=digits, multiplier=str(multiplier),
                  gold={"answer": [{"type": "number", "value": str(v), **({"unit": unit} if unit else {})} for v in expected],
                        "order": "sequence", "absolute_tolerance": str(Decimal("0.5")*quantum if digits else 0)})
    # Mandatory modality checks exclude formula constants, signed duplicates and
    # incidental numbers. Every selected amount must have an actual public origin.
    origins = [x for r in roots for x in leaves(r) if x.get("origin",{}).get("kind") in ("table","text")]
    table_values = {n for n,o in sources.table_origins(record["tables"])}
    text_values = {n for n,o in sources.text_origins(record["documents"])}
    table_only = [x for x in origins if x["origin"]["kind"]=="table" and Decimal(x["value"]) not in text_values]
    # An amount already supplied by the question does not require text retrieval.
    question_values = {number(m.group()) for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", record["question"])}
    text_only = [x for x in origins if x["origin"]["kind"]=="text" and Decimal(x["value"]) not in table_values | question_values]
    if record["family"] == "mandatory_table_text" and (not table_only or not text_only):
        raise ValueError("Both modalities are not numerically necessary; possible annotation-only table-text label")
    record["modality_necessity"] = {"table_only_operands": table_only, "text_only_operands": text_only,
                                    "annotation_alone_used": False}
    return record


def witness(record):
    steps, refs = [], []
    table_scope = defaultdict(lambda: {"row_ids": set(), "columns": set()})
    origins = [x["origin"] for r in record["expressions"] for x in leaves(r) if x.get("origin")]
    # Include control-table evidence for native year-selection questions even
    # though the provided arithmetic program starts after that scope decision.
    origins += [o for _,o in record.get("annotated_evidence", [])]
    origins += [c["origin"] for scope in record["scope_checks"] for c in scope["controls"]]
    for o in origins:
        if o["kind"] == "table":
            table_scope[o["table_id"]]["row_ids"].add(o["row_id"])
            table_scope[o["table_id"]]["columns"].add(o["column"])
    if record.get("special"):
        table = record["tables"][0];depth=record["depth"]
        if record["special"] == "municipality_filters":
            cols=["c1","c2",f"c{depth+1}",f"c{depth+4}"]
            steps=[{"tool":"select_evidence","arguments":{"table_id":"table","columns":cols,
                    "filters":[{"column":f"c{depth+1}","op":"ge","value":40},
                               {"column":f"c{depth+4}","op":"lt","value":30}]},"bind":"scope"},
                   {"tool":"analyze_table","arguments":{"table_id":"table","selection_id":"$scope","operation":"lookup","column":"c2","submit":True}},
                   {"tool":"verify_answer","arguments":{}}]
        else:
            c=f"c{depth+3}"
            steps=[{"tool":"select_evidence","arguments":{"table_id":"table","columns":[c],
                       "row_ids":[f"r{i+1}" for i in range(12)],
                       "filters":[{"column":c,"op":"lt","value":0}]},"bind":"scope"},
                   {"tool":"analyze_table","arguments":{"table_id":"table","selection_id":"$scope","operation":"count","unit":"count","submit":True}},
                   {"tool":"verify_answer","arguments":{}}]
        return steps
    for table_id, scope in table_scope.items():
        ref=f"scope{len(refs)}"
        arguments={"table_id":table_id,
                      "row_ids":sorted(scope["row_ids"],key=lambda x:int(x[1:])),
                      "columns":sorted(scope["columns"],key=lambda x:int(x[1:]))}
        for condition in record["scope_checks"]:
            if condition["operation"]=="gt" and condition["controls"][0]["origin"]["table_id"]==table_id:
                assert len({x["origin"]["row_id"] for x in condition["controls"]})==1
                arguments["filters"]=[{"column":x["origin"]["column"],"op":"gt" if x["year"] in condition["expected_years"] else "le",
                                       "value":condition["threshold"]} for x in condition["controls"]]
        steps.append({"tool":"select_evidence","arguments":arguments,"bind":ref})
        refs.append("$"+ref)
    text_bindings = {}
    grouped = defaultdict(list)
    for root in record["expressions"]:
        for leaf in leaves(root):
            o=leaf.get("origin",{})
            if o.get("kind")=="text" and o not in grouped[o["document_id"]]:grouped[o["document_id"]].append(o)
    for doc, items in grouped.items():
        ref=f"text{len(refs)}"
        steps.append({"tool":"select_text","arguments":{"document_id":doc,
                       "paragraph_ids":list(dict.fromkeys(o["paragraph_id"] for o in items)),
                       "quotes":[o["quote"] for o in items]},"bind":ref})
        refs.append("$"+ref)
        for i,o in enumerate(items):text_bindings[json.dumps(o,sort_keys=True)]={"artifact_id":"$"+ref,"index":i}
    for i,condition in enumerate(record["scope_checks"]):
        if condition["operation"] in ("min","max"):
            ref=f"condition{i}"
            steps.append({"tool":"calculate","arguments":{"operation":condition["operation"],
                          "operands":[{"value":x["value"]} for x in condition["controls"]],"evidence_ids":list(refs)},"bind":ref})
            refs.append("$"+ref)
    memo = {}
    roots = record["expressions"]
    def compile(node, final=False):
        if "value" in node:
            o=node.get("origin",{})
            return text_bindings.get(json.dumps(o,sort_keys=True),{"value":node["value"]})
        key=json.dumps(node,sort_keys=True)
        if key in memo:return memo[key]
        operands=[compile(a) for a in node["args"]]
        ref=f"calc{len(memo)}"
        arguments={"operation":node["op"],"operands":operands,"evidence_ids":refs}
        if final:
            arguments.update(round_digits=record["digits"])
            if record["unit"]:arguments["unit"]=record["unit"]
            arguments["submit"]=len(roots)==1
        steps.append({"tool":"calculate","arguments":arguments,"bind":ref})
        result={"artifact_id":"$"+ref,"index":0};memo[key]=result
        return result
    outputs=[compile(root,True) for root in roots]
    if len(roots)>1:
        steps.append({"tool":"submit_answer","arguments":{"answer":record["gold"]["answer"],
                      "evidence_ids":[o["artifact_id"] for o in outputs]}})
    steps.append({"tool":"verify_answer","arguments":{}})
    return steps


def materialize(record, number, bank):
    packet=f"structuredv2-{number:02}-{record['source']}" if record["status"]=="selected" else f"structuredv2-reserve-{number:02}-{record['source']}"
    steps=witness(record)
    q=record["question"]
    if record.get("public_clarification"):
        q += " " + record["public_clarification"]
        record["adaptations"].append("Public scope clarification: " + record["public_clarification"])
    if record.get("special")=="municipality_filters":
        q += " Return the municipality names as a set. Population values in the table are in thousands."
    elif record.get("special")=="negative_count":q += " Exclude the aggregate total and federal rows. Return a count (unit count)."
    else:
        unit=record["unit"]
        q += f" Return numeric values rounded to {record['digits']} decimal places."
        if unit:q += " Use unit " + unit + (" (dimensionless; not a percentage)." if unit=="ratio" else ".")
        if len(record["gold"]["answer"])>1:
            q += " Return " + record.get("output_order", "[maximum gap, minimum gap]" if record["document_group"]=="1092" else "[women, men]") + " in that order."
    contract=policy(record["unit"])
    writer=_Writer(bank/"packs"/DOMAIN/packet)
    cleaned={k:v for k,v in record.items() if k not in ("cell_resolver","origins")}
    if record["source"]=="hitab":
        source_lock={**read_json(OLD/"packs"/DOMAIN/"structuredv2-03-hitab/fixtures/provenance.json")["source_lock"],
                     "split":f"HiTab-main/data/{record['split']}_samples.jsonl",
                     "table_member":f"tables/hmt/{record['document_group']}.json"}
        assert sha256_file(PROJECT/".cache/routingbench_v4/table_qa/hitab.zip")==source_lock["archive_sha256"]
    elif record["source"]=="tatqa" and record["split"]=="train":
        source_lock=read_json(PROJECT/"data/RoutingBench/structured_reasoning_sources_20261203/source_lock.json")
    else:
        source_lock=next(x for x in read_json(PROJECT/"data/RoutingBench/structured_reasoning_sources_20261202/source_lock.json") if x["source"]==record["source"])
    payloads=[("public/task.json",{"question":q,"answer_format":"typed_value_list_v1"},"public"),
              ("public/tables.json",{"tables":record["tables"]},"public"),
              ("public/documents.json",record["documents"],"public"),
              ("public/execution_contract.json",contract,"public"),
              ("private/answer.json",record["gold"],"private"),
              ("private/source.json",record["upstream"],"private"),
              ("private/reference_actions.json",{"steps":steps},"private"),
              ("private/requirement_graph.json",{k:cleaned[k] for k in ("family","expressions","scope_checks","modality_necessity","source_arithmetic_operations") if k in cleaned},"private"),
              ("fixtures/provenance.json",{"source":record["source"],"split":record["split"],"source_id":record["source_id"],
                "document_group":record["document_group"],"original_question":record["question"],"original_answer":record["source_answer"],
                "family":record["family"],"topic":"public_statistics" if record["source"]=="hitab" else "corporate_financial_report",
                "adaptations":record["adaptations"]+["Explicit typed unit, precision and list ordering; full source table/text retained"],
                "source_scale_multiplier":record.get("multiplier","1"),"selected_without_router_outcomes":True,
                "coordinate_offsets":record.get("coordinate_offsets"),"witness_calls":len(steps)},"fixture")]
    payloads[-1][1]["source_lock"]=source_lock
    payloads[-1][1]["dedup_resolution"]="table/context fingerprint; report identity where recoverable; not guaranteed company-year-disjoint when upstream lacks report IDs"
    for name,value,visibility in payloads:
        writer.add(name,json.dumps(value,ensure_ascii=False,indent=2)+"\n",visibility)
    if record["source"]=="hitab":
        from zipfile import ZipFile
        with ZipFile(PROJECT/".cache/routingbench_v4/table_qa/hitab.zip") as archive:license_bytes=archive.read("HiTab-main/LICENSE")
    else:license_bytes=(PROJECT/f"data/RoutingBench/structured_reasoning_sources_20261202/{record['source']}/LICENSE").read_bytes()
    writer.add("fixtures/LICENSE",license_bytes,"fixture")
    manifest=writer.manifest(packet_id=packet,domain=DOMAIN,task=q,adapter_id=ADAPTER_ID,source_type=record["source"],
                             license_name=record["license"],execution_readiness="pending_runtime_verification",
                             metadata={"source_id":record["source_id"],"development_cohort":True})
    raw=manifest.to_dict();raw["generator_version"]="structured40.v2.2.20261203";write_json(writer.pack_dir/"manifest.json",raw)
    return {"packet_id":packet,"source":record["source"],"source_id":record["source_id"],"split":record["split"],
            "document_group":record["document_group"],"primary_family":record["family"],"status":record["status"],
            "witness_calls":len(steps),"logical_operations":len({json.dumps(n,sort_keys=True) for root in record["expressions"] for n in graph_nodes(root)}),
            "source_arithmetic_operations":record.get("source_arithmetic_operations",0),"scope_decisions":len(record["scope_checks"]),
            "tables":len(record["tables"]),"paragraphs":sum(len(d["paragraphs"]) for d in record["documents"]["documents"]),
            "unit":record["unit"],"manifest_sha256":sha256_file(writer.pack_dir/"manifest.json")}


def build():
    if ROOT.exists() or RESERVES.exists():raise FileExistsError("Use a fresh cohort; never overwrite a materialized bank")
    ROOT.mkdir();RESERVES.mkdir()
    for pack in (OLD/"packs"/DOMAIN).iterdir():
        destination=ROOT/"packs"/DOMAIN/pack.name;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copytree(pack,destination)
    specs=read_json(REPORT/"candidate_specs.json");sources=Sources();new=[];reserve=[];errors=[]
    for spec in specs:
        if spec["status"]=="rejected":continue
        try:
            record=prepare_record(sources,spec)
            target=new if spec["status"]=="selected" else reserve
            info=materialize(record,13+len(new) if spec["status"]=="selected" else 1+len(reserve),ROOT if spec["status"]=="selected" else RESERVES)
            target.append(info);print("BUILT",info["packet_id"],info["witness_calls"],flush=True)
        except Exception as error:
            errors.append({**spec,"error":str(error)});print("REJECT",spec["source"],spec["source_index"],str(error),flush=True)
    write_json(REPORT/"build_errors.json",errors)
    old=read_json(OLD/"selection.json");index=old["packets"]+new
    write_json(ROOT/"selection.json",{"version":"structured40.v2.2.20261203","readiness":"pending_full_validation",
               "development_subset_ids":[p["packet_id"] for p in old["packets"]],"packets":index,"new_packet_count":len(new),
               "source_locks":old["source_lock"],"additional_source_lock":read_json(PROJECT/"data/RoutingBench/structured_reasoning_sources_20261203/source_lock.json"),
               "design":"config/routingbench_v4/structured_reasoning_cohort40_design_20261203.json","hosted_model_calls":0})
    write_json(RESERVES/"selection.json",{"version":"structured40-reserves.v2.2.20261203","readiness":"pending_validation","packets":reserve})
    if len(new)!=28 or len(reserve)!=12:raise ValueError(f"Incomplete: {len(new)} core + {len(reserve)} reserve; inspect build_errors.json")


if __name__=="__main__":build()
