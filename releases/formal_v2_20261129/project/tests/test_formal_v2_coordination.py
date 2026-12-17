from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from routing_benchmark.v4.artifacts.manifest import load_manifest, validate_artifact_pack
from routing_benchmark.v4.domain_packets.roles import role_cards_for
from routing_benchmark.v4.execution.adapters.formal_coordination_v2 import (
    ADAPTER_ID,
    ROLE_TOOLS,
    FormalCoordinationV2Adapter,
    immutable_skeleton,
    proof_bodies,
    replace_proofs,
)
from routing_benchmark.v4.execution.formal_coordination_actor import (
    FormalCoordinationRoleActor,
    RoleBoundFormalActor,
)
from routing_benchmark.v4.execution.registry import live_adapter_for_manifest
from routing_benchmark.v4.execution.predefined_workflow import PredefinedWorkflowPolicy
from routing_benchmark.v4.execution.shared_runner import SharedTrajectoryRunner
from routing_benchmark.v4.execution import final_evaluation


PROJECT = Path(__file__).resolve().parents[1]
PACK = PROJECT / "data/RoutingBench/formal_v2_pilot_20261126/packs/formal_proof_v2/formal-v2-01-dependent-arithmetic"


def materialize(tmp_path):
    adapter = FormalCoordinationV2Adapter()
    adapter.configure_runtime({})
    env = adapter.materialize(PACK / "manifest.json", tmp_path / "workspace")
    return adapter, env


def successful_compile(names):
    return {
        "returncode": 0,
        "stdout": "\n".join(f"'{name}' does not depend on any axioms" for name in names) + "\n",
        "stderr": "",
    }


def test_pilot_pack_and_live_registry():
    report = validate_artifact_pack(PACK)
    assert report["valid"], report
    manifest = load_manifest(PACK)
    assert manifest.adapter_id == ADAPTER_ID
    assert isinstance(live_adapter_for_manifest(manifest), FormalCoordinationV2Adapter)


def test_role_pool_matches_adapter_contract():
    roles = role_cards_for("formal_proof_v2")
    configured = json.loads((PROJECT / "config/shared_environment/formal_v2_roles.json").read_text(encoding="utf-8"))
    assert configured == roles
    assert {row["agent_id"] for row in roles} == set(ROLE_TOOLS)
    assert all(set(row) == {"agent_id", "role_goal", "use_when", "avoid_when", "expected_outputs"} for row in roles)


def test_materialization_excludes_private_files(tmp_path):
    adapter, env = materialize(tmp_path)
    assert not list(env.workspace_dir.rglob("Reference.lean"))
    observation = json.dumps(adapter.public_observation(env), ensure_ascii=False)
    assert "Reference.lean" not in observation
    assert "evaluator_contract" not in observation


def test_two_obligations_update_independently_and_preserve_skeleton(tmp_path):
    adapter, env = materialize(tmp_path)
    path = env.workspace_dir / "public/Main.lean"
    original = path.read_text(encoding="utf-8")
    result = adapter.execute_tool(env, "integrate_proofs", {"updates": [
        {"target": "double", "content": "by omega"},
        {"target": "quadruple", "content": "by omega"},
    ]})
    assert result.status == "success"
    current = path.read_text(encoding="utf-8")
    bodies = proof_bodies(current)
    assert bodies["double"] == "by omega"
    assert bodies["quadruple"] == "by omega"
    assert bodies["combine"] == "by sorry"
    assert immutable_skeleton(current) == immutable_skeleton(original)


def test_rejected_mutation_is_recorded_without_changing_source(tmp_path):
    adapter, env = materialize(tmp_path)
    path = env.workspace_dir / "public/Main.lean"
    before = path.read_bytes()
    result = adapter.execute_tool(env, "write_obligation_proof", {"target": "double", "content": "by\n  run_tac pure ()"})
    assert result.status == "invalid_output"
    assert path.read_bytes() == before
    assert "rejected_candidate" in adapter.public_observation(env)["artifacts"]


