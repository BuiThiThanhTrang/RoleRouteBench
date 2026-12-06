"""Build the public-source, router-outcome-independent Table/Text QA pilot."""
from __future__ import annotations

import argparse
import copy
from dataclasses import replace
from decimal import Decimal
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from routing_benchmark.v4.artifacts.manifest import validate_artifact_pack
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.domain_packets.builder import _Writer
from routing_benchmark.v4.execution.adapters.table_qa import typed_cell, decimal_value
from routing_benchmark.v4.execution.adapters.table_qa_v2 import ADAPTER_ID, numeric_text
from routing_benchmark.v4.execution.adapters.common import read_json, write_json
from scripts.build_structured_table_qa import table_from_rows, labels

SOURCES = PROJECT / "data/RoutingBench/structured_reasoning_sources_20261202"
OUTPUT = PROJECT / "data/RoutingBench/structured_reasoning_v2_pilot12_20261202"
LEGACY = PROJECT / "data/RoutingBench/structured_table_qa_v1_40/packs/structured_data_processing"
DOMAIN = "structured_data_processing"


class TableHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.row, self.parts, self.attrs = [], None, None, {}

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.parts, self.attrs = [], dict(attrs)
        elif tag == "br" and self.parts is not None:
            self.parts.append(" ")

    def handle_data(self, data):
        if self.parts is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.parts is not None:
            text = " ".join("".join(self.parts).split())
            span = lambda name: max(1, min(int(self.attrs.get(name, "1")), 50))
            self.row.append((text, span("rowspan"), span("colspan")))
            self.parts = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def matrix(self):
        occupied = {}
        for r, row in enumerate(self.rows):
            c = 0
            for text, rowspan, colspan in row:
                while (r, c) in occupied:
                    c += 1
                for dr in range(rowspan):
                    for dc in range(colspan):
                        occupied[r + dr, c + dc] = text
                c += colspan
        width = max(c for _, c in occupied) + 1
        height = max(r for r, _ in occupied) + 1
        return [[occupied.get((r, c), "") for c in range(width)] for r in range(height)]


def normalized_table(matrix, *, table_id="table", retain_headers=False):
    width = max(map(len, matrix))
    padded = [row + [""] * (width - len(row)) for row in matrix]
    headers = labels(padded[0])
    if retain_headers:
        headers = [list(dict.fromkeys(str(row[c]).strip() for row in padded[:2] if str(row[c]).strip()))
                   or [f"Column {c+1}"] for c in range(width)]
    raw = padded if retain_headers else padded[1:]
    table = table_from_rows(headers, [[numeric_text(x) for x in row] for row in raw])
    table["table_id"] = table_id
    for row, original in zip(table["rows"], raw):
        row["raw_values"] = {f"c{i+1}": value for i, value in enumerate(original)}
    return table


def docs(paragraphs):
    return {"documents": [{"document_id": "context", "title": "Original report context",
                           "paragraphs": [{"id": f"p{i+1}", "text": x} for i, x in enumerate(paragraphs)]}]}


def action(tool, arguments, bind=None):
    return {"tool": tool, "arguments": arguments, **({"bind": bind} if bind else {})}


def lookup(table, row, column, bind):
    return action("analyze_table", {"table_id": table, "operation": "lookup", "column": column, "row_ids": [row]}, bind)


def calc(op, operands, bind=None, **extra):
    return action("calculate", {"operation": op, "operands": [
        {"artifact_id": "$" + x, "index": 0} if isinstance(x, str) and x.isalpha() else {"value": x}
        for x in operands], **extra}, bind)


def find_cell(table, value):
    wanted = decimal_value(value)
    for row in table["rows"]:
        for column, cell in row["values"].items():
            try:
                if decimal_value(cell) == wanted:
                    return row["id"], column
            except ValueError:
                pass
    raise ValueError(f"Reference operand {value} missing from public table {table['table_id']}")


def numeric_gold(value, unit=None, tolerance="0"):
    return {"answer": [{"type": "number", "value": str(value), **({"unit": unit} if unit else {})}],
            "order": "sequence", "absolute_tolerance": tolerance}


