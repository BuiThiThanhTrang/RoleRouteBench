"""Preparation-only source adapters and arithmetic graph compiler for cohort40."""
from __future__ import annotations

import ast
from collections import Counter
from decimal import Decimal, localcontext
import json
from pathlib import Path
import re
from zipfile import ZipFile

from routing_benchmark.v4.execution.adapters.common import read_json
from routing_benchmark.v4.execution.adapters import table_qa as qa
from routing_benchmark.v4.execution.adapters.table_qa_v2 import numeric_text, NUMBER_PATTERN
from scripts.build_structured_reasoning_v2 import normalized_table, docs, TableHTML
from scripts.build_structured_table_qa import table_from_rows, hierarchy_paths

PROJECT = Path(__file__).resolve().parents[1]
SOURCES = PROJECT / "data/RoutingBench/structured_reasoning_sources_20261202"


def number(value):
    try:
        item = qa.typed_cell(numeric_text(str(value)))
        return qa.decimal_value(item["value"]) if item["type"] == "number" else None
    except (ValueError, ArithmeticError):
        return None


def literal(value, origin=None):
    return {"value": str(value), **({"origin": origin} if origin else {})}


def operation(op, args):
    # Collapse associative sums/products, but retain meaningful independent branches.
    if op in ("add", "multiply"):
        args = [x for a in args for x in (a["args"] if a.get("op") == op else [a])]
    return {"op": op, "args": args}


def evaluate(node):
    if "value" in node:
        return Decimal(node["value"])
    values = [evaluate(x) for x in node["args"]]
    op = node["op"]
    if op == "add": return sum(values)
    if op == "subtract": return values[0] - values[1]
    if op == "divide": return values[0] / values[1]
    if op == "mean": return sum(values) / len(values)
    if op == "min": return min(values)
    if op == "max": return max(values)
    value = Decimal(1)
    for item in values: value *= item
    return value


def leaves(node):
    return [node] if "value" in node else [x for a in node["args"] for x in leaves(a)]


def graph_nodes(node):
    result = {}
    def visit(n):
        if "op" in n:
            for a in n["args"]: visit(a)
            result[json.dumps(n, sort_keys=True)] = n
    visit(node)
    return list(result.values())


