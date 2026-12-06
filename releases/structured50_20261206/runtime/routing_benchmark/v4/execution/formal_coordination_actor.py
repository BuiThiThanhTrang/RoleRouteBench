"""Role-bound actor protocol for the heterogeneous Formal Proof v2 pool."""
from __future__ import annotations

from .shared_actor import SharedRoleActor


ROLE_INSTRUCTIONS = {
    "Premise Searcher": "Use bounded search queries and propose exact Lean declaration names for deterministic type-checking. Do not invent availability.",
    "Proof Strategy Analyst": "Produce a dependency-aware strategy artifact. Strategy is analysis, not proof or compilation evidence.",
    "Obligation Proof Builder": "Submit one complete Lean proof body beginning with `by` for the named obligation only.",
    "Proof Module Integrator": "Integrate only the proof bodies supplied in the typed updates list. Preserve every declaration statement.",
    "Formal Failure Diagnostician": "Ground every diagnosis in the visible compiler or verifier evidence and state uncertainty explicitly.",
    "Proof Repair Specialist": "Repair only target proof bodies and cite fresh public failure evidence by artifact key.",
}


class FormalCoordinationRoleActor(SharedRoleActor):
    """One executor profile, retaining the shared typed-tool protocol."""

    def __init__(self, *args, structured_outputs=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.structured_outputs = bool(structured_outputs)

    def request_options_for(self, *, tools, action, adapter):
        if not self.structured_outputs:
            return {}
        alternatives = []
        for tool in tools:
            alternatives.append({
                "type": "object",
                "properties": {
                    "tool": {"const": tool.name},
                    "arguments": dict(tool.input_schema),
                },
                "required": ["tool", "arguments"],
                "additionalProperties": False,
            })
        schema = alternatives[0] if len(alternatives) == 1 else {"oneOf": alternatives}
        return {
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "formal_v2_tool_call",
                    "strict": True,
                    "schema": schema,
                },
            },
        }

    def instruction_for(self, instruction, *, action, adapter, plain_tool):
        suffix = ROLE_INSTRUCTIONS.get(action)
        return instruction if not suffix else instruction + " " + suffix


class RoleBoundFormalActor:
    """Dispatch the router-selected role to its frozen executor profile.

    This wrapper does not choose a role and therefore adds no orchestration
    policy.  Deterministic roles are represented by actors whose sole no-arg
    tool is executed without an LLM request.
    """

    def __init__(self, actors):
        self.actors = dict(actors)

    def execute(self, *, env, adapter, action, role_profile, task):
        actor = self.actors.get(action)
        if actor is None:
            return {
                "status": "invalid_output",
                "raw_output": f"No executor binding for role: {action}",
                "tool_events": [],
                "responses": [],
                "requests": [],
                "contract_error": {"role": action, "code": "missing_role_binding", "message": "No frozen executor profile exists for the selected role."},
            }
        result = actor.execute(env=env, adapter=adapter, action=action, role_profile=role_profile, task=task)
        result["executor_binding"] = dict(actor.profile_metadata)
        return result