def verify_program(program):
    """Independent arithmetic-only source witness interpreter; no eval."""
    values = []
    for op, raw in re.findall(r"(add|subtract|multiply|divide)\(([^()]*)\)", program):
        operands = []
        for token in raw.split(","):
            token = token.strip()
            if token.startswith("#"):
                operands.append(values[int(token[1:])])
            elif token.startswith("const_"):
                operands.append(decimal_value(token[6:].replace("m1", "-1")))
            else:
                operands.append(decimal_value(token))
        a, b = operands
        values.append({"add": lambda: a+b, "subtract": lambda: a-b,
                       "multiply": lambda: a*b, "divide": lambda: a/b}[op]())
    if not values:
        raise ValueError("No supported source reference program")
    return values[-1]


def candidates():
    records = []
    # Reused controls retain their original answers/instructions and source identity.
    for old, requirement, args in [
        ("tableqa-wtq-nu-1", "direct_lookup", {"table_id": "table", "operation": "lookup", "column": "c3", "row_ids": ["r2"], "submit": True}),
        ("tableqa-wtq-nu-22", "filter_aggregate", None),
        ("tableqa-hitab-100", "hierarchical_lookup", {"table_id": "table", "operation": "lookup", "column": "c3", "row_ids": ["r4"], "unit": "%", "submit": True}),
        ("tableqa-hitab-1113", "compare_header_groups", {"table_id": "table", "operation": "argmax", "columns": ["c5", "c8", "c11"], "row_ids": ["r1"], "submit": True}),
    ]:
        folder = LEGACY / old
        source = read_json(folder / "private/source.json")
        steps = [action("analyze_table", args)] if args else [
            action("select_evidence", {"table_id": "table", "columns": ["c6"], "filters": [{"column": "c3", "op": "eq", "value": "Belgium"}]}, "scope"),
            action("analyze_table", {"table_id": "table", "operation": "sum", "column": "c6", "selection_id": "$scope", "submit": True}),
        ]
        records.append({"source": "wtq" if "wtq" in old else "hitab", "source_id": source["source_id"],
                        "question": read_json(folder / "public/task.json")["question"], "tables": read_json(folder / "public/tables.json")["tables"],
                        "documents": {"documents": []}, "gold": read_json(folder / "private/answer.json"),
                        "upstream": source, "requirement": requirement, "steps": steps,
                        "adaptations": ["Reused control from TableQA40; same task/answer, new v2 contract"],
                        "license": read_json(folder / "manifest.json")["license"], "document_group": source["table_member"]})

    finqa = read_json(SOURCES / "finqa/dev.json")
    for index, requirement, final_value, unit, tolerance in [
        (1, "percentage_from_baseline", "93.5", "%", "0.05"),
        (2, "part_to_total_percentage", "24.69", "%", "0.005"),
        (14, "projected_amount", "2057", "million", "0"),
        (20, "period_average", "44.8", "million", "0.05"),
    ]:
        rec = finqa[index]
        value = verify_program(rec["qa"]["program"])
        if abs(value - decimal_value(rec["qa"]["exe_ans"])) > Decimal("0.00001"):
            raise ValueError("Source program differs from source executable gold")
        table = normalized_table(rec["table"])
        if index == 1:
            steps = [lookup("table", "r6", "c2", "a"), lookup("table", "r1", "c2", "b"),
                     calc("subtract", ["a", "b"], "delta"), calc("divide", ["delta", "b"], "ratio"),
                     calc("multiply", ["ratio", 100], submit=True, unit="%", round_digits=1)]
        elif index == 2:
            steps = [lookup("table", "r3", "c5", "a"), lookup("table", "r5", "c5", "b"),
                     calc("divide", ["a", "b"], "ratio"),
                     calc("multiply", ["ratio", 100], submit=True, unit="%", round_digits=2)]
        elif index == 14:
            steps = [lookup("table", "r4", "c2", "a"), lookup("table", "r4", "c3", "b"),
                     calc("subtract", ["a", "b"], "delta"),
                     calc("add", ["delta", "a"], submit=True, unit="million")]
        else:
            steps = [lookup("table", "r1", "c2", "a"), lookup("table", "r5", "c2", "b"),
                     calc("multiply", ["a", 4], "subtotal"), calc("add", ["subtotal", "b"], "total"),
                     calc("divide", ["total", 5], submit=True, unit="million", round_digits=1)]
        records.append({"source": "finqa", "source_id": rec["id"], "question": rec["qa"]["question"] +
                        (f" Return a percentage with unit %, rounded to {1 if index == 1 else 2} decimal places." if unit == "%" else
                         " Return the amount with unit million."), "tables": [table],
                        "documents": docs(rec["pre_text"] + rec["post_text"]), "gold": numeric_gold(final_value, unit, tolerance),
                        "upstream": rec, "requirement": requirement, "steps": steps, "license": "MIT",
                        "document_group": rec["filename"],
                        "adaptations": ["Normalize whole numeric cells; preserve raw_values", "Make answer unit/rounding explicit; preserve question semantics"]})

    tatqa = read_json(SOURCES / "tatqa/dev.json")
    for index, qid, requirement in [
        (0, "23801627-ff77-4597-8d24-1c99e2452082", "text_span"),
        (4, "348d031d-73ab-4b35-af46-998cfef25775", "table_percentage_signed_values"),
    ]:
        rec = tatqa[index]
        q = next(q for q in rec["questions"] if q["uid"] == qid)
        if index == 0:
            gold = {"answer": [typed_cell(q["answer"][0])], "order": "sequence"}
            steps = [action("select_text", {"document_id": "context", "paragraph_ids": ["p2"], "quotes": [q["answer"][0]]}, "quote"),
                     action("submit_answer", {"answer": gold["answer"], "evidence_ids": ["$quote"]})]
            question = q["question"]
        else:
            gold = numeric_gold(q["answer"], "%", "0.05")
            steps = [lookup("table", "r6", "c2", "a"), lookup("table", "r6", "c3", "b"),
                     calc("subtract", ["a", "b"], "delta"), calc("divide", ["delta", "b"], "ratio"),
                     calc("multiply", ["ratio", 100], submit=True, unit="%", round_digits=1)]
            question = q["question"] + " Return a percentage with unit %, rounded to one decimal place."
        records.append({"source": "tatqa", "source_id": qid, "question": question,
                        "tables": [normalized_table(rec["table"]["table"], retain_headers=True)],
                        "documents": docs([x["text"] for x in sorted(rec["paragraphs"], key=lambda p: p["order"])]),
                        "gold": gold, "upstream": rec, "requirement": requirement, "steps": steps,
                        "license": "upstream_repository_MIT; dataset_license_review_pending",
                        "document_group": rec["table"]["uid"],
                        "adaptations": ["Retain all original table rows, including heading rows", "Expose scale/rounding in output requirements"]})

    multi = read_json(SOURCES / "multihiertt/dev.json")
    for index, requirement, operands, op, unit, digits in [
        (8, "cross_table_ratio", [(1, "32.7"), (0, "95")], "divide", None, 5),
        (10, "cross_table_average", [(2, "8755"), (1, "52")], "add", "million", 1),
    ]:
        rec = multi[index]
        matrices, tables = [], []
        for i, html in enumerate(rec["tables"]):
            parser = TableHTML()
            parser.feed(html)
            matrices.append(parser.matrix())
            tables.append(normalized_table(matrices[-1], table_id=f"table{i}", retain_headers=True))
        if abs(verify_program(rec["qa"]["program"]) - decimal_value(rec["qa"]["answer"])) > Decimal("0.000005"):
            raise ValueError("MultiHiertt source program/gold disagreement")
        steps = []
        for label, (table_index, number) in zip(("a", "b"), operands):
            row, column = find_cell(tables[table_index], number)
            steps.append(lookup(f"table{table_index}", row, column, label))
        if index == 8:
            steps.append(calc(op, ["a", "b"], submit=True, round_digits=digits))
        else:
            steps += [calc(op, ["a", "b"], "total"), calc("divide", ["total", 2], submit=True, unit=unit, round_digits=digits)]
        records.append({"source": "multihiertt", "source_id": rec["uid"],
                        "question": rec["qa"]["question"] + (f" Use unit {unit}." if unit else " Return a ratio, not a percentage.") +
                        f" Round to {digits} decimal places.", "tables": tables, "documents": docs(rec["paragraphs"]),
                        "gold": numeric_gold(rec["qa"]["answer"], unit, "0.000005" if index == 8 else "0.05"),
                        "upstream": rec, "requirement": requirement, "steps": steps,
                        "license": "MIT", "document_group": rec["uid"],
                        "adaptations": ["Expand HTML row/column spans and retain all rows and raw values",
                                        "Stable table0-based IDs match source references; typed unit/rounding explicit"]})
    return records