class Sources:
    def __init__(self):
        self.finqa = read_json(SOURCES / "finqa/dev.json")
        self.tatqa = {"dev": read_json(SOURCES / "tatqa/dev.json"), "train": read_json(
            PROJECT / "data/RoutingBench/structured_reasoning_sources_20261203/tatqa_train.json")}
        self.multi = read_json(SOURCES / "multihiertt/dev.json")
        self.hitab_archive = PROJECT / ".cache/routingbench_v4/table_qa/hitab.zip"
        with ZipFile(self.hitab_archive) as archive:
            self.hitab = {s: [json.loads(x) for x in archive.read(f"HiTab-main/data/{s}_samples.jsonl").splitlines()]
                          for s in ("train", "dev", "test")}
        self.tables = ZipFile(PROJECT / ".cache/routingbench_v4/table_qa/hitab_tables.zip")

    @staticmethod
    def table_origins(tables):
        return [(number(cell), {"kind": "table", "table_id": t["table_id"], "row_id": r["id"], "column": c})
                for t in tables for r in t["rows"] for c, cell in r["values"].items() if number(cell) is not None]

    @staticmethod
    def text_origins(documents):
        return [(number(m.group()), {"kind": "text", "document_id": d["document_id"], "paragraph_id": p["id"],
                                   "quote": m.group().strip()})
                for d in documents["documents"] for p in d["paragraphs"] for m in NUMBER_PATTERN.finditer(p["text"])]

    def bind(self, value, record, *, constant=False):
        value = Decimal(str(value))
        if constant:
            return literal(value, {"kind": "constant", "reason": "source formula cardinality, scaling or explicitly stated question constant"})
        candidates = record["origins"]
        for n, origin in candidates:
            if n == value: return literal(value, origin)
        for n, origin in candidates:
            if n == -value and value != 0:
                return operation("multiply", [literal(n, origin), literal(-1, {"kind": "constant", "reason": "sign conversion"})])
        if value in (0, 1, 2, 3, 4, 5, 7, 8, 100, 1000, 1000000):
            return literal(value, {"kind": "constant", "reason": "formula cardinality/scaling; manually reviewed"})
        raise ValueError(f"Operand {value} absent from complete public input")

    def arithmetic(self, expression, record, *, cell_resolver=None):
        expression = re.sub(r"(?<=\d),(?=\d)", "", expression.strip().lstrip("="))
        expression = re.sub(r"(\d+(?:\.\d+)?)%", r"(\1/100)", expression)
        expression = re.sub(r"([A-Z]+\d+):([A-Z]+\d+)", r'RANGE("\1","\2")', expression)
        expression = expression.replace("+0)", ")")
        def visit(n):
            if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
                return self.bind(str(n.value), record)
            if isinstance(n, ast.Name) and cell_resolver:
                return cell_resolver(n.id)
            if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
                return visit(n.operand) if isinstance(n.op, ast.UAdd) else operation("multiply", [visit(n.operand), literal(-1)])
            if isinstance(n, ast.BinOp):
                operators = {ast.Add: "add", ast.Sub: "subtract", ast.Mult: "multiply", ast.Div: "divide"}
                if type(n.op) not in operators: raise ValueError("Unsupported arithmetic operator")
                # An average's cardinality is not a retrieved text fact, even
                # if the same small number appears incidentally in a paragraph.
                def terms(expr):
                    return terms(expr.left)+terms(expr.right) if isinstance(expr,ast.BinOp) and isinstance(expr.op,ast.Add) else 1
                if (isinstance(n.op,ast.Div) and isinstance(n.right,ast.Constant)
                    and isinstance(n.right.value,(int,float)) and terms(n.left)>1
                    and n.right.value==terms(n.left)):
                    return operation("divide",[visit(n.left),self.bind(str(n.right.value),record,constant=True)])
                return operation(operators[type(n.op)], [visit(n.left), visit(n.right)])
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                if n.func.id == "RANGE" and cell_resolver:
                    start, end = [a.value for a in n.args]
                    names = expand_range(start, end)
                    return [cell_resolver(x) for x in names]
                functions = {"SUM": "add", "AVERAGE": "mean", "MIN": "min", "MAX": "max", "VALUE": None}
                if n.func.id not in functions: raise ValueError("Unsupported source function")
                args = [v for a in n.args for v in (lambda x: x if isinstance(x, list) else [x])(visit(a))]
                if len(args) == 1: return args[0]
                return operation(functions[n.func.id], args)
            raise ValueError("Unsupported source arithmetic syntax")
        return visit(ast.parse(expression, mode="eval").body)

    def program(self, program, record):
        steps = []
        matches = re.findall(r"(add|subtract|multiply|divide)\(([^()]*)\)", program)
        if len(matches) != program.count("("): raise ValueError("Unsupported source program operation")
        for op, raw in matches:
            args = []
            for token in raw.split(","):
                token = token.strip()
                if token.startswith("#"): args.append(steps[int(token[1:])])
                elif token.startswith("const_"):
                    value = token[6:].replace("m1", "-1")
                    args.append(self.bind(value, record, constant=True))
                else: args.append(self.bind(token.rstrip("%"), record))
            steps.append(operation(op, args))
        if not steps: raise ValueError("Empty program")
        return steps[-1]

    def load(self, spec):
        source, split, index = spec["source"], spec["split"], spec["source_index"]
        result = {**spec, "adaptations": [], "scope_checks": []}
        if source == "hitab": return self.load_hitab(spec)
        if source == "finqa":
            raw = self.finqa[index]
            assert raw["id"] == spec["source_id"]
            header_rows=spec.get("table_header_rows",1)
            table=normalized_table(raw["table"])
            if not header_rows:
                from scripts.build_structured_table_qa import labels
                table=table_from_rows(labels(spec["column_names"]),[[numeric_text(c) for c in row] for row in raw["table"]])
                for row,original in zip(table["rows"],raw["table"]):row["raw_values"]={f"c{i+1}":c for i,c in enumerate(original)}
                result["adaptations"].append("Source first row is data, not a header; retained all rows with generic reviewed axis labels")
            result.update(question=raw["qa"]["question"], tables=[table],
                          documents=docs(raw["pre_text"] + raw["post_text"]), upstream=raw,
                          document_group=raw["filename"], source_answer=raw["qa"]["answer"], license="MIT")
            result["origins"] = self.table_origins(result["tables"]) + self.text_origins(result["documents"])
            # Numeric coincidences in other rows are not valid scope evidence.
            # Prefer the author's relevant rows/paragraphs before fallback input.
            relevant_rows={"r"+str(int(key[6:])+1-header_rows) for key in raw["qa"].get("gold_inds",{}) if key.startswith("table_")}
            relevant_text={"p"+str(int(key[5:])+1) for key in raw["qa"].get("gold_inds",{}) if key.startswith("text_")}
            result["origins"].sort(key=lambda pair:0 if (
                pair[1].get("row_id") in relevant_rows or pair[1].get("paragraph_id") in relevant_text) else 1)
            result["expressions"] = [self.program(raw["qa"]["program"], result)]
            result["source_executable_answer"] = str(raw["qa"]["exe_ans"])
        elif source == "tatqa":
            raw = self.tatqa[split][index]
            q = next(q for q in raw["questions"] if q["uid"] == spec["source_id"])
            result.update(question=q["question"], tables=[normalized_table(raw["table"]["table"], retain_headers=True)],
                          documents=docs([p["text"] for p in sorted(raw["paragraphs"], key=lambda p: p["order"])]),
                          upstream=raw, document_group=raw["table"]["uid"], source_answer=q["answer"],
                          license="upstream_repository_MIT; dataset_license_review_pending", unit=spec.get("unit") or ("%" if q["scale"] == "percent" else q["scale"]))
            result["origins"] = self.table_origins(result["tables"]) + self.text_origins(result["documents"])
            result["expressions"] = [self.arithmetic(q["derivation"], result)]
            result["derivation"] = q["derivation"]
        else:
            raw = self.multi[index]
            assert raw["uid"] == spec["source_id"]
            tables = []
            for i, html in enumerate(raw["tables"]):
                parser = TableHTML(); parser.feed(html)
                tables.append(normalized_table(parser.matrix(), table_id=f"table{i}", retain_headers=True))
            result.update(question=raw["qa"]["question"], tables=tables, documents=docs(raw["paragraphs"]),
                          upstream=raw, document_group=raw["uid"], source_answer=raw["qa"]["answer"], license="MIT")
            evidence_origins = []
            for key in raw["qa"]["table_evidence"]:
                ti, row, col = map(int, key.split("-"))
                table = tables[ti]
                origin = {"kind": "table", "table_id": table["table_id"], "row_id": f"r{row+1}", "column": f"c{col+1}"}
                value = number(table["rows"][row]["values"].get(f"c{col+1}"))
                if value is None: raise ValueError(f"Annotated cell {key} is nonnumeric after span expansion")
                evidence_origins.append((value, origin))
            result["origins"] = evidence_origins + self.table_origins(tables) + self.text_origins(result["documents"])
            result["annotated_evidence"] = evidence_origins
            if spec.get("scope"):
                scope = spec["scope"]
                controls = []
                for key, year in zip(scope["keys"], scope["years"]):
                    ti, row, col = map(int, key.split("-"))
                    value = number(tables[ti]["rows"][row]["values"][f"c{col+1}"])
                    assert value is not None
                    description = raw["table_description"][key]
                    assert str(year) in description, (key, year, description)
                    controls.append({"year":year,"value":str(value),"origin":{"kind":"table","table_id":f"table{ti}","row_id":f"r{row+1}","column":f"c{col+1}"},"source_description":description})
                if scope["operation"] in ("min","max"):
                    extreme = (min if scope["operation"]=="min" else max)(Decimal(x["value"]) for x in controls)
                    chosen = [x["year"] for x in controls if Decimal(x["value"])==extreme]
                else:
                    chosen = [x["year"] for x in controls if Decimal(x["value"])>Decimal(str(scope["threshold"]))]
                assert chosen==scope["expected_years"], (chosen,scope)
                result["scope_checks"]=[{**scope,"controls":controls,"actual_selected_years":chosen,"uses_answer_gold":False}]
            result["expressions"] = [self.program(raw["qa"]["program"], result)]
        return result

    def load_hitab(self, spec):
        raw = self.hitab[spec["split"]][spec["source_index"]]
        assert raw["id"] == spec["source_id"]
        source = json.loads(self.tables.read(f"tables/hmt/{raw['table_id']}.json"))
        matrix = [[c["value"] for c in r] for r in source["data"]]
        columns = hierarchy_paths(source["top_root"], len(matrix[0]))
        rows = hierarchy_paths(source["left_root"], len(matrix))
        depth = max(map(len, rows))
        table = table_from_rows([[f"Row label level {i+1}"] for i in range(depth)] + columns,
                               [r + [None] * (depth-len(r)) + v for r, v in zip(rows, matrix)],
                               row_paths=rows, title=source["title"])
        result = {**spec, "question": raw["question"], "tables": [table], "documents": {"documents": []},
                  "upstream": {**raw, "source_table": source}, "document_group": raw["table_id"],
                  "source_answer": raw["answer"], "license": "Computational Use of Data Agreement v1.0",
                  "adaptations": [], "scope_checks": [], "depth": depth}
        offsets = infer_hitab_offsets(raw, matrix, rows, columns)
        result["coordinate_offsets"] = offsets
        def resolve(name):
            position = raw["reference_cells_map"].get(name)
            if position:
                r, c = ast.literal_eval(position)
            else:
                # Source Excel positions use a constant offset relative to the
                # annotation grid, inferred from explicit aliases, never gold.
                base = next(iter(raw["reference_cells_map"]))
                br, bc = ast.literal_eval(raw["reference_cells_map"][base])
                er, ec = excel_position(base); nr, nc = excel_position(name)
                r, c = br + nr-er, bc + nc-ec
            row, col = r-offsets[0], c-offsets[1]
            if not (0 <= row < len(matrix) and 0 <= col < len(matrix[0])):
                raise ValueError(f"Reference {name} points to a header, not a numeric data cell")
            value = number(matrix[row][col])
            if value is None: raise ValueError(f"Nonnumeric source reference {name}")
            return literal(value, {"kind": "table", "table_id": "table", "row_id": f"r{row+1}", "column": f"c{depth+col+1}"})
        result["origins"] = self.table_origins([table])
        result["cell_resolver"] = resolve
        if raw["table_id"] in ("432", "1028"):
            result["expressions"] = []
            result["special"] = "municipality_filters" if raw["table_id"] == "432" else "negative_count"
        else:
            result["expressions"] = [self.arithmetic(str(f), result, cell_resolver=resolve) for f in raw["answer_formulas"]]
        return result