def test_mutation_accepts_declaration_name_alias_and_records_resolution(tmp_path):
    adapter, env = materialize(tmp_path)
    result = adapter.execute_tool(env, "write_obligation_proof", {
        "target": "rr_double", "content": "by omega", "evidence_refs": [],
    })
    assert result.status == "success"
    assert result.output["updated_targets"] == ["double"]
    assert result.output["submitted_targets"] == ["rr_double"]
    assert result.output["target_resolutions"] == [{
        "submitted": "rr_double", "obligation_id": "double",
        "declaration_name": "rr_double", "matched_by": "declaration_name",
    }]


def test_artifact_id_alias_is_accepted_for_read_and_repair_provenance(tmp_path):
    adapter, env = materialize(tmp_path)
    diagnosis = adapter.execute_tool(env, "write_diagnosis", {
        "target": "double", "observed_error": "test failure", "location": "rr_double",
        "likely_cause": "test", "repair_constraints": ["preserve statement"], "uncertainty": "low",
    })
    artifact_id = diagnosis.output["artifact"]["artifact_id"]
    read = adapter.execute_tool(env, "read_artifact", {"artifact": artifact_id})
    assert read.status == "success"
    assert read.output["artifact"] == "diagnosis"
    assert read.output["artifact_id"] == artifact_id
    repaired = adapter.execute_tool(env, "repair_obligation", {
        "target": "rr_double", "content": "by omega", "evidence_refs": [artifact_id],
    })
    assert repaired.status == "success"
    assert repaired.output["evidence_ref_resolutions"][0]["key"] == "diagnosis"
    assert repaired.output["artifact"]["input_refs"][0]["artifact_id"] == artifact_id


def test_mutation_tool_contract_distinguishes_artifact_refs_from_lean_names(tmp_path):
    adapter, env = materialize(tmp_path)
    tools = {tool.name: tool for tool in adapter.tool_spec(env, "Obligation Proof Builder")}
    schema = tools["write_obligation_proof"].input_schema
    description = schema["properties"]["evidence_refs"]["description"]
    assert "artifact map key or exact artifact_id" in description
    assert "Lean theorem/declaration names are not artifact references" in description

    rejected = adapter.execute_tool(env, "write_obligation_proof", {
        "target": "double", "content": "by omega", "evidence_refs": ["Nat.add_assoc"],
    })
    assert rejected.status == "invalid_output"
    assert "Unknown public artifact refs" in rejected.output["error"]
    assert "Lean theorem/declaration names are not artifact refs" in rejected.output["error"]


def test_premise_utility_excludes_packet_targets_and_checks_exact_queries(tmp_path):
    adapter, env = materialize(tmp_path)
    adapter._premise_probe = lambda env, symbols: {
        "returncode": 0,
        "stdout": "Nat.add_assoc (a b c : Nat) : a + b + c = a + (b + c)\n"
                  "Set.Subset.trans.{u} {α : Type u} {a b c : Set α} "
                  "(ab : a ⊆ b) (bc : b ⊆ c) : a ⊆ c\n"
                  "rr_double (n : Nat) : 2 * n = n + n\n",
        "stderr": "",
    }
    result = adapter.execute_tool(env, "search_premises", {
        "queries": ["Nat.add_assoc", "Set.Subset.trans"], "symbols": ["rr_double"],
    })
    assert result.status == "success"
    rows = {row["name"]: row for row in result.output["checked_declarations"]}
    assert rows["Nat.add_assoc"] == {"name": "Nat.add_assoc", "available": True, "eligible": True}
    assert rows["Set.Subset.trans"] == {
        "name": "Set.Subset.trans", "available": True, "eligible": True,
    }
    assert rows["rr_double"]["available"] is True
    assert rows["rr_double"]["eligible"] is False
    assert rows["rr_double"]["ineligibility_reason"] == "packet_target_declaration"
    assert result.output["eligible_declarations"] == ["Nat.add_assoc", "Set.Subset.trans"]