def build(output):
    if output.exists():
        raise FileExistsError("Use a new output; do not overwrite an existing cohort")
    lock = read_json(SOURCES / "source_lock.json")
    for source in lock:
        for name, record in source["files"].items():
            if sha256_file(SOURCES / source["source"] / name) != record["sha256"]:
                raise ValueError("Pinned source input changed")
    selected = candidates()
    assert len(selected) == 12
    assert len({(x["source"], x["document_group"]) for x in selected}) == 12
    index = []
    with TemporaryDirectory(prefix=".structured-v2-", dir=output.parent) as temporary:
        stage = Path(temporary) / "bank"
        for number, rec in enumerate(selected, 1):
            packet = f"structuredv2-{number:02}-{rec['source']}"
            steps = rec["steps"] + [action("verify_answer", {})]
            source_lock = next((x for x in lock if x["source"] == rec["source"]), None)
            provenance = {"source": rec["source"], "source_id": rec["source_id"], "document_group": rec["document_group"],
                          "source_lock": source_lock or {k: rec["upstream"].get(k) for k in (
                              "repository", "revision", "archive_sha256", "split", "table_member")},
                          "adaptations": rec["adaptations"],
                          "selected_without_router_outcomes": True, "requirement_tag": rec["requirement"],
                          "pilot_status": "development_calibration; not unseen holdout",
                          "license_scope": "upstream repository license; publication review remains separate"}
            writer = _Writer(stage / "packs" / DOMAIN / packet)
            contract = {
                "adapter_id": ADAPTER_ID, "contract_version": "structured_reasoning.v2",
                "inputs": "Immutable public tables and complete report text; no private reference access",
                "answer_format": "typed_value_list_v1", "budget": 12,
                "facts": "Independent facts stay fresh on unchanged input; answer/verification track the current candidate",
                "readers": "inspect_table, inspect_text and read_artifact with offsets; no host file paths",
                "numeric_cells": "Numbers normalized, raw_values preserved; percent cells use percentage points",
                "constants": "calculate permits explicit numeric constants; users must choose scope/operation from public evidence",
                "completion": "Fresh public verification plus router STOP; independent gold evaluation reported separately",
            }
            payloads = [
                ("public/task.json", {"question": rec["question"], "answer_format": "typed_value_list_v1"}, "public"),
                ("public/tables.json", {"tables": rec["tables"]}, "public"),
                ("public/documents.json", rec["documents"], "public"),
                ("public/execution_contract.json", contract, "public"),
                ("private/answer.json", rec["gold"], "private"),
                ("private/source.json", rec["upstream"], "private"),
                ("private/reference_actions.json", {"steps": steps}, "private"),
                ("fixtures/provenance.json", provenance, "fixture"),
            ]
            for name, value, visibility in payloads:
                writer.add(name, json.dumps(value, ensure_ascii=False, indent=2) + "\n", visibility)
            if rec["source"] in ("wtq", "hitab"):
                with ZipFile(PROJECT / f".cache/routingbench_v4/table_qa/{rec['source']}.zip") as archive:
                    member = "WikiTableQuestions-master/LICENSE" if rec["source"] == "wtq" else "HiTab-main/LICENSE"
                    license_bytes = archive.read(member)
            else:
                license_bytes = (SOURCES / rec["source"] / "LICENSE").read_bytes()
            writer.add("fixtures/LICENSE", license_bytes, "fixture")
            manifest = writer.manifest(packet_id=packet, domain=DOMAIN, task=rec["question"], adapter_id=ADAPTER_ID,
                                       source_type=rec["source"], license_name=rec["license"],
                                       execution_readiness="pending_runtime_verification",
                                       metadata={"source_id": rec["source_id"], "development_pilot": True})
            write_json(writer.pack_dir / "manifest.json", replace(manifest, generator_version="structured-reasoning.v2.20261202").to_dict())
            assert validate_artifact_pack(writer.pack_dir)["valid"]
            index.append({"packet_id": packet, "source": rec["source"], "source_id": rec["source_id"],
                          "document_group": rec["document_group"], "requirement_tag": rec["requirement"],
                          "reference_tool_calls": len(steps), "tables": len(rec["tables"]),
                          "paragraphs": sum(len(x["paragraphs"]) for x in rec["documents"]["documents"]),
                          "manifest_sha256": sha256_file(writer.pack_dir / "manifest.json")})
        write_json(stage / "selection.json", {
            "version": "structured-reasoning-v2-pilot12-20261202", "packets": index, "source_lock": lock,
            "selection_policy": "Inspected public source requirements and executable references; no router outcome/trajectory-diversity gate",
            "readiness": "pending_deterministic_check", "backbone_calibration": "pending_user_run",
            "human_review": "pending", "routing_labels": "pending",
        })
        stage.rename(output)
    print(f"Built {len(index)} v2 pilot packets at {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    build(args.output)