def excel_position(name):
    letters, row = re.fullmatch(r"([A-Z]+)(\d+)", name).groups()
    col = 0
    for c in letters: col = col*26 + ord(c)-64
    return int(row)-1, col-1


def expand_range(start, end):
    ar, ac = excel_position(start); br, bc = excel_position(end)
    def name(r, c):
        letters = ""; c += 1
        while c: c, rem = divmod(c-1, 26); letters = chr(65+rem)+letters
        return letters+str(r+1)
    return [name(r,c) for r in range(ar,br+1) for c in range(ac,bc+1)]


def infer_hitab_offsets(record, matrix, rows, columns):
    quantities = [(ast.literal_eval(pos), number(value)) for group in record["linked_cells"]["quantity_link"].values()
                  for pos, value in group.items() if number(value) is not None]
    possibilities = []
    if quantities:
        for ro in range(9):
            for co in range(7):
                if all(0 <= r-ro < len(matrix) and 0 <= c-co < len(matrix[0]) and number(matrix[r-ro][c-co]) == v
                       for (r,c),v in quantities): possibilities.append((ro,co))
    else:
        row_offsets, col_offsets = [], []
        for group in record["linked_cells"]["entity_link"]["left"].values():
            for pos, value in group.items():
                matches = [i for i,path in enumerate(rows) if str(value).casefold() in [str(x).casefold() for x in path]]
                if len(matches)==1: row_offsets.append(ast.literal_eval(pos)[0]-matches[0])
        for group in record["linked_cells"]["entity_link"]["top"].values():
            for pos, value in group.items():
                matches = [i for i,path in enumerate(columns) if str(value).casefold() in [str(x).casefold() for x in path]]
                if len(matches)==1: col_offsets.append(ast.literal_eval(pos)[1]-matches[0])
        if row_offsets and col_offsets:
            possibilities = [(Counter(row_offsets).most_common(1)[0][0],Counter(col_offsets).most_common(1)[0][0])]
    if len(possibilities)!=1: raise ValueError(f"Nonunique/invalid annotation-grid mapping: {possibilities}")
    return possibilities[0]
