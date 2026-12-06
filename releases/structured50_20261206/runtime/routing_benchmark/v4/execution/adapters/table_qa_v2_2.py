"""Conservative, source-bound sentence equivalence for report-span answers."""
from __future__ import annotations

from pathlib import Path
import re

from . import table_qa_v2_1 as previous
from .common import read_json

ADAPTER_ID = "structured_data.table_qa.v2.2"
SENTENCE_POLICY = "source_bound_positive_payment.v1"


def report_span(value, policy, question, paragraphs):
    """Remove only an affirmative payment wrapper supported by source/question.

    This is not substring scoring: the complete remaining answer must still
    equal the gold span under the existing policy. Negation and extra clauses
    are never removed. Unrecognized sentence forms retain exact matching.
    """
    text = previous.normalize_text(value)
    bare = text[:-1] if text.endswith((".", "?", "!")) else text
    if policy.get("sentence_equivalence") != SENTENCE_POLICY:
        return text
    sentences = {previous.normalize_text(sentence) for paragraph in paragraphs
                 for sentence in re.split(r"(?<=[.!?])\s+", paragraph.strip())}
    source_match = any(bare == (s[:-1] if s.endswith((".", "?", "!")) else s) for s in sentences)
    if not source_match:
        # A terminal punctuation mark on a direct span is harmless; no other
        # wrapper is stripped without a full source-sentence match.
        return bare
    pattern = r"(?:(?:on|under|for) (?P<condition>[^,.;!?]+), )?(?:we are|the company is) paid (?P<body>.+)"
    match = re.fullmatch(pattern, bare)
    q = previous.normalize_text(question)
    if not match or not re.search(r"\bpaid\b", q):
        return bare
    condition = match.group("condition")
    if condition and not re.search(r"(?<!\w)" + re.escape(condition) + r"(?!\w)", q):
        return bare
    return match.group("body")


def score_answer(answer, gold, policy, question, paragraphs):
    if policy.get("text_mode") != "report_span":
        return previous.score_answer(answer, gold, policy)
    def transform(items):
        return [{**item, "value": report_span(item["value"], policy, question, paragraphs)}
                if item["type"] == "text" else item for item in items]
    try:
        # Keep the original output schema/length limits before normalization.
        import jsonschema
        jsonschema.validate(answer, previous.v1.ANSWER_SCHEMA)
        return previous.score_answer(transform(answer), {**gold, "answer": transform(gold["answer"])}, policy)
    except (ValueError, KeyError, TypeError, jsonschema.ValidationError):
        return False


class TableQAV22Adapter(previous.TableQAV21Adapter):
    adapter_id = ADAPTER_ID

    def final_audit(self, manifest_path, episode_folder):
        # Parent checks immutable inputs, trusted gold hash and candidate freshness.
        result = super().final_audit(manifest_path, episode_folder)
        if "reason" in result or not result.get("candidate_fresh"):
            return result
        manifest_path = Path(manifest_path)
        workspace = episode_folder / "workspace"
        state = read_json(workspace / "state.json")
        contract = read_json(workspace / "public/execution_contract.json")
        documents = read_json(workspace / "public/documents.json")["documents"]
        answer = state["history"][result["candidate_artifact_id"]]["data"]["answer"]
        passed = score_answer(answer, read_json(manifest_path.parent / "private/answer.json"),
                              contract["answer_policy"], read_json(workspace / "public/task.json")["question"],
                              [p["text"] for d in documents for p in d["paragraphs"]])
        return {**result, "passed": passed, "hard_pass": passed,
                "scoring_revision": "table_text_source_sentence.2"}
