"""Multi-obligation Lean environment for Formal Proof v2.

The adapter deliberately keeps orchestration policy out of the environment.  It
provides typed role tools, immutable proof slots, versioned public artifacts and
authoritative Lean compilation/verification.  A router still sees the complete
role pool and may make an unhelpful choice; public preconditions only make the
consequence observable.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Mapping

from .common import read_json
from .formal_proof import FormalProofAdapter, uncomment
from ..base import PreconditionResult, ToolDefinition, ToolResult, has_all_domain_tools
from ...artifacts.schema import canonical_hash, sha256_file


ADAPTER_ID = "formal_proof.lean4.coordination.v2"
CONTRACT_VERSION = "formal.coordination.v2"

ROLE_TOOLS = {
    "Goal and Context Inspector": "inspect_obligations",
    "Premise Searcher": "search_premises",
    "Proof Strategy Analyst": "write_strategy",
    "Obligation Proof Builder": "write_obligation_proof",
    "Proof Module Integrator": "integrate_proofs",
    "Lean Compiler Executor": "compile_module",
    "Formal Failure Diagnostician": "write_diagnosis",
    "Proof Repair Specialist": "repair_obligation",
    "Kernel and Dependency Verifier": "verify_module",
}

LLM_ROLES = frozenset({
    "Premise Searcher",
    "Proof Strategy Analyst",
    "Obligation Proof Builder",
    "Proof Module Integrator",
    "Formal Failure Diagnostician",
    "Proof Repair Specialist",
})

_BEGIN = re.compile(r"(?m)^\s*--\s*RBV2-BEGIN:([A-Za-z0-9_.-]+)\s*$")
_END = re.compile(r"(?m)^\s*--\s*RBV2-END:([A-Za-z0-9_.-]+)\s*$")
_END_TEMPLATE = r"(?m)^\s*--\s*RBV2-END:{identifier}\s*$"
_FORBIDDEN_BODY = re.compile(
    r"\b(?:sorry|admit|axiom|opaque|constant|abbrev|namespace|section|end|import|"
    r"instance|attribute|set_option|syntax|macro|elab|initialize|run_cmd|run_elab|"
    r"run_tac|unsafe|IO|System)\b|#"
)


def proof_slots(source: str) -> dict[str, tuple[int, int]]:
    """Return exact editable byte-character spans between reviewed markers."""

    slots: dict[str, tuple[int, int]] = {}
    begins = list(_BEGIN.finditer(source))
    ends = list(_END.finditer(source))
    begin_ids = [match.group(1) for match in begins]
    end_ids = [match.group(1) for match in ends]
    if len(begin_ids) != len(set(begin_ids)) or len(end_ids) != len(set(end_ids)) or set(begin_ids) != set(end_ids):
        raise ValueError("Proof-slot begin/end markers must form unique matching pairs")
    for begin in begins:
        identifier = begin.group(1)
        if identifier in slots:
            raise ValueError(f"Duplicate proof slot: {identifier}")
        end = re.search(_END_TEMPLATE.format(identifier=re.escape(identifier)), source[begin.end():])
        if not end:
            raise ValueError(f"Missing proof-slot end marker: {identifier}")
        start = begin.end()
        finish = begin.end() + end.start()
        slots[identifier] = (start, finish)
    if not slots:
        raise ValueError("No reviewed Formal v2 proof slots were found")
    ordered = sorted(slots.items(), key=lambda item: item[1][0])
    if any(left[1][1] > right[1][0] for left, right in zip(ordered, ordered[1:])):
        raise ValueError("Formal v2 proof slots may not overlap or nest")
    return slots


def proof_bodies(source: str) -> dict[str, str]:
    return {identifier: source[start:end].strip() for identifier, (start, end) in proof_slots(source).items()}


def immutable_skeleton(source: str) -> str:
    pieces: list[str] = []
    cursor = 0
    for identifier, (start, end) in sorted(proof_slots(source).items(), key=lambda item: item[1][0]):
        pieces.extend((source[cursor:start], f"\n__RBV2_PROOF_BODY_{identifier}__\n"))
        cursor = end
    pieces.append(source[cursor:])
    return "".join(pieces)


def normalize_proof(content: str) -> str:
    blocks = re.findall(r"```(?:lean4?|lean)?\s*\n(.*?)```", content, re.S | re.I)
    proof = (blocks[-1] if blocks else content).strip()
    if not proof:
        raise ValueError("Empty proof body")
    if _FORBIDDEN_BODY.search(uncomment(proof)):
        raise ValueError("Proof body contains a forbidden placeholder, command or runtime operation")
    return proof


def replace_proofs(source: str, updates: Mapping[str, str]) -> str:
    slots = proof_slots(source)
    unknown = sorted(set(updates) - set(slots))
    if unknown:
        raise ValueError(f"Unknown obligation IDs: {unknown}")
    result = source
    for identifier, proof in sorted(updates.items(), key=lambda item: slots[item[0]][0], reverse=True):
        start, end = slots[identifier]
        result = result[:start] + "\n" + normalize_proof(proof) + "\n" + result[end:]
    if immutable_skeleton(result) != immutable_skeleton(source):
        raise ValueError("Immutable module context or declaration statement changed")
    return result


def dependency_probe(targets: list[str], forbidden: set[str]) -> str:
    """Lean elaborator probe for transitive forbidden-constant dependencies."""
    if not forbidden:
        return ""
    forbidden_names = ", ".join("`" + name for name in sorted(forbidden))
    target_names = ", ".join("`" + name for name in targets)
    return f'''
open Lean in
partial def rbv2CheckDependencies (pending : List Name) (seen : NameSet) : CoreM Unit := do
  match pending with
  | [] => pure ()
  | name :: rest =>
    if seen.contains name then
      rbv2CheckDependencies rest seen
    else
      if ([{forbidden_names}] : List Name).contains name then
        throwError "Forbidden proof dependency: {{name}}"
      let info ← getConstInfo name
      let deps := match info.value? with
        | some value => value.getUsedConstants.toList
        | none => []
      rbv2CheckDependencies (deps ++ rest) (seen.insert name)

run_elab do
  rbv2CheckDependencies [{target_names}] {{}}
  Lean.logInfo "RBV2_DEPENDENCIES_OK"
'''


class FormalCoordinationV2Adapter(FormalProofAdapter):
    adapter_id = ADAPTER_ID

    @property
    def supports_executor_errors(self) -> bool:
        return True

    def _contract(self, env):
        return read_json(env.workspace_dir / "public/execution_contract.json")

    def _public_compile_result(self, env, result):
        """Remove host-specific roots while preserving exact Lean diagnostics."""
        public = dict(result)
        roots = [(str(env.workspace_dir.resolve()), "<WORKSPACE>")]
        if self.runtime.get("project_dir"):
            roots.append((str(Path(self.runtime["project_dir"]).resolve()), "<LEAN_PROJECT>"))
        for field in ("stdout", "stderr"):
            text = str(public.get(field, ""))
            for root, replacement in roots:
                variants = {root, root.replace("\\", "/"), root.replace("/", "\\")}
                for variant in variants:
                    text = text.replace(variant, replacement)
            public[field] = text
        public["path_redactions"] = [replacement for _, replacement in roots]
        return public

    def _store(self, env, state, key, content, inputs, tool):
        """Store immutable artifacts under short paths safe for Windows runs."""
        inputs = {name: value for name, value in inputs.items() if value is not None}
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2)
        ordinal = len(state["artifact_history"])
        path = f"_runtime/a/{ordinal:04}_{canonical_hash(key, 10)}.txt"
        file = env.workspace_dir / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")
        dependencies = []
        if tool in ("write_strategy", "write_diagnosis"):
            dependencies = list(state["artifacts"])
        elif tool == "compile_module":
            dependencies = ["candidate_module"]
        elif tool == "verify_module":
            dependencies = ["candidate_module", "compilation"]
        artifact = {
            "artifact_id": f"{key}:{ordinal}", "kind": key, "version": ordinal,
            "sha256": sha256_file(file), "path": path, "input_versions": inputs,
            "producer_tool": tool, "producer_event": len(state["events"]), "visibility": "public",
            "input_refs": [{"key": name, "artifact_id": state["artifacts"][name]["artifact_id"],
                            "sha256": state["artifacts"][name]["sha256"]}
                           for name in dependencies if name != key and name in state["artifacts"]],
        }
        state["artifacts"][key] = artifact
        state["artifact_history"].append(artifact)

    def _obligations_contract(self, env):
        value = read_json(env.workspace_dir / "public/obligations.json")
        rows = value.get("obligations", value)
        if not isinstance(rows, list) or not rows:
            raise ValueError("obligations.json must contain a nonempty obligations list")
        return rows

    def _resolve_target(self, env, submitted):
        submitted = str(submitted)
        matches = []
        for row in self._obligations_contract(env):
            identifier = str(row["obligation_id"])
            declaration = str(row["declaration_name"])
            if submitted in (identifier, declaration):
                matches.append((identifier, declaration))
        if len(matches) != 1:
            return None
        identifier, declaration = matches[0]
        return {
            "submitted": submitted,
            "obligation_id": identifier,
            "declaration_name": declaration,
            "matched_by": "obligation_id" if submitted == identifier else "declaration_name",
        }

    @staticmethod
    def _resolve_artifact_ref(state, submitted):
        submitted = str(submitted)
        if submitted in state["artifacts"]:
            artifact = state["artifacts"][submitted]
            return {"submitted": submitted, "key": submitted,
                    "artifact_id": artifact["artifact_id"], "matched_by": "key"}
        matches = [(key, artifact) for key, artifact in state["artifacts"].items()
                   if artifact.get("artifact_id") == submitted]
        if len(matches) != 1:
            return None
        key, artifact = matches[0]
        return {"submitted": submitted, "key": key,
                "artifact_id": artifact["artifact_id"], "matched_by": "artifact_id"}

    def materialize(self, manifest_path, workspace):
        env = super().materialize(manifest_path, workspace)
        if env.manifest.adapter_id != self.adapter_id:
            raise ValueError("Wrong adapter for Formal Proof v2 coordination packet")
        contract = self._contract(env)
        if contract.get("contract_version") != CONTRACT_VERSION:
            raise ValueError("Unexpected Formal Proof v2 contract version")
        source = (env.workspace_dir / "public/Main.lean").read_text(encoding="utf-8")
        slots = proof_slots(source)
        obligations = self._obligations_contract(env)
        if not 2 <= len(obligations) <= 5:
            raise ValueError("Formal Proof v2 packets require 2–5 target obligations")
        identifiers = [str(row["obligation_id"]) for row in obligations]
        if len(identifiers) != len(set(identifiers)) or set(identifiers) != set(slots):
            raise ValueError("Proof slots and obligation IDs do not match exactly")
        aliases = {}
        for row in obligations:
            identifier, declaration = str(row["obligation_id"]), str(row["declaration_name"])
            for alias in (identifier, declaration):
                if alias in aliases and aliases[alias] != identifier:
                    raise ValueError(f"Ambiguous obligation alias: {alias}")
                aliases[alias] = identifier
        state = self._state(env)
        state.update(
            immutable_skeleton_sha256=canonical_hash(immutable_skeleton(source), 64),
            contract_sha256=sha256_file(env.workspace_dir / "public/execution_contract.json"),
            obligations_sha256=sha256_file(env.workspace_dir / "public/obligations.json"),
            latest_execution=None,
        )
        self._store(env, state, "candidate_module", source, self.versions(env), "materialize_candidate_module")
        state["events"].append({
            "tool_name": "materialize_candidate_module",
            "status": "success",
            "origin": "environment",
            "input_versions": self.versions(env),
            "output": {"artifact": state["artifacts"]["candidate_module"]},
        })
        self._save_state(env, state)
        return env

    def versions(self, env):
        source = env.workspace_dir / "public/Main.lean"
        if not source.exists():
            return {"module_hash": None, "contract_hash": None}
        contract = env.workspace_dir / "public/execution_contract.json"
        return {
            "module_hash": sha256_file(source),
            "contract_hash": sha256_file(contract) if contract.exists() else None,
        }

    def _artifact_view(self, env, state, versions):
        visible = {}
        content_keys = {"inspection", "premise_search", "premise_check", "strategy", "compilation", "diagnosis", "verification"}
        for key, artifact in state["artifacts"].items():
            item = {**artifact, "fresh": self._fresh(artifact, state, versions)}
            path = env.workspace_dir / artifact["path"]
            if key in content_keys and path.is_file():
                text = path.read_text(encoding="utf-8")
                item["content"] = text[:12000]
                item["content_chars"] = len(text)
            visible[key] = item
        return visible

    def _obligation_rows(self, env, source, verification=None):
        bodies = proof_bodies(source)
        rows = []
        verified = set((verification or {}).get("verified_targets", []))
        for item in self._obligations_contract(env):
            identifier = str(item["obligation_id"])
            body = bodies[identifier]
            placeholder = bool(re.search(r"\b(?:sorry|admit)\b", uncomment(body)))
            rows.append({
                "obligation_id": identifier,
                "declaration_name": item["declaration_name"],
                "statement": item.get("statement", ""),
                "depends_on": list(item.get("depends_on", [])),
                "candidate_status": "placeholder" if placeholder else "verified" if item["declaration_name"] in verified else "candidate",
                "proof_hash": canonical_hash(body, 64),
                "proof_chars": len(body),
            })
        return rows

    def public_observation(self, env):
        state, versions = self._state(env), self.versions(env)
        artifacts = self._artifact_view(env, state, versions)
        verification = None
        if artifacts.get("verification", {}).get("fresh"):
            verification = json.loads((env.workspace_dir / artifacts["verification"]["path"]).read_text(encoding="utf-8"))
        terminal = bool(verification and verification.get("passed"))
        source = (env.workspace_dir / "public/Main.lean").read_text(encoding="utf-8")
        latest = state.get("events", [])[-1] if state.get("events") else None
        return {
            **versions,
            "state_version": ADAPTER_ID,
            "contract_version": CONTRACT_VERSION,
            "obligations": self._obligation_rows(env, source, verification),
            "artifacts": artifacts,
            "terminal": terminal,
            "public_execution_contract": self._contract(env),
            "latest_execution": state.get("latest_execution"),
            "latest_tool_feedback": ({
                "tool_name": latest["tool_name"], "status": latest["status"],
                "error": latest.get("output", {}).get("error"),
            } if latest else None),
        }

    def progress_observation(self, observation):
        return {
            "module_hash": observation.get("module_hash"),
            "terminal": observation.get("terminal"),
            "obligations": [{"obligation_id": row["obligation_id"], "candidate_status": row["candidate_status"], "proof_hash": row["proof_hash"]}
                            for row in observation.get("obligations", [])],
            "artifacts": {key: {"sha256": value["sha256"], "fresh": value["fresh"]}
                          for key, value in observation.get("artifacts", {}).items()},
        }

    def executor_context(self, env, action, role_profile=None):
        observation = self.public_observation(env)
        source = (env.workspace_dir / "public/Main.lean").read_text(encoding="utf-8")
        observation["source"] = source
        observation["source_access"] = {"path": "public/Main.lean", "visible_chars": len(source), "total_chars": len(source), "exact": True}
        return {
            "state": observation,
            "selected_role": action,
            "artifact_access": "Use read_artifact/read_public_source for exact bounded public bytes. Private witness files are unavailable.",
            "history": [{"tool_name": row["tool_name"], "status": row["status"], "origin": row.get("origin")}
                        for row in self._state(env).get("events", [])],
        }

    def _fresh_artifact(self, env, key):
        state = self._state(env)
        artifact = state["artifacts"].get(key)
        return artifact if artifact and self._fresh(artifact, state, self.versions(env)) else None

    def public_preconditions(self, env, action_id, role_profile=None):
        if has_all_domain_tools(role_profile):
            return PreconditionResult(True)
        if action_id not in ROLE_TOOLS:
            return PreconditionResult(False, ("Unknown role",))
        observation = self.public_observation(env)
        if action_id == "Lean Compiler Executor" and self._fresh_artifact(env, "compilation"):
            return PreconditionResult(False, ("Fresh compilation already covers the unchanged module",))
        if action_id == "Kernel and Dependency Verifier":
            execution = self._state(env).get("latest_execution")
            if not execution or execution["input_versions"] != self.versions(env) or execution["result"]["returncode"] != 0:
                return PreconditionResult(False, ("No fresh successful compilation",))
        if action_id in ("Formal Failure Diagnostician", "Proof Repair Specialist"):
            compilation = observation["artifacts"].get("compilation")
            verification = observation["artifacts"].get("verification")
            failed = bool(compilation and compilation["fresh"] and json.loads(compilation["content"])["result"]["returncode"] != 0)
            failed = failed or bool(verification and verification["fresh"] and not json.loads(verification["content"])["passed"])
            if not failed:
                return PreconditionResult(False, ("No fresh authoritative failure evidence",))
        if action_id == "Proof Module Integrator":
            fragments = [key for key in observation["artifacts"] if key.startswith("proof_fragment__")]
            if len(fragments) < 2:
                return PreconditionResult(False, ("Fewer than two proof fragments are available",))
        return PreconditionResult(True)

    @staticmethod
    def _reader_tools():
        return (
            ToolDefinition("read_public_source", "Read an exact bounded fragment of public/Main.lean.", {
                "type": "object", "properties": {"offset": {"type": "integer", "minimum": 0}, "max_chars": {"type": "integer", "minimum": 1, "maximum": 12000}},
                "additionalProperties": False,
            }),
            ToolDefinition("read_artifact", "Read an exact bounded fragment of a public runtime artifact.", {
                "type": "object", "properties": {"artifact": {"type": "string"}, "offset": {"type": "integer", "minimum": 0}, "max_chars": {"type": "integer", "minimum": 1, "maximum": 12000}},
                "required": ["artifact"], "additionalProperties": False,
            }),
        )

    def tool_spec(self, env, action_id, role_profile=None):
        if has_all_domain_tools(role_profile):
            tools = {}
            for role in ROLE_TOOLS:
                for tool in self.tool_spec(env, role):
                    tools.setdefault(tool.name, tool)
            return tuple(tools.values())
        tool = ROLE_TOOLS.get(action_id)
        if not tool:
            return ()
        target_schema = {
            "type": "string",
            "description": "Use an obligation_id or exact Lean declaration_name from public state.",
        }
        evidence_refs_schema = {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Public provenance artifacts only: use an artifact map key or exact artifact_id from "
                "public_context.state.artifacts. Lean theorem/declaration names are not artifact references."
            ),
        }
        schemas = {
            "inspect_obligations": {"type": "object", "properties": {}, "additionalProperties": False},
            "search_premises": {"type": "object", "properties": {"queries": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 1, "maxItems": 6}, "symbols": {"type": "array", "items": {"type": "string"}, "maxItems": 12}}, "required": ["queries"], "additionalProperties": False},
            "check_premises": {"type": "object", "properties": {"symbols": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 1, "maxItems": 12}}, "required": ["symbols"], "additionalProperties": False},
            "write_strategy": {"type": "object", "properties": {"obligations": {"type": "array", "items": {"type": "object", "properties": {"obligation_id": {"type": "string", "minLength": 1, "description": "Use an obligation_id from public state."}, "depends_on": {"type": "array", "items": {"type": "string"}}, "approach": {"type": "string", "minLength": 1, "description": "Put Lean theorem/declaration names and the proposed proof approach here."}, "evidence_refs": evidence_refs_schema, "unresolved_questions": {"type": "array", "items": {"type": "string"}}}, "required": ["obligation_id", "approach"], "additionalProperties": False}, "minItems": 1, "maxItems": 5}, "unresolved_evidence": {"type": "array", "items": {"type": "string"}}}, "required": ["obligations"], "additionalProperties": False},
            "write_obligation_proof": {"type": "object", "properties": {"target": target_schema, "content": {"type": "string", "minLength": 1}, "evidence_refs": {**evidence_refs_schema, "maxItems": 8}}, "required": ["target", "content"], "additionalProperties": False},
            "integrate_proofs": {"type": "object", "properties": {"updates": {"type": "array", "items": {"type": "object", "properties": {"target": target_schema, "content": {"type": "string", "minLength": 1}}, "required": ["target", "content"], "additionalProperties": False}, "minItems": 1, "maxItems": 5}, "evidence_refs": {**evidence_refs_schema, "maxItems": 12}}, "required": ["updates"], "additionalProperties": False},
            "compile_module": {"type": "object", "properties": {}, "additionalProperties": False},
            "write_diagnosis": {"type": "object", "properties": {"target": {"type": "string"}, "observed_error": {"type": "string", "minLength": 1}, "location": {"type": "string"}, "likely_cause": {"type": "string"}, "repair_constraints": {"type": "array", "items": {"type": "string"}, "minItems": 1}, "uncertainty": {"type": "string"}}, "required": ["target", "observed_error", "location", "likely_cause", "repair_constraints", "uncertainty"], "additionalProperties": False},
            "repair_obligation": {"type": "object", "properties": {"target": target_schema, "content": {"type": "string", "minLength": 1}, "evidence_refs": {**evidence_refs_schema, "minItems": 1}}, "required": ["target", "content", "evidence_refs"], "additionalProperties": False},
            "verify_module": {"type": "object", "properties": {}, "additionalProperties": False},
        }
        primary = ToolDefinition(
            tool,
            f"Execute {action_id} against the exact public Formal v2 state. "
            "Where present, evidence_refs means public artifact keys/IDs, never Lean theorem names.",
            schemas[tool],
        )
        if action_id not in LLM_ROLES:
            return (primary,)
        extras = ()
        if action_id == "Premise Searcher":
            extras = (ToolDefinition("check_premises", "Type-check exact Lean declaration names in the pinned environment.", schemas["check_premises"]),)
        return (primary, *extras, *self._reader_tools())

    def _event(self, env, state, tool, status, output, inputs):
        state["events"].append({"tool_name": tool, "status": status, "output": output, "input_versions": inputs,
                                "versions_after": self.versions(env), "origin": "selected_agent"})
        self._save_state(env, state)
        return ToolResult(tool, status, output, json.dumps(output, ensure_ascii=False))

    def _reject_update(self, env, state, tool, submitted, error, *, resolution=None):
        inputs = self.versions(env)
        payload = {"submitted": submitted, "error": str(error), "candidate_applied": False}
        if resolution:
            payload["resolution"] = resolution
        self._store(env, state, "rejected_candidate", payload, inputs, tool)
        return self._event(env, state, tool, "invalid_output", payload, inputs)

    def _apply_updates(self, env, state, tool, updates, *, evidence_refs=()):
        before = self.versions(env)
        source_path = env.workspace_dir / "public/Main.lean"
        source = source_path.read_text(encoding="utf-8")
        target_resolutions = [self._resolve_target(env, target) for target in updates]
        unknown_targets = [str(target) for target, resolution in zip(updates, target_resolutions) if resolution is None]
        resolution = {
            "targets": [item for item in target_resolutions if item],
            "evidence_refs": [],
        }
        if unknown_targets:
            return self._reject_update(env, state, tool, updates,
                                       f"Unknown obligation targets: {unknown_targets}", resolution=resolution)
        normalized_updates = {}
        for (submitted, content), target_resolution in zip(updates.items(), target_resolutions):
            identifier = target_resolution["obligation_id"]
            if identifier in normalized_updates:
                return self._reject_update(
                    env, state, tool, updates,
                    f"Multiple submitted targets resolve to obligation ID: {identifier}", resolution=resolution)
            normalized_updates[identifier] = content
        evidence_resolutions = [self._resolve_artifact_ref(state, ref) for ref in evidence_refs]
        resolution["evidence_refs"] = [item for item in evidence_resolutions if item]
        unknown_refs = [str(ref) for ref, resolved in zip(evidence_refs, evidence_resolutions) if resolved is None]
        if unknown_refs:
            return self._reject_update(env, state, tool, updates,
                                       f"Unknown public artifact refs: {unknown_refs}. Use an artifact map key or exact "
                                       "artifact_id; Lean theorem/declaration names are not artifact refs.",
                                       resolution=resolution)
        normalized_refs = [item["key"] for item in evidence_resolutions]
        try:
            candidate = replace_proofs(source, normalized_updates)
        except ValueError as error:
            return self._reject_update(env, state, tool, updates, error, resolution=resolution)
        expected = state["immutable_skeleton_sha256"]
        if canonical_hash(immutable_skeleton(candidate), 64) != expected:
            return self._reject_update(env, state, tool, updates, "Immutable module skeleton changed",
                                       resolution=resolution)
        source_path.write_text(candidate, encoding="utf-8", newline="\n")
        after = self.versions(env)
        for identifier, proof in normalized_updates.items():
            fragment_key = f"proof_fragment__{identifier}"
            self._store(env, state, fragment_key, normalize_proof(proof), after, tool)
            state["artifacts"][fragment_key]["input_refs"] = [
                {"key": ref, "artifact_id": state["artifacts"][ref]["artifact_id"], "sha256": state["artifacts"][ref]["sha256"]}
                for ref in normalized_refs
            ]
        self._store(env, state, "candidate_module", candidate, after, tool)
        state["artifacts"]["candidate_module"]["input_refs"] = [
            {"key": ref, "artifact_id": state["artifacts"][ref]["artifact_id"], "sha256": state["artifacts"][ref]["sha256"]}
            for ref in normalized_refs
        ]
        output = {"updated_targets": sorted(normalized_updates), "submitted_targets": list(updates),
                  "target_resolutions": resolution["targets"],
                  "evidence_ref_resolutions": resolution["evidence_refs"],
                  "module_hash_before": before["module_hash"],
                  "module_hash_after": after["module_hash"], "candidate_changed": before != after,
                  "artifact": state["artifacts"]["candidate_module"]}
        return self._event(env, state, tool, "success", output, before)

    def _read(self, env, tool, arguments):
        state, inputs = self._state(env), self.versions(env)
        if tool == "read_public_source":
            path = env.workspace_dir / "public/Main.lean"
            key = "public/Main.lean"
        else:
            resolution = self._resolve_artifact_ref(state, arguments.get("artifact"))
            if not resolution:
                return self._event(env, state, tool, "invalid_output", {
                    "error": "Unknown public artifact", "submitted_artifact": arguments.get("artifact")}, inputs)
            artifact = state["artifacts"][resolution["key"]]
            path = (env.workspace_dir / artifact["path"]).resolve()
            if not path.is_relative_to(env.workspace_dir.resolve()) or sha256_file(path) != artifact["sha256"]:
                return self._event(env, state, tool, "invalid_output", {"error": "Artifact integrity check failed"}, inputs)
            key = resolution["key"]
        text = path.read_text(encoding="utf-8")
        offset = int(arguments.get("offset", 0)); limit = min(int(arguments.get("max_chars", 12000)), 12000)
        output = {"artifact": key, "artifact_id": artifact["artifact_id"] if tool == "read_artifact" else None,
                  "submitted_artifact": arguments.get("artifact") if tool == "read_artifact" else key,
                  "offset": offset, "content": text[offset:offset + limit],
                  "next_offset": min(offset + limit, len(text)), "total_chars": len(text), "sha256": sha256_file(path)}
        return self._event(env, state, tool, "success", output, inputs)

    def _premise_probe(self, env, symbols):
        source = (env.workspace_dir / "public/Main.lean").read_text(encoding="utf-8")
        probe = env.workspace_dir / "_runtime/premise_check.lean"
        # Existing candidate failures must not make an unrelated premise appear
        # unavailable.  Keep the exact declarations and replace only reviewed
        # proof slots with Lean placeholders for this read-only elaboration probe.
        probe_source = source
        for _, (start, end) in sorted(proof_slots(source).items(), key=lambda item: item[1][0], reverse=True):
            probe_source = probe_source[:start] + "\nby sorry\n" + probe_source[end:]
        probe.write_text(probe_source + "\n" + "\n".join(f"#check {name}" for name in symbols) + "\n", encoding="utf-8", newline="\n")
        return self._public_compile_result(env, self._compile(probe))

    def _search_names(self, env, queries):
        roots = []
        project = self.runtime.get("project_dir")
        if project and Path(project).is_dir():
            roots.append(Path(project))
        names = []
        declaration = re.compile(r"(?m)^\s*(?:theorem|lemma|def|abbrev|class|structure)\s+([A-Za-z_][\w'.]*)")
        local_source = (env.workspace_dir / "public/Main.lean").read_text(encoding="utf-8")
        names.extend(name for name in declaration.findall(local_source)
                     if any(query.casefold() in name.casefold() for query in queries))
        files_seen = 0
        for root in roots:
            for path in root.rglob("*.lean"):
                files_seen += 1
                if len(names) >= 120 or files_seen > 800:
                    break
                try:
                    text = path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for name in declaration.findall(text):
                    if any(query.casefold() in name.casefold() for query in queries):
                        names.append(name)
                        if len(names) >= 120:
                            break
        return list(dict.fromkeys(names))

    def _premise_rows(self, env, symbols, stdout):
        packet_targets = {str(row["declaration_name"]) for row in self._obligations_contract(env)}
        rows = []
        for name in symbols:
            # Lean pretty-prints universe-polymorphic declarations as
            # `Name.{u}` or `Name.{u, v}`.  The universe annotation is not part
            # of the declaration name submitted to `#check`, so accept it only
            # as an optional suffix before the type separator.
            available = bool(re.search(
                rf"(?m)^\s*{re.escape(name)}(?:\.\{{[^}}\r\n]+\}})?(?:\s|:)",
                stdout,
            ))
            eligible = available and name not in packet_targets
            row = {"name": name, "available": available, "eligible": eligible}
            if available and not eligible:
                row["ineligibility_reason"] = "packet_target_declaration"
            rows.append(row)
        return rows

    def execute_tool(self, env, tool_name, arguments=None):
        args = dict(arguments or {})
        if tool_name in ("read_public_source", "read_artifact"):
            return self._read(env, tool_name, args)
        state, inputs = self._state(env), self.versions(env)
        try:
            if tool_name == "inspect_obligations":
                source = (env.workspace_dir / "public/Main.lean").read_text(encoding="utf-8")
                output = {"module_hash": inputs["module_hash"], "obligations": self._obligation_rows(env, source),
                          "latest_execution": state.get("latest_execution"),
                          "elaboration_probe": self._public_compile_result(
                              env, self._compile(env.workspace_dir / "public/Main.lean")),
                          "status": "complete"}
                self._store(env, state, "inspection", output, inputs, tool_name)
                output["artifact"] = state["artifacts"]["inspection"]
                return self._event(env, state, tool_name, "success", output, inputs)
            if tool_name == "search_premises":
                queries = [str(value) for value in args["queries"]]
                exact_queries = [value for value in queries if re.fullmatch(
                    r"[A-Za-z_][\w']*(?:\.[A-Za-z_][\w']*)+", value)]
                proposed = list(dict.fromkeys([*[str(value) for value in args.get("symbols", [])], *exact_queries]))
                discovered = self._search_names(env, queries)
                symbols = list(dict.fromkeys([*proposed, *discovered]))[:12]
                result = self._premise_probe(env, symbols) if symbols else {"returncode": 1, "stdout": "", "stderr": "No candidate symbols found"}
                stdout = result.get("stdout", "")
                checked = self._premise_rows(env, symbols, stdout)
                output = {"queries": queries, "proposed_symbols": proposed, "checked_symbols": symbols,
                          "checked_declarations": checked, "check_result": result,
                          "all_available": bool(checked) and all(row["available"] for row in checked),
                          "eligible_declarations": [row["name"] for row in checked if row["eligible"]],
                          "source": "pinned Lean/Mathlib"}
                self._store(env, state, "premise_search", output, inputs, tool_name)
                output["artifact"] = state["artifacts"]["premise_search"]
                return self._event(env, state, tool_name, "success", output, inputs)
            if tool_name == "check_premises":
                symbols = list(dict.fromkeys(str(value) for value in args["symbols"]))[:12]
                result = self._premise_probe(env, symbols)
                stdout = result.get("stdout", "")
                checked = self._premise_rows(env, symbols, stdout)
                output = {"checked_declarations": checked, "check_result": result,
                          "all_available": all(row["available"] for row in checked),
                          "eligible_declarations": [row["name"] for row in checked if row["eligible"]],
                          "source": "pinned Lean/Mathlib"}
                self._store(env, state, "premise_check", output, inputs, tool_name)
                output["artifact"] = state["artifacts"]["premise_check"]
                return self._event(env, state, tool_name, "success", output, inputs)
            if tool_name == "write_strategy":
                output = {**args, "unverified_assessment": True, "module_hash": inputs["module_hash"]}
                self._store(env, state, "strategy", output, inputs, tool_name)
                output["artifact"] = state["artifacts"]["strategy"]
                return self._event(env, state, tool_name, "success", output, inputs)
            if tool_name == "write_obligation_proof":
                return self._apply_updates(env, state, tool_name, {args["target"]: args["content"]},
                                           evidence_refs=args.get("evidence_refs", ()))
            if tool_name == "integrate_proofs":
                updates = {row["target"]: row["content"] for row in args["updates"]}
                if len(updates) != len(args["updates"]):
                    raise ValueError("Duplicate target in integration update")
                return self._apply_updates(env, state, tool_name, updates, evidence_refs=args.get("evidence_refs", ()))
            if tool_name == "compile_module":
                result = self._public_compile_result(
                    env, self._compile(env.workspace_dir / "public/Main.lean"))
                output = {"result": result, "input_versions": inputs}
                state["latest_execution"] = output
                self._store(env, state, "compilation", output, inputs, tool_name)
                output["artifact"] = state["artifacts"]["compilation"]
                return self._event(env, state, tool_name, "success" if result["returncode"] == 0 else "failed", output, inputs)
            if tool_name == "write_diagnosis":
                output = {**args, "unverified_assessment": True, "input_versions": inputs}
                self._store(env, state, "diagnosis", output, inputs, tool_name)
                output["artifact"] = state["artifacts"]["diagnosis"]
                return self._event(env, state, tool_name, "success", output, inputs)
            if tool_name == "repair_obligation":
                return self._apply_updates(env, state, tool_name, {args["target"]: args["content"]}, evidence_refs=args["evidence_refs"])
            if tool_name == "verify_module":
                return self._verify(env, state, inputs, tool_name)
            return self._event(env, state, tool_name, "invalid_output", {"error": "Unknown tool"}, inputs)
        except (KeyError, TypeError, ValueError, OSError) as error:
            return self._event(env, state, tool_name, "invalid_output", {"error_type": type(error).__name__, "error": str(error)}, inputs)

    def _verify(self, env, state, inputs, tool_name):
        source = (env.workspace_dir / "public/Main.lean").read_text(encoding="utf-8")
        execution = state.get("latest_execution")
        fresh_compile = bool(execution and execution["input_versions"] == inputs and execution["result"]["returncode"] == 0)
        skeleton_ok = canonical_hash(immutable_skeleton(source), 64) == state["immutable_skeleton_sha256"]
        placeholders = bool(re.search(r"\b(?:sorry|admit)\b", "\n".join(proof_bodies(source).values())))
        contract = self._contract(env)
        forbidden = set(contract.get("forbidden_proof_dependencies", []))
        used_forbidden = sorted(name for name in forbidden if any(re.search(rf"(?<![\w.]){re.escape(name)}(?![\w.])", body)
                                                                  for body in proof_bodies(source).values()))
        names = [row["declaration_name"] for row in self._obligations_contract(env)]
        probe = env.workspace_dir / "_runtime/verify_module.lean"
        probe.write_text(source + "\n" + "\n".join(f"#print axioms {name}" for name in names) +
                         dependency_probe(names, forbidden) + "\n", encoding="utf-8", newline="\n")
        result = self._public_compile_result(env, self._compile(probe))
        groups = re.findall(r"depends on axioms:\s*\[([^\]]*)\]", result.get("stdout", ""))
        allowed = set(contract.get("allowed_axioms", ["propext", "Classical.choice", "Quot.sound"]))
        unexpected = sorted({axiom.strip() for group in groups for axiom in group.split(",") if axiom.strip() and axiom.strip() not in allowed})
        verified_targets = [name for name in names if name in result.get("stdout", "")]
        dependency_probe_passed = not forbidden or "RBV2_DEPENDENCIES_OK" in result.get("stdout", "")
        checks = {
            "immutable_statements": skeleton_ok,
            "no_forbidden_placeholders": not placeholders,
            "fresh_compilation": fresh_compile,
            "kernel_assumptions": result["returncode"] == 0 and len(verified_targets) == len(names) and not unexpected,
            "forbidden_dependencies": not used_forbidden and dependency_probe_passed,
        }
        output = {"passed": all(checks.values()), "checks": checks, "verified_targets": verified_targets,
                  "kernel_probe": result, "unexpected_axioms": unexpected, "forbidden_dependencies": used_forbidden,
                  "transitive_dependency_probe_passed": dependency_probe_passed,
                  "input_versions": inputs}
        self._store(env, state, "verification", output, inputs, tool_name)
        output["artifact"] = state["artifacts"]["verification"]
        return self._event(env, state, tool_name, "success" if output["passed"] else "failed", output, inputs)

    def record_contract_error(self, env, error):
        state, inputs = self._state(env), self.versions(env)
        self._event(env, state, "executor_generation", "invalid_output", {
            "code": error.get("code"), "message": error.get("message"), "role": error.get("role"),
        }, inputs)

    def terminal_status(self, env):
        observation = self.public_observation(env)
        return {"terminal": observation["terminal"], "reason": "verified_module" if observation["terminal"] else "module_incomplete"}

    def validate_postcondition(self, env):
        return self.terminal_status(env)