def test_compile_freshness_and_terminal_verification(tmp_path):
    adapter, env = materialize(tmp_path)
    reference = (PACK / "private/Reference.lean").read_text(encoding="utf-8")
    updates = [{"target": key, "content": value} for key, value in proof_bodies(reference).items()]
    assert adapter.execute_tool(env, "integrate_proofs", {"updates": updates}).status == "success"
    names = ["rr_double", "rr_quadruple", "rr_combine"]
    adapter._compile = lambda path: successful_compile(names)
    assert adapter.execute_tool(env, "compile_module").status == "success"
    verified = adapter.execute_tool(env, "verify_module")
    assert verified.status == "success"
    assert adapter.terminal_status(env)["terminal"] is True
    assert adapter.execute_tool(env, "write_obligation_proof", {"target": "double", "content": "by\n  omega"}).status == "success"
    observation = adapter.public_observation(env)
    assert observation["artifacts"]["compilation"]["fresh"] is False
    assert observation["terminal"] is False


def test_verifier_requires_fresh_successful_compile(tmp_path):
    adapter, env = materialize(tmp_path)
    result = adapter.public_preconditions(env, "Kernel and Dependency Verifier")
    assert result.executable is False
    assert "fresh successful compilation" in result.reasons[0].lower()


class FakeCompletions:
    def __init__(self):
        self.requests = []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        content = json.dumps({"tool": "write_strategy", "arguments": {"obligations": [{"obligation_id": "double", "approach": "omega"}], "unresolved_evidence": []}})
        usage = SimpleNamespace(model_dump=lambda: {"prompt_tokens": 10, "completion_tokens": 8})
        return SimpleNamespace(model="test-model", id="generation-1", usage=usage,
                               choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")])


def test_role_actor_logs_profile_and_uses_typed_work_product(tmp_path):
    adapter, env = materialize(tmp_path)
    completions = FakeCompletions()
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    actor = FormalCoordinationRoleActor(client, "test-model", max_tokens=100,
        profile_metadata={"role": "Proof Strategy Analyst", "native_prompt_format": "openai_chat"})
    role = next(row for row in role_cards_for("formal_proof_v2") if row["agent_id"] == "Proof Strategy Analyst")
    result = actor.execute(env=env, adapter=adapter, action="Proof Strategy Analyst", role_profile=role, task="test")
    assert result["status"] == "success"
    assert result["requests"][0]["executor_profile"]["role"] == "Proof Strategy Analyst"
    assert "strategy" in adapter.public_observation(env)["artifacts"]


def test_formal_v2_structured_output_schema_is_sent_to_provider(tmp_path):
    adapter, env = materialize(tmp_path)
    completions = FakeCompletions()
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    actor = FormalCoordinationRoleActor(client, "test-model", max_tokens=100, structured_outputs=True)
    role = next(row for row in role_cards_for("formal_proof_v2") if row["agent_id"] == "Proof Strategy Analyst")
    result = actor.execute(env=env, adapter=adapter, action="Proof Strategy Analyst", role_profile=role, task="test")
    assert result["status"] == "success"
    response_format = completions.requests[0]["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    assert response_format["json_schema"]["schema"]["oneOf"]


def test_bare_typed_arguments_bind_only_to_unique_work_tool(tmp_path):
    adapter, env = materialize(tmp_path)

    class BareDiagnosisCompletions(FakeCompletions):
        def create(self, **kwargs):
            self.requests.append(kwargs)
            content = json.dumps({
                "target": "double", "observed_error": "type mismatch", "location": "Main.lean:8",
                "likely_cause": "wrong lemma", "repair_constraints": ["preserve statement"],
                "uncertainty": "low",
            })
            usage = SimpleNamespace(model_dump=lambda: {"prompt_tokens": 10, "completion_tokens": 8})
            return SimpleNamespace(model="test-model", id="generation-1", usage=usage,
                                   choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")])

    completions = BareDiagnosisCompletions()
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    actor = FormalCoordinationRoleActor(client, "test-model", max_tokens=100)
    role = next(row for row in role_cards_for("formal_proof_v2") if row["agent_id"] == "Formal Failure Diagnostician")
    result = actor.execute(env=env, adapter=adapter, action="Formal Failure Diagnostician", role_profile=role, task="test")
    assert result["status"] == "success"
    assert result["tool_events"][0]["tool_call"]["name"] == "write_diagnosis"
    assert "diagnosis" in adapter.public_observation(env)["artifacts"]


def test_role_bound_actor_does_not_choose_fallback_role(tmp_path):
    adapter, env = materialize(tmp_path)
    actor = RoleBoundFormalActor({})
    result = actor.execute(env=env, adapter=adapter, action="Proof Repair Specialist", role_profile={}, task="test")
    assert result["status"] == "invalid_output"
    assert result["contract_error"]["code"] == "missing_role_binding"


def test_shared_runner_records_replayable_scripted_trajectory(tmp_path):
    adapter = FormalCoordinationV2Adapter()
    adapter.configure_runtime({})
    names = ["rr_double", "rr_quadruple", "rr_combine"]
    adapter._compile = lambda path: successful_compile(names)
    reference = proof_bodies((PACK / "private/Reference.lean").read_text(encoding="utf-8"))

    class ScriptedActor:
        def __init__(self):
            self.targets = iter(reference.items())

        def execute(self, *, env, adapter, action, role_profile, task):
            if action == "Obligation Proof Builder":
                target, content = next(self.targets)
                result = adapter.execute_tool(env, "write_obligation_proof", {"target": target, "content": content})
            elif action == "Lean Compiler Executor":
                result = adapter.execute_tool(env, "compile_module")
            elif action == "Kernel and Dependency Verifier":
                result = adapter.execute_tool(env, "verify_module")
            else:
                raise AssertionError(action)
            return {"status": result.status, "raw_output": result.observable_message,
                    "tool_events": [{"tool_call": {"name": result.tool_name}, "tool_result": result.to_dict()}],
                    "responses": [], "requests": []}

    sequence = ["Obligation Proof Builder"] * 3 + ["Lean Compiler Executor", "Kernel and Dependency Verifier"]
    runner = SharedTrajectoryRunner(router=PredefinedWorkflowPolicy(sequence), actor=ScriptedActor(), max_calls=8)
    output = tmp_path / "episode"
    report = runner.run(manifest_path=PACK / "manifest.json", adapter=adapter,
                        workspace=output / "workspace", output_dir=output,
                        roles=role_cards_for("formal_proof_v2"), seed=42)
    assert report["passed"] is True
    states = [json.loads(line) for line in (output / "decision_states.jsonl").read_text(encoding="utf-8").splitlines()]
    assert states[-1]["observation"]["current_state"]["terminal"] is True
    assert all(row["router_visible_private_reference"] is False for row in states)
    assert all(row["observation"]["constraints"]["allowed_actions"][-1] == "STOP" for row in states)


def test_independent_evaluator_reconstructs_final_module(tmp_path):
    episode = tmp_path / "formal-v2-01-dependent-arithmetic"
    adapter = FormalCoordinationV2Adapter()
    adapter.configure_runtime({})
    env = adapter.materialize(PACK / "manifest.json", episode / "workspace")
    reference = proof_bodies((PACK / "private/Reference.lean").read_text(encoding="utf-8"))
    adapter.execute_tool(env, "integrate_proofs", {"updates": [{"target": key, "content": value} for key, value in reference.items()]})
    names = ["rr_double", "rr_quadruple", "rr_combine"]
    evaluator_adapter = FormalCoordinationV2Adapter()
    evaluator_adapter._compile = lambda path: successful_compile(names)
    original = final_evaluation.adapter_for_manifest
    final_evaluation.adapter_for_manifest = lambda manifest: evaluator_adapter
    try:
        report = final_evaluation.audit_domain(
            episode,
            {"domain": "formal_proof_v2", "packet_root": str(PROJECT / "data/RoutingBench/formal_v2_pilot_20261126")},
            PROJECT,
        )
    finally:
        final_evaluation.adapter_for_manifest = original
    assert report["status"] == "PASS", report
    assert report["evaluator_only"] is True
    assert report["candidate_module_sha256"]
