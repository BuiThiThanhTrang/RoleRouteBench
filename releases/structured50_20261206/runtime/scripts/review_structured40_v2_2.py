"""Preparation audit and inventory, independent of router/model outcomes."""
from __future__ import annotations

from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from routing_benchmark.v4.execution.adapters.common import read_json, write_json
from routing_benchmark.v4.artifacts.schema import sha256_file
from scripts.build_structured40_v2_2 import ROOT, RESERVES, OLD, REPORT, DOMAIN, prepare_record, witness
from scripts.structured40_sources import Sources, leaves, number, evaluate, graph_nodes

DESIGN = PROJECT / "config/routingbench_v4/structured_reasoning_cohort40_design_20261203.json"
CONFIGS = PROJECT / "config/shared_environment/structured40_v2_2_20261203"
PILOT_IDS = [f"structuredv2-{n:02}-{source}" for n,source in (
    (13,"finqa"),(18,"hitab"),(20,"multihiertt"),(25,"tatqa"),
    (27,"tatqa"),(31,"hitab"),(36,"hitab"),(37,"hitab"))]

# Each decision refers to an inspected, pinned native source record. Valid-but-
# unsuitable tasks are distinguished from annotation and scope errors.
REJECTIONS = [
    ("finqa","dev",86,"annotation_error","Average program includes an extraneous constant and divides by two; does not reproduce the written answer."),
    ("finqa","dev",106,"annotation_error","Average program and written answer disagree; excluded rather than silently repairing gold."),
    ("finqa","dev",156,"annotation_error","Program computes 19,700 but the written answer is 197,000."),
    ("finqa","dev",455,"annotation_error","Program adds installment counts and amounts instead of multiplying; written total is 916."),
    ("finqa","dev",104,"coverage_only","Baseline-100 return expression simplifies to a difference; valid short control, unsuitable for new dependent-arithmetic quota."),
    ("finqa","dev",735,"scope_ambiguity","Repeated 2008 column labels refer to different VaR sections; source program does not resolve the question's section scope reliably."),
    ("finqa","dev",826,"scope_ambiguity","Multiple final milestone/payment types have nearly equal amounts; question does not identify which event is intended."),
    ("tatqa","dev",62,"coverage_only","The only text-only numeric token in the mean derivation is the divisor two; no mandatory text fact."),
    ("tatqa","dev",198,"coverage_only","Mean Apple/Huawei data are table facts; divisor two does not establish table-text necessity."),
    ("tatqa","train",616,"coverage_only","Signed amendment amounts are all table facts; unary-minus handling created a false text-necessity signal."),
    ("tatqa","train",156,"scope_ambiguity","Savings-plan contributions and future defined-benefit payments are combined under an unclear requested category."),
    ("tatqa","train",9,"coverage_only","Required amount is already given by the question; malformed currency marker adds avoidable input ambiguity."),
    ("multihiertt","dev",153,"annotation_error","Question asks an average but source program sums three years without dividing by three."),
    ("multihiertt","dev",298,"scope_ambiguity","Target columns are expiry buckets, total and carrying value, not aligned years; summing them double-counts scope."),
    ("multihiertt","dev",695,"scope_ambiguity","Selected-year question is not aligned with the gross/survival-ratio target dimensions."),
    ("multihiertt","dev",1009,"scope_ambiguity","Minimum controlling year and growth target year are misaligned; prior-year target is absent."),
    ("multihiertt","dev",125,"coverage_only","All candidate years satisfy positive operating income; selection condition is vacuous for the new scope quota."),
]


def check_origins(record):
    tables={t["table_id"]:t for t in record["tables"]}
    paragraphs={(d["document_id"],p["id"]):p["text"] for d in record["documents"]["documents"] for p in d["paragraphs"]}
    count=0
    for root in record["expressions"]:
        for leaf in leaves(root):
            origin=leaf.get("origin",{})
            if origin.get("kind")=="table":
                row=next(r for r in tables[origin["table_id"]]["rows"] if r["id"]==origin["row_id"])
                assert number(row["values"][origin["column"]])==Decimal(leaf["value"]),leaf
                count+=1
            elif origin.get("kind")=="text":
                assert origin["quote"] in paragraphs[origin["document_id"],origin["paragraph_id"]]
                assert number(origin["quote"])==Decimal(leaf["value"]),leaf
                count+=1
            else:
                assert Decimal(leaf["value"]) in (0,1,-1,2,3,4,5,7,8,100,1000,1000000),leaf
    return count


