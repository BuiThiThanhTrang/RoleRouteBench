"""Public attempt feedback and explicit reference contracts; v2.2 task semantics."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json
import re

import jsonschema

from . import table_qa_v2_2 as previous
from .common import write_json
from ..base import ToolResult

ADAPTER_ID = "structured_data.table_qa.v2.3"
EVIDENCE_KINDS = ("inspection", "headers", "selection", "calculation")
TABLE_EVIDENCE_KINDS = ("inspection", "headers")
TOOLS = deepcopy(previous.previous.TOOLS)


def revised_tool(name, description, schemas=None):
    old = TOOLS[name]
    schema = deepcopy(dict(old.input_schema))
    if schemas:
        schemas(schema)
    TOOLS[name] = replace(old, description=description, input_schema=schema)


def arithmetic_schema(schema):
    schema["properties"]["evidence_ids"]["description"] = (
        "Fresh runtime artifact IDs of kind inspection, headers, selection or calculation; "
        "never paragraph/row/table IDs, answer, verification or diagnosis IDs.")
    schema["allOf"] = [{"if": {"properties": {"operation": {"enum": ["subtract", "divide"]}}, "required": ["operation"]},
                        "then": {"properties": {"operands": {"minItems": 2, "maxItems": 2}}}}]


def table_schema(schema):
    schema["allOf"] = [{"if": {"required": ["columns"]},
                        "then": {"properties": {"operation": {"enum": ["sum", "argmin", "argmax"]}},
                                 "not": {"required": ["column"]}}}]


revised_tool("calculate", (
    "Compute from numeric data.answer[index] in fresh selection/calculation artifacts, or explicit numeric constants. "
    "See artifact_usage.calculate_operands for currently legal artifact IDs and indexes. "
    "answer, verification and diagnosis artifacts are NOT accepted, even when fresh and containing data.answer. "
    "Table inspections/selections contain rows: use analyze_table lookup with ONE column, or visible constants with evidence_ids. "
    "evidence_ids accept only fresh inspection/headers/selection/calculation IDs. "
    "subtract/divide require exactly two operands. Units never scale numbers: multiply by100 for percentage points. "
    "Round only the final result; optionally submit it."), arithmetic_schema)
revised_tool("analyze_table", (
    "Compute from a table or a selection from THAT SAME table. Lookup uses ONE column, not columns. "
    "columns is only for sum across columns, or argmin/argmax across columns of ONE row; do not supply column and columns together. "
    "Supply two ordered row_ids for difference/ratio. evidence_ids accept fresh inspection/headers/selection/calculation. "
    "selection_id must be a runtime selection artifact ID. header_level is zero-based."), table_schema)
revised_tool("submit_answer", (
    "Submit typed values supported by fresh runtime inspection/headers/selection/calculation artifact IDs. "
    "evidence_ids are artifact IDs such as inspection:1, NOT paragraph IDs such as p2, row IDs, or table IDs. "
    "See artifact_usage.evidence_ids. Alternatively cite explicit cells in the visible first-five-row preview. "
    "Derived values need supporting calculation artifacts for public verification."))
revised_tool("read_artifact", (
    "Read an existing runtime artifact ID from artifact_index, never a table/document/paragraph ID or file path. "
    "Offset/max_chars paginate the complete JSON when a preview is truncated."))
revised_tool("verify_answer", (
    "Review the current candidate against the PUBLIC question, scope, arithmetic, unit and evidence. "
    "Supply one concrete issue (1-250 chars) if observed; otherwise arguments={}. "
    "The deterministic check establishes public evidence consistency, not independent gold correctness."))


def bounded(value, limit):
    encoded = json.dumps(value, ensure_ascii=False)
    if len(encoded) <= limit:
        return deepcopy(value)
    return {"truncated": True, "total_chars": len(encoded), "json_prefix": encoded[:limit]}


class TableQAV23Adapter(previous.TableQAV22Adapter):
    adapter_id = ADAPTER_ID
    supports_error_attempt_context = True

    def tool_spec(self, env, action_id, role_profile=None):
        return tuple(TOOLS[t.name] for t in super().tool_spec(env, action_id, role_profile))

    def artifact_usage(self, state, fresh_ids):
        fresh = {ref: item for ref, item in state["history"].items() if ref in fresh_ids}
        evidence = [ref for ref, item in fresh.items() if item["kind"] in EVIDENCE_KINDS]
        operands = []
        for ref in evidence:
            indexes = [i for i, value in enumerate(fresh[ref]["data"].get("answer", [])) if value["type"] == "number"]
            if indexes:
                operands.append({"artifact_id": ref, "numeric_indexes": indexes})
        return {"evidence_ids": evidence, "calculate_operands": operands,
                "table_evidence_ids": [ref for ref,item in fresh.items() if item["kind"] in TABLE_EVIDENCE_KINDS],
                "table_selections": [{"artifact_id": ref, "table_id": item["data"]["table_id"]}
                                     for ref,item in fresh.items() if item["kind"] == "selection" and "table_id" in item["data"]],
                "accepted_evidence_kinds": list(EVIDENCE_KINDS),
                "identifier_namespaces": "Runtime artifacts use artifact_index IDs; pN/rN/table/document IDs identify source content and are not runtime evidence IDs."}

    def public_observation(self, env):
        observation = super().public_observation(env)
        state = self._state(env)
        # Reuse the authoritative parent's freshness flags; no second input hash pass.
        fresh_ids = {item["artifact_id"] for item in observation["artifact_index"] if item["fresh"]}
        ref = observation["current"].get("answer")
        fresh = bool(ref and observation["artifacts"][ref]["fresh"])
        public_status = observation["verification_status"]["status"]
        status = ("candidate_missing" if not ref else "candidate_stale" if not fresh else
                  "public_check_passed" if public_status == "passed" else
                  "public_check_failed" if public_status == "failed" else "candidate_unverified")
        blocked = {}
        if not fresh:
            blocked["Evidence Verifier"] = "A current answer with fresh evidence is required"
        if not state.get("last_error"):
            blocked["Failure Diagnoser"] = "No active public failure to diagnose"
        observation.update(
            last_attempt=state.get("last_attempt"), last_failure=state.get("last_failure"),
            artifact_usage=self.artifact_usage(state, fresh_ids),
            task_status={"status": status, "candidate_id": ref, "candidate_fresh": fresh,
                         "blocked_role_preconditions": blocked,
                         "public_check": public_status,
                         "public_check_scope": "Evidence consistency and agent-reported issues; not independent task correctness.",
                         "independent_task_correctness": "not_available_to_agents"})
        return observation

    @staticmethod
    def progress_observation(observation):
        # Feedback changes must not masquerade as new evidence/calculation.
        return {key:value for key,value in observation.items() if key not in (
            "last_error","last_attempt","last_failure","task_status","artifact_usage")}

    def _evidence(self, state, refs, kinds=None):
        for ref in refs:
            if ref not in state["history"]:
                legal = [key for key,item in state["history"].items()
                         if self._fresh(state,key) and (kinds is None or item["kind"] in kinds)]
                raise ValueError(f"Unknown runtime artifact ID {ref!r}. Paragraph/row/table IDs are not evidence IDs. Fresh compatible IDs: {legal}.")
            item = state["history"][ref]
            if not self._fresh(state, ref):
                raise ValueError(f"Runtime artifact {ref!r} is stale; use a fresh ID from artifact_usage.")
            if kinds is not None and item["kind"] not in kinds:
                raise ValueError(f"Artifact {ref!r} has kind {item['kind']!r}; accepted kinds: {list(kinds)}. Use artifact_usage for legal IDs.")
        return super()._evidence(state, refs, kinds)

    @staticmethod
    def schema_message(tool, args, error):
        if tool == "analyze_table" and "columns" in args and (args.get("operation") not in ("sum","argmin","argmax") or "column" in args):
            return "analyze_table lookup uses one column. columns is only for sum/argmin/argmax; do not supply both column and columns."
        if tool == "calculate" and args.get("operation") in ("subtract","divide") and len(args.get("operands",[])) != 2:
            return "subtract and divide require exactly two operands."
        return error

    def _remember(self, env, tool, arguments, result, role=None, submitted_output=None):
        state = self._state(env)
        failed = result.status not in ("success", "no_progress")
        message = result.output.get("error") or result.output.get("data",{}).get("issue")
        attempt = {"tool": tool, "arguments": bounded(arguments,16000), "status": result.status,
                   "role": role, "result": bounded(dict(result.output),8000)}
        if submitted_output is not None:
            attempt["submitted_output"] = bounded(submitted_output,4000)
        previous_attempt = state.get("last_attempt") or {}
        attempt["repeat_count"] = (previous_attempt.get("repeat_count",1)+1 if failed
            and previous_attempt.get("status") not in (None,"success","no_progress")
            and previous_attempt.get("tool") == tool and previous_attempt.get("arguments") == attempt["arguments"]
            and previous_attempt.get("result") == attempt["result"] else 1)
        state["last_attempt"] = attempt
        if failed:
            state["last_failure"] = deepcopy(attempt)
            if message:
                state["last_error"] = {"tool": tool, "message": message,
                                       **{k:result.output[k] for k in ("code","field") if k in result.output}}
        write_json(env.workspace_dir / "state.json", state)

    def record_contract_error(self, env, error):
        raw = error.get("submitted_output", "")
        block = re.search(r"```(?:json)?\s*\n(.*?)```",raw,re.S)
        try:
            parsed = json.loads(block.group(1) if block else raw)
        except (ValueError,TypeError):
            parsed = None
        tool = parsed.get("tool",error.get("tool")) if isinstance(parsed,dict) else error.get("tool")
        arguments = parsed.get("arguments",{}) if isinstance(parsed,dict) else None
        message = self.schema_message(tool,arguments,error["message"]) if isinstance(arguments,dict) else error["message"]
        output = {"error": message, "code": error.get("code"), "field": error.get("field")}
        self._remember(env,tool,arguments,ToolResult(tool or "executor_output","invalid_output",output,message),
                       role=error.get("role"),submitted_output=raw)

    def execute_tool(self, env, tool_name, arguments=None, *, actor_role=None):
        args = dict(arguments or {})
        try:
            jsonschema.validate(args, TOOLS[tool_name].input_schema)
        except (jsonschema.ValidationError, KeyError) as error:
            field = "arguments." + ".".join(map(str,error.absolute_path)) if isinstance(error,jsonschema.ValidationError) else "tool"
            message = self.schema_message(tool_name,args,str(error.message) if isinstance(error,jsonschema.ValidationError) else "Unknown public tool")
            output = {"error":message,"code":"argument_schema","field":field}
            result = ToolResult(tool_name,"invalid_output",output,json.dumps(output,ensure_ascii=False))
        else:
            result = super().execute_tool(env, tool_name, args)
        self._remember(env,tool_name,args,result,role=actor_role)
        return result
