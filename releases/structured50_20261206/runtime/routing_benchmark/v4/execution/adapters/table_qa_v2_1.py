"""Table/text QA 2.1: public answer policy and text-inspection support."""
from __future__ import annotations

from dataclasses import replace
import re

from . import table_qa as v1
from . import table_qa_v2 as v2
from .common import read_json

ADAPTER_ID = "structured_data.table_qa.v2.1"
TOOLS = dict(v2.TOOLS)
TOOLS["calculate"] = replace(TOOLS["calculate"], description=(
    "Compute from numeric data.answer values of fresh artifacts using zero-based indexes, "
    "or explicit numeric constants with evidence_ids. Table inspections/selections contain rows, "
    "not data.answer: use analyze_table lookup to obtain answer values, or pass visible cell values "
    "as constants with the table artifact as evidence. unit labels never scale numbers; "
    "multiply by 100 explicitly for percentage points. Round only the final result when possible. "
    "Optionally submit the result."))
TOOLS["select_text"] = replace(TOOLS["select_text"], description=(
    "Select public paragraphs; optional quotes must be source substrings after Unicode quote, "
    "whitespace and case normalization. Output data.answer values can be used by calculate."))


def normalize_text(value):
    return v1.normalized_text(value.translate(str.maketrans({
        "\u2018": "'", "\u2019": "'", "\u02bc": "'", "\u201c": '"', "\u201d": '"',
    })))


def answer_text(value, policy):
    text = normalize_text(value)
    if policy["text_mode"] == "report_span":
        # Only a leading determiner is optional. Never delete negation, amounts,
        # internal words, or accept arbitrary partial overlap with the gold span.
        tokens = text.split(" ", 1)
        if len(tokens) == 2 and tokens[0] in policy["optional_leading_determiners"]:
            text = tokens[1]
    return text


def canonical_value(item, policy):
    if item["type"] == "number":
        unit = normalize_text(item.get("unit", ""))
        aliases = policy["numeric_unit"]["accepted"]
        return "number", v1.decimal_value(item["value"]), (
            policy["numeric_unit"]["canonical"] if unit in aliases else unit)
    if item["type"] == "text":
        return "text", answer_text(item["value"], policy)
    return v1.canonical_value(item)


def score_answer(answer, gold, policy):
    def normalize(items):
        values = []
        for item in items:
            value = dict(item)
            if item["type"] == "number":
                unit = normalize_text(item.get("unit", ""))
                if unit not in policy["numeric_unit"]["accepted"]:
                    raise ValueError("Unit is not accepted by the public answer policy")
                if policy["numeric_unit"]["canonical"]:
                    value["unit"] = policy["numeric_unit"]["canonical"]
                else:
                    value.pop("unit", None)
            elif item["type"] == "text":
                value["value"] = answer_text(item["value"], policy)
            values.append(value)
        return values
    try:
        normalized_gold = {**gold, "answer": normalize(gold["answer"])}
        normalized_gold["aliases"] = {answer_text(k, policy): answer_text(v, policy)
                                      for k, v in gold.get("aliases", {}).items()}
        return v1.score_answer(normalize(answer), normalized_gold)
    except (ValueError, KeyError, TypeError):
        return False


class TableQAV21Adapter(v2.TableQAV2Adapter):
    adapter_id = ADAPTER_ID

    @staticmethod
    def _policy(env):
        return read_json(env.workspace_dir / "public/execution_contract.json")["answer_policy"]

    def tool_spec(self, env, action_id, role_profile=None):
        return tuple(TOOLS[t.name] for t in super().tool_spec(env, action_id, role_profile))

    def _text_operation(self, env, state, name, args):
        if name != "select_text" or not args.get("quotes"):
            return super()._text_operation(env, state, name, args)
        document = next((d for d in self._documents(env) if d["document_id"] == args["document_id"]), None)
        if document is None:
            raise ValueError("Unknown public document ID")
        by_id = {p["id"]: p for p in document["paragraphs"]}
        if any(ref not in by_id for ref in args["paragraph_ids"]):
            raise ValueError("Unknown public paragraph ID")
        passages = [by_id[ref] for ref in args["paragraph_ids"]]
        if any(not any(self._contains(p["text"], quote) for p in passages) for quote in args["quotes"]):
            raise ValueError("Quote must be a source substring after public text normalization")
        return self._record(state, "selection", {
            "document_id": args["document_id"], "passages": passages, "quotes": args["quotes"],
            "answer": [v1.typed_cell(v2.numeric_text(q)) for q in args["quotes"]],
        }, producer=name)

    @staticmethod
    def _contains(passage, value):
        return bool(normalize_text(value)) and bool(re.search(r"(?<!\w)" + re.escape(normalize_text(value)) + r"(?!\w)",
                              normalize_text(passage)))

    def _arithmetic(self, state, args):
        for operand in args["operands"]:
            if "artifact_id" in operand:
                item, = self._evidence(state, [operand["artifact_id"]], ("inspection", "headers", "selection", "calculation"))
                if "answer" not in item["data"]:
                    raise ValueError("Artifact has no data.answer. Table inspections/selections expose rows; "
                                     "use analyze_table lookup, or numeric constants with evidence_ids.")
        return super()._arithmetic(state, args)

    def _verify(self, env, state, arguments):
        ref = state["current"].get("answer")
        if not ref or not self._fresh(state, ref):
            raise ValueError("No fresh candidate answer")
        policy = self._policy(env)
        answer = state["history"][ref]
        values = list(self._preview_values(env, answer["data"].get("preview_cells", [])))
        passages = []
        paths = {t["table_id"]: {c["id"]: c["header_path"] for c in t["columns"]} for t in self._tables(env)}
        for item in self._evidence(state, answer["depends_on"]):
            data = item["data"]
            values.extend(data.get("answer", []))
            passages.extend(p["text"] for p in data.get("passages", []))
            for row in data.get("rows", []):
                headers = row.get("header_path", [])
                values.extend(v1.evidence_cell(value, [*headers, *paths.get(data.get("table_id"), {}).get(col, [])])
                              for col, value in row.get("values", {}).items() if value not in (None, ""))
                values.extend(v1.typed_cell(label) for label in headers)
            if item["kind"] == "headers":
                values.extend(v1.typed_cell(label) for c in data["columns"] for label in c["header_path"])
        supported = {canonical_value(v, policy) for v in values}
        issue = arguments.get("issue")
        for value in answer["data"]["answer"]:
            if value["type"] == "number" and normalize_text(value.get("unit", "")) not in policy["numeric_unit"]["accepted"]:
                issue = issue or "Candidate unit is not accepted by the public answer policy."
            elif canonical_value(value, policy) not in supported and not (
                value["type"] == "text" and any(self._contains(p, answer_text(value["value"], policy)) for p in passages)
            ):
                issue = issue or "Candidate value not supported by the referenced public evidence."
        return self._record(state, "verification", {"passed": issue is None, "issue": issue}, [ref])

    def final_audit(self, manifest_path, episode_folder):
        # The parent validates all input bindings and trusted gold SHA before scoring.
        result = super().final_audit(manifest_path, episode_folder)
        if "reason" in result or not result.get("candidate_fresh"):
            return result
        state = read_json(episode_folder / "workspace/state.json")
        contract = read_json(episode_folder / "workspace/public/execution_contract.json")
        gold = read_json(manifest_path.parent / "private/answer.json")
        passed = score_answer(state["history"][result["candidate_artifact_id"]]["data"]["answer"],
                              gold, contract["answer_policy"])
        return {**result, "passed": passed, "hard_pass": passed}