def review():
    sources=Sources(); specs=read_json(REPORT/"candidate_specs.json")
    source_hashes={}
    source_root=PROJECT/"data/RoutingBench/structured_reasoning_sources_20261202"
    for lock in read_json(source_root/"source_lock.json"):
        for name,metadata in lock["files"].items():
            path=source_root/lock["source"]/name
            assert sha256_file(path)==metadata["sha256"],str(path)
            source_hashes[path.relative_to(PROJECT).as_posix()]=metadata["sha256"]
    train_root=PROJECT/"data/RoutingBench/structured_reasoning_sources_20261203"
    train_lock=read_json(train_root/"source_lock.json")
    assert sha256_file(train_root/"tatqa_train.json")==train_lock["sha256"]
    source_hashes[(train_root/"tatqa_train.json").relative_to(PROJECT).as_posix()]=train_lock["sha256"]
    hitab_lock=read_json(OLD/"packs"/DOMAIN/"structuredv2-03-hitab/fixtures/provenance.json")["source_lock"]
    assert sha256_file(sources.hitab_archive)==hitab_lock["archive_sha256"]
    source_hashes[sources.hitab_archive.relative_to(PROJECT).as_posix()]=hitab_lock["archive_sha256"]
    decisions=list(specs)
    for source,split,index,reason,note in REJECTIONS:
        if any((x["source"],x["split"],x["source_index"])==(source,split,index) for x in decisions):continue
        raw=sources.finqa[index] if source=="finqa" else sources.multi[index] if source=="multihiertt" else sources.tatqa[split][index]
        source_id=raw["id"] if source=="finqa" else raw["uid"] if source=="multihiertt" else raw["table"]["uid"]
        decisions.append({"source":source,"split":split,"source_index":index,"source_id":source_id,
                          "status":"rejected","reason_category":reason,"review_note":note,
                          "question":raw.get("qa",{}).get("question") if source!="tatqa" else [q["question"] for q in raw["questions"]]})
    write_json(REPORT/"screening_decisions.json",{"uses_router_outcomes":False,"decisions":decisions,
        "counts":dict(Counter(x["status"] for x in decisions)),"scope":"Native source semantics, arithmetic consistency, modality necessity, coverage and dedup; no model-outcome filtering"})
    selected=[x for x in specs if x["status"]=="selected"]
    reserve=[x for x in specs if x["status"]=="reserve"]
    profiles=[]
    for status,items,bank,start in (("selected",selected,ROOT,13),("reserve",reserve,RESERVES,1)):
        for i,spec in enumerate(items,start):
            record=prepare_record(sources,spec)
            pack=f"structuredv2-{i:02}-{record['source']}" if status=="selected" else f"structuredv2-reserve-{i:02}-{record['source']}"
            path=bank/"packs"/DOMAIN/pack
            graph=read_json(path/"private/requirement_graph.json")
            assert graph["expressions"]==record["expressions"],pack
            assert read_json(path/"private/answer.json")==record["gold"],pack
            assert read_json(path/"private/reference_actions.json")["steps"]==witness(record),pack
            assert read_json(path/"public/tables.json")["tables"]==record["tables"],pack
            assert read_json(path/"public/documents.json")==record["documents"],pack
            assert read_json(path/"fixtures/provenance.json")["source_id"]==record["source_id"],pack
            facts=check_origins(record)
            if spec["family"]=="mandatory_table_text":
                assert graph["modality_necessity"]["table_only_operands"] and graph["modality_necessity"]["text_only_operands"]
            if spec["family"]=="cross_table_discovery":
                assert len(record["tables"])>=2 and record["scope_checks"]
            profiles.append({"packet_id":pack,"source":record["source"],"split":record["split"],"source_id":record["source_id"],
                "family":spec["family"],"status":status,"question":read_json(path/"public/task.json")["question"],
                "source_formula":record.get("derivation",record["upstream"].get("answer_formulas",record["upstream"].get("qa",{}).get("program"))),
                "source_fact_occurrences_grounded":facts,"witness_tool_calls":len(witness(record)),
                "source_arithmetic_operations":record.get("source_arithmetic_operations",0),"scope_checks":record["scope_checks"],
                "adaptations":read_json(path/"fixtures/provenance.json")["adaptations"],"semantic_review":"source question, units, row/year/group scope and native answer checked; clarifications recorded; not independent human review"})
    assert len(selected)==28 and len(reserve)==12 and len(decisions)>=56
    design=read_json(DESIGN)
    old_families={id:f["primary_family"] for f in design["families"] for id in f["existing_packet_ids"]}
    core=read_json(ROOT/"selection.json"); reserved=read_json(RESERVES/"selection.json")
    for item in core["packets"]:
        if item["packet_id"] in old_families:item["primary_family"]=old_families[item["packet_id"]]
    families=Counter(p["primary_family"] for p in core["packets"])
    source_counts=Counter(p["source"] for p in core["packets"])
    assert families=={f["primary_family"]:f["total_target"] for f in design["families"]}
    assert source_counts=={s["source"]:s["total_target"] for s in design["source_targets"]}
    fingerprints={};groups={};source_ids=set();old_hashes={}
    for bank in (ROOT,RESERVES):
        for path in sorted((bank/"packs"/DOMAIN).iterdir()):
            provenance=read_json(path/"fixtures/provenance.json")
            key=(provenance["source"],str(provenance["source_id"]))
            assert key not in source_ids,(path.name,key);source_ids.add(key)
            group=(provenance["source"],provenance["document_group"])
            assert group not in groups,(path.name,groups.get(group));groups[group]=path.name
            # Ignore presentation IDs, so repeated tables cannot evade input dedup.
            for table in read_json(path/"public/tables.json")["tables"]:
                content={"columns":[c["header_path"] for c in table["columns"]],"rows":[r["values"] for r in table["rows"]]}
                digest=hashlib.sha256(json.dumps(content,sort_keys=True).encode()).hexdigest()
                assert digest not in fingerprints or fingerprints[digest]==path.name,(path.name,fingerprints.get(digest))
                fingerprints[digest]=path.name
    for path in (OLD/"packs"/DOMAIN).rglob("*"):
        if path.is_file():
            rel=path.relative_to(OLD);assert path.read_bytes()==(ROOT/rel).read_bytes(),str(rel)
            old_hashes[rel.as_posix()]=sha256_file(path)
    write_json(ROOT/"selection.json",core)
    design.update(status="materialized_deterministic_preparation; new28 model calibration pending",additional_packet_root=ROOT.relative_to(PROJECT).as_posix(),
                  reserve_packet_root=RESERVES.relative_to(PROJECT).as_posix(),reserve_packets=12,source_targets_provisional_until_semantic_inventory_review=False)
    write_json(DESIGN,design)
    write_json(REPORT/"candidate_profiles.json",profiles)
    audit={"core_packets":40,"new_packets":28,"reserves":12,"families":dict(families),"sources":dict(source_counts),
        "nonfinancial_public_statistics_and_wtq":source_counts["hitab"]+source_counts["wtq"],"financial_report_tasks":sum(source_counts[s] for s in ("finqa","tatqa","multihiertt")),
        "screened_decisions":len(decisions),"source_fact_grounding_pass":True,"source_graph_gold_and_witness_reproduction_pass":True,
        "unique_source_records":len(source_ids),"unique_table_context_groups":len(groups),"unique_table_fingerprints":len(fingerprints),
        "dedup_limit":"Exact source/context and normalized table dedup; report identity checked when recoverable, not a guarantee of company-year disjointness for anonymous upstream contexts",
        "existing12_files_byte_identical":len(old_hashes),"existing12_sha256":old_hashes,
        "pinned_source_files_sha256":source_hashes,
        "hosted_model_calls":0,"new28_backbone_calibration":"pending_user_run","release_readiness":"preparation only; model calibration and redistribution-license review pending"}
    write_json(REPORT/"cohort_audit.json",audit)
    CONFIGS.mkdir(exist_ok=True)
    for config in (PROJECT/"config/shared_environment/structured_reasoning_v2_2").glob("*.yaml"):
        value=config.read_text(encoding="utf-8").replace("data/RoutingBench/structured_reasoning_v2_2_pilot12_20261203",ROOT.relative_to(PROJECT).as_posix()).replace("runs/structured_data/v2_2_pilot_20261203","runs/structured_data/structured40_v2_2_20261203")
        (CONFIGS/config.name).write_text(value,encoding="utf-8")
    write_json(CONFIGS/"calibration_pilot8.json",{"packet_ids":PILOT_IDS,"selected_before_model_outcomes":True,
        "purpose":"Cover all five new requirement families and varied table/text/scope/branch primitives; assess progress, not router ranking", "baseline_episodes":16,
        "admission":"Do not require end-task pass for every packet; inspect correct intermediate progress and investigate schema/visibility/primitive failures before replacement"})
    lines=["# Structured40 v2.2 — danh sách cohort và dự phòng", "", "Ngày 2026-12-03. 12 cũ +28 mới; 12 dự phòng tách riêng. Đây là bank development/calibration, chưa là unseen test split.", "",
        "Family mô tả yêu cầu task, không gán next-role, số agent tối thiểu hoặc một workflow bắt buộc. Reference là một lời giải khả thi; cách giải ngắn đúng vẫn hợp lệ.", "",
        "| Packet | Nguồn / split / ID | Yêu cầu chính | Task công khai |", "|---|---|---|---|"]
    for bank,items in ((ROOT,core["packets"]),(RESERVES,reserved["packets"])):
        if bank==RESERVES:lines.extend(["", "## 12 dự phòng — không nằm trong packs của cohort40", "", "| Packet | Nguồn / split / ID | Yêu cầu chính | Task công khai |", "|---|---|---|---|"])
        for item in items:
            pack=bank/"packs"/DOMAIN/item["packet_id"];q=read_json(pack/"public/task.json")["question"].replace("|","/").replace("\n"," ")
            lines.append(f"| {item['packet_id']} | {item['source']} / {item.get('split','see provenance')} / `{item['source_id']}` | {item['primary_family']} | {q} |")
    lines.extend(["", "Dự phòng không tự động tương đương packet bị thay. Khi thay phải kiểm lại family, topic/source quota, độ trùng dữ liệu và toàn bộ deterministic audit; ghi quyết định trước canonical runs.", "",
        "Tất cả source snapshots/revisions, original QA, gold, requirement graph, reference actions và LICENSE nằm trong từng pack. Không đưa private/fixtures vào runtime workspace hoặc router prompt.", "",
        "Các nguồn financial report cần kiểm quyền phân phối dữ liệu gốc; MIT của repository không tự chứng minh quyền đối với tài liệu nguồn. TAT-QA reserve12 giữ ký tự tiền tệ lỗi từ upstream, nhưng số liệu liên quan nguyên vẹn và output unit million được khai báo rõ."])
    (PROJECT/"docs/structured40_v2_2_packet_inventory_vi.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    for bank,label in ((ROOT,"cohort40"),(RESERVES,"reserve12")):
        (bank/"README.md").write_text(f"# Structured reasoning v2.2 {label}\n\nPrepared 2026-12-03. Source-based task requirements; no prescribed role sequence.\n\nSee docs/structured40_v2_2_packet_inventory_vi.md and docs/structured40_v2_2_handoff_vi.md in the repository.\n\nDeterministic audit is separate from Qwen3.5-9B model calibration, which is pending user execution. This is not yet an HF redistribution release.\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in audit.items() if k!="existing12_sha256"},ensure_ascii=False,indent=2))


if __name__=="__main__":review()
