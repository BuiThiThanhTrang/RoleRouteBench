"""Table/text QA with immutable evidence and composable arithmetic artifacts."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import json
from pathlib import Path
import re
import shutil

import jsonschema

from . import table_qa as v1
from .common import read_json, write_json
from ...artifacts.manifest import load_manifest
from ...artifacts.schema import sha256_file
from ..base import EnvironmentHandle, ToolResult, has_all_domain_tools

ADAPTER_ID = "structured_data.table_qa.v2"
PUBLIC_FILES = {"public/task.json", "public/tables.json", "public/documents.json", "public/execution_contract.json"}
REF = {"type": "string", "minLength": 1, "maxLength": 100}
OPERAND = {"oneOf": [
    {"type": "object", "additionalProperties": False, "required": ["artifact_id", "index"],
     "properties": {"artifact_id": REF, "index": {"type": "integer", "minimum": 0, "maximum": 10000}}},
    {"type": "object", "additionalProperties": False, "required": ["value"],
     "properties": {"value": {"type": ["number", "string"]}}},
]}
TOOLS = {
    **v1.TOOLS,
    "inspect_text": v1.tool("inspect_text", "Read up to three public paragraphs. Offset is zero-based; use read_artifact for clipped content.", {
        "document_id": REF, "offset": {"type": "integer", "minimum": 0},
    }, ("document_id",)),
    "select_text": v1.tool("select_text", "Select public paragraphs. Optional quotes must be exact substrings. Output answer values can be used by calculate via artifact_id/index.", {
        "document_id": REF, "paragraph_ids": v1.IDS,
        "quotes": {"type": "array", "items": {"type": "string", "minLength": 1, "maxLength": 1600}, "minItems": 1, "maxItems": 10},
    }, ("document_id", "paragraph_ids")),
    "calculate": v1.tool("calculate", "Compute from fresh artifact answer values and explicit numeric constants. Each artifact operand uses its zero-based answer index. Cite evidence for the calculation. Optionally submit the result.", {
        "operation": {"enum": ["add", "subtract", "multiply", "divide", "mean", "min", "max"]},
        "operands": {"type": "array", "items": OPERAND, "minItems": 2, "maxItems": 25},
        "evidence_ids": v1.IDS, "unit": v1.TEXT, "submit": {"type": "boolean"},
        "round_digits": {"type": "integer", "minimum": 0, "maximum": 10},
    }, ("operation", "operands")),
    "read_artifact": v1.tool("read_artifact", "Read an existing public runtime artifact by ID, never a file path. Offset/max_chars paginate the complete JSON.", {
        "artifact_id": REF, "offset": {"type": "integer", "minimum": 0},
        "max_chars": {"type": "integer", "minimum": 1, "maximum": 8000},
    }, ("artifact_id",)),
}
ROLE_TOOLS = {
    **{role: [tool] for role, tool in v1.ROLE_TO_TOOL.items()},
    "Table Inspector": ["inspect_table", "inspect_text"],
    "Evidence Selector": ["select_evidence", "select_text"],
    "Numerical Analyst": ["analyze_table", "calculate"],
}
NUMBER_PATTERN = re.compile(r"(?<![\w.])[-+−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*%?")


def numeric_text(value):
    """Normalize whole numeric source cells; preserve other text verbatim."""
    text = str(value).strip()
    candidate = text.replace("$", "").replace(",", "").replace(" ", "").replace("−", "-")
    percent = candidate.endswith("%")
    candidate = candidate.rstrip("%")
    if candidate.startswith("(") and candidate.endswith(")"):
        candidate = "-" + candidate[1:-1]
    try:
        result = str(v1.decimal_value(candidate))
        return result + ("%" if percent else "")
    except (ValueError, InvalidOperation):
        return value


class TableQAV2Adapter(v1.TableQAAdapter):
    adapter_id = ADAPTER_ID

    def materialize(self, manifest_path, workspace):
        manifest = load_manifest(manifest_path)
        pack = Path(manifest_path).parent if Path(manifest_path).is_file() else Path(manifest_path)
        if manifest.adapter_id != self.adapter_id or {x.path for x in manifest.public_files} != PUBLIC_FILES:
            raise ValueError("Wrong v2 adapter or public file set")
        workspace = Path(workspace)
        # Validate all source paths before creating the episode.
        for item in manifest.public_files:
            source = pack / item.path
            path = source.resolve()
            if source.is_symlink() or not path.is_relative_to(pack.resolve()) or sha256_file(path) != item.sha256:
                raise ValueError("Public input integrity check failed")
        workspace.mkdir(parents=True, exist_ok=False)
        for item in manifest.public_files:
            target = workspace / item.path
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(pack / item.path, target)
        write_json(workspace / "state.json", {
            "current": {}, "history": {}, "last_error": None, "visible_reads": [], "last_read": None,
            "input_versions": {x.path: x.sha256 for x in manifest.public_files},
        })
        return EnvironmentHandle(manifest, pack, workspace)

    @staticmethod
    def _input_versions(env):
        return {name: sha256_file(env.workspace_dir / name) for name in sorted(PUBLIC_FILES)}

    def _fresh(self, state, ref):
        item = state["history"].get(ref)
        if item is None:
            return False
        if item["kind"] in ("answer", "verification") and state["current"].get(item["kind"]) != ref:
            return False
        return item["input_versions"] == state.get("observed_input_versions", state["input_versions"]) and all(
            self._fresh(state, parent) for parent in item["depends_on"])

    def _record(self, state, kind, data, refs=(), *, producer=None):
        producers = {"inspection": "inspect_table", "headers": "resolve_headers", "selection": "select_evidence",
                     "calculation": "analyze_table", "answer": "submit_answer", "verification": "verify_answer",
                     "diagnosis": "diagnose_failure"}
        payload = {"kind": kind, "data": data, "depends_on": list(dict.fromkeys(refs)),
                   "input_versions": dict(state["input_versions"]),
                   "producer_tool": producer or state.get("_producer_tool") or producers[kind]}
        current = state["current"].get(kind)
        if kind in ("answer", "verification"):
            matches = [current] if current and state["history"][current] == payload else []
        else:
            matches = [ref for ref, old in state["history"].items() if old == payload]
        if matches:
            ref = matches[0]
            changed = current != ref
        else:
            ref = f"{kind}:{len(state['history']) + 1}"
            state["history"][ref] = payload
            changed = True
        state["current"][kind] = ref
        return ref, changed

    def _table_operation(self, env, state, name, arguments):
        state["_producer_tool"] = name
        try:
            return super()._table_operation(env, state, name, arguments)
        finally:
            state.pop("_producer_tool", None)

    def _documents(self, env):
        return read_json(env.workspace_dir / "public/documents.json")["documents"]

    @staticmethod
    def _preview(item):
        data = dict(item["data"])
        if "rows" in data:
            data.update(v1.row_preview(data["rows"], 12 if item["kind"] == "inspection" else 6))
        if "passages" in data:
            data["passages"] = [{**x, "text": x["text"][:2000], "total_chars": len(x["text"]),
                                  "text_truncated": len(x["text"]) > 2000} for x in data["passages"][:3]]
            data["passage_count"] = len(item["data"]["passages"])
        if "answer" in data and len(data["answer"]) > 25:
            data["answer_count"] = len(data["answer"])
            data["answer"] = data["answer"][:25]
            data["answer_truncated"] = True
        return data

    def public_observation(self, env):
        state = self._state(env)
        state["observed_input_versions"] = self._input_versions(env)
        refs = dict.fromkeys([*state["current"].values(), *list(state["history"])[-8:], *state["visible_reads"]])
        pending = list(refs)
        while pending:
            for parent in state["history"][pending.pop()]["depends_on"]:
                if parent not in refs:
                    refs[parent] = None
                    pending.append(parent)
        artifacts = {ref: {**state["history"][ref], "data": self._preview(state["history"][ref]),
                           "fresh": self._fresh(state, ref)} for ref in refs}
        answer = state["current"].get("answer")
        check = state["current"].get("verification")
        verified = bool(check and self._fresh(state, check))
        status = "passed" if verified and state["history"][check]["data"]["passed"] else "failed" if verified else "not_checked"
        return {
            "state_version": self.adapter_id, "task": read_json(env.workspace_dir / "public/task.json"),
            "public_execution_contract": read_json(env.workspace_dir / "public/execution_contract.json"),
            "tables": [{"table_id": t["table_id"], "title": t.get("title"), "row_count": len(t["rows"]),
                        "columns": t["columns"], "hierarchical": t.get("hierarchical", False)} for t in self._tables(env)],
            "documents": [{"document_id": d["document_id"], "title": d.get("title"),
                           "paragraph_count": len(d["paragraphs"])} for d in self._documents(env)],
            "current": state["current"], "artifacts": artifacts, "last_error": state["last_error"],
            "last_read": state.get("last_read"),
            "artifact_index": [{"artifact_id": ref, "kind": item["kind"], "fresh": self._fresh(state, ref),
                                "producer_tool": item["producer_tool"]} for ref, item in state["history"].items()],
            "verification_status": {"answer_id": answer, "artifact_id": check if verified else None, "status": status},
            "terminal": status == "passed",
        }

    def executor_context(self, env, action, role_profile=None):
        context = super().executor_context(env, action, role_profile)
        context["text_preview"] = [{"document_id": d["document_id"], "paragraphs": [
            {**x, "text": x["text"][:1200], "total_chars": len(x["text"])} for x in d["paragraphs"][:1]
        ]} for d in self._documents(env)]
        return context

    def tool_spec(self, env, action_id, role_profile=None):
        if action_id == v1.SINGLE_AGENT_ROLE or has_all_domain_tools(role_profile):
            return tuple(TOOLS.values())
        return tuple(TOOLS[name] for name in [*ROLE_TOOLS.get(action_id, []), "read_artifact"]) if action_id in ROLE_TOOLS else ()

    def _text_operation(self, env, state, name, args):
        document = next((d for d in self._documents(env) if d["document_id"] == args["document_id"]), None)
        if document is None:
            raise ValueError("Unknown public document ID")
        if name == "inspect_text":
            offset = args.get("offset", 0)
            if offset >= len(document["paragraphs"]):
                raise ValueError("Offset beyond document")
            passages = document["paragraphs"][offset:offset + 3]
            data = {"document_id": args["document_id"], "passages": passages, "offset": offset}
            return self._record(state, "inspection", data, producer=name)
        by_id = {x["id"]: x for x in document["paragraphs"]}
        if any(x not in by_id for x in args["paragraph_ids"]):
            raise ValueError("Unknown public paragraph ID")
        passages = [by_id[x] for x in args["paragraph_ids"]]
        quotes = args.get("quotes")
        if quotes:
            if any(not any(quote in p["text"] for p in passages) for quote in quotes):
                raise ValueError("Quote must be an exact substring of the selected public paragraphs")
            values = [v1.typed_cell(numeric_text(q)) for q in quotes]
        else:
            values = [v1.typed_cell(numeric_text(m.group())) for p in passages for m in NUMBER_PATTERN.finditer(p["text"])]
        return self._record(state, "selection", {
            "document_id": args["document_id"], "passages": passages, "quotes": quotes or [], "answer": values,
        }, producer=name)

    def _arithmetic(self, state, args):
        refs = list(args.get("evidence_ids", []))
        values = []
        for operand in args["operands"]:
            if "artifact_id" in operand:
                ref = operand["artifact_id"]
                item, = self._evidence(state, [ref], ("inspection", "headers", "selection", "calculation"))
                answer = item["data"].get("answer", [])
                if operand["index"] >= len(answer) or answer[operand["index"]]["type"] != "number":
                    raise ValueError("Operand must reference an existing numeric answer value")
                values.append(v1.decimal_value(answer[operand["index"]]["value"]))
                refs.append(ref)
            else:
                values.append(v1.decimal_value(operand["value"]))
        if not refs:
            raise ValueError("Calculation requires at least one public evidence artifact")
        self._evidence(state, refs, ("inspection", "headers", "selection", "calculation"))
        op = args["operation"]
        with localcontext() as context:
            context.prec = 28
            if op in ("subtract", "divide") and len(values) != 2:
                raise ValueError("subtract and divide require exactly two operands")
            if op == "divide" and values[1] == 0:
                raise ValueError("Cannot divide by zero")
            if op == "add":
                result = sum(values)
            elif op == "subtract":
                result = values[0] - values[1]
            elif op == "multiply":
                result = Decimal(1)
                for value in values:
                    result *= value
            elif op == "divide":
                result = values[0] / values[1]
            elif op == "mean":
                result = sum(values) / len(values)
            else:
                result = (min if op == "min" else max)(values)
            if "round_digits" in args:
                result = result.quantize(Decimal(1).scaleb(-args["round_digits"]), rounding=ROUND_HALF_UP)
        answer = [{"type": "number", "value": str(result), **({"unit": args["unit"]} if args.get("unit") else {})}]
        jsonschema.validate(answer, v1.ANSWER_SCHEMA)
        ref, changed = self._record(state, "calculation", {
            "operation": op, "operands": args["operands"], "answer": answer,
        }, refs, producer="calculate")
        if args.get("submit"):
            return self._record(state, "answer", {"answer": answer}, [ref], producer="calculate")
        return ref, changed

    def execute_tool(self, env, tool_name, arguments=None):
        args = dict(arguments or {})
        state = self._state(env)
        try:
            if self._input_versions(env) != state["input_versions"]:
                raise ValueError("Immutable public input changed; restore the original packet")
            jsonschema.validate(args, TOOLS[tool_name].input_schema)
            if tool_name in v1.TOOLS:
                return super().execute_tool(env, tool_name, args)
            if tool_name == "read_artifact":
                ref = args["artifact_id"]
                if ref not in state["history"]:
                    raise ValueError("Unknown public artifact ID")
                content = json.dumps(state["history"][ref], ensure_ascii=False)
                offset = args.get("offset", 0)
                if offset > len(content):
                    raise ValueError("Offset beyond artifact")
                end = min(offset + args.get("max_chars", 8000), len(content))
                state["visible_reads"] = [x for x in state["visible_reads"] if x != ref][-2:] + [ref]
                output = {"artifact_id": ref, "content": content[offset:end], "offset": offset,
                          "next_offset": end if end < len(content) else None, "total_chars": len(content)}
                state["last_read"] = output
                status = "success"
            else:
                ref, changed = (self._arithmetic(state, args) if tool_name == "calculate" else
                                self._text_operation(env, state, tool_name, args))
                item = state["history"][ref]
                output = {"artifact_id": ref, "kind": item["kind"], "data": self._preview(item)}
                status = "success" if changed else "no_progress"
                state["last_error"] = None
        except (ValueError, KeyError, IndexError, InvalidOperation, jsonschema.ValidationError) as error:
            message = error.message if isinstance(error, jsonschema.ValidationError) else str(error)
            output = {"error": message}
            status = "invalid_output"
            state["last_error"] = {"tool": tool_name, "message": message}
        write_json(env.workspace_dir / "state.json", state)
        return ToolResult(tool_name, status, output, json.dumps(output, ensure_ascii=False))

    def final_audit(self, manifest_path, episode_folder):
        state = read_json(episode_folder / "workspace/state.json")
        manifest = load_manifest(manifest_path)
        trusted_versions = {item.path: item.sha256 for item in manifest.public_files}
        if state["input_versions"] != trusted_versions:
            return {"passed": False, "hard_pass": False, "reason": "Input version binding differs from trusted manifest"}
        for name, expected in state["input_versions"].items():
            source = Path(manifest_path).parent / name
            if name not in PUBLIC_FILES or sha256_file(source) != expected or sha256_file(episode_folder / "workspace" / name) != expected:
                return {"passed": False, "hard_pass": False, "reason": "Immutable input integrity failed"}
        if set(state["input_versions"]) != PUBLIC_FILES:
            return {"passed": False, "hard_pass": False, "reason": "Incomplete input version binding"}
        return super().final_audit(manifest_path, episode_folder)
