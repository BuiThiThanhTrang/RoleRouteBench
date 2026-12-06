"""Opt-in public readiness review; no gold access or changes to frozen v2.4."""
from copy import deepcopy
from dataclasses import replace
import json

import jsonschema

from .execution.adapters.table_qa_v2_4 import TableQAV24Adapter, TOOLS
from .execution.adapters.common import write_json
from .execution.base import ToolResult

PROTOCOL = 'structured_public_review.v1.reason1000'
ASPECTS = ('scope', 'coverage', 'calculation', 'representation')


def aspect_schema(name):
    return dict(type='object', additionalProperties=False, required=['status', 'reason'], properties={
        'status': {'enum': ['ok', 'problem', 'unknown'] + (['not_applicable'] if name == 'calculation' else [])},
        'reason': {'type': 'string', 'minLength': 1, 'maxLength': 1000, 'pattern': r'\S'}})


REVIEW_SCHEMA = dict(type='object', additionalProperties=False, required=['answer_id', 'review'], properties={
    'answer_id': {'type': 'string', 'minLength': 1, 'maxLength': 250},
    'review': dict(type='object', additionalProperties=False, required=['verdict', *ASPECTS], properties={
        'verdict': {'enum': ['approved', 'needs_revision', 'insufficient_evidence']},
        **{name: aspect_schema(name) for name in ASPECTS}}),
    'issue': {'type': 'string', 'minLength': 1, 'maxLength': 1000, 'pattern': r'\S'}},
    allOf=[{'if': {'properties': {'review': {'properties': {'verdict': {'const': 'approved'}}}}},
            'then': {'not': {'required': ['issue']}}, 'else': {'required': ['issue']}}])

VERIFY = replace(TOOLS['verify_answer'], input_schema=REVIEW_SCHEMA, description=(
    'Review the CURRENT candidate using only the public question and evidence. Supply its answer_id and review: '
    'verdict approved/needs_revision/insufficient_evidence; scope, coverage, calculation, representation each '
    'contain status ok/problem/unknown and a short concrete reason (max1000 chars). Calculation alone may be '
    'not_applicable with a reason. Check scope/filters/groups, whether observed sources suffice for this question, '
    'operation/operands or no calculation, and complete typed values/unit/order/rounding. '
    'Do not require every source or extra steps when the task is already solved. '
    'Approve only when all checks are ok (or calculation not_applicable); otherwise provide issue (max1000 chars). '
    'Empty arguments are not a completed review. Evidence consistency is checked separately; approval is an '
    'agent judgment, not independent correctness.'))


class ReviewReadyTableQAAdapter(TableQAV24Adapter):
    # Bank manifests remain v2.4, byte-identical. The opt-in entrypoint and public
    # completion_review_protocol identify this online contract revision.
    completion_review_protocol = PROTOCOL

    def tool_spec(self, env, action_id, role_profile=None):
        return tuple(VERIFY if t.name == 'verify_answer' else t
                     for t in super().tool_spec(env, action_id, role_profile))

    def _verify_review(self, env, state, args):
        ref = state['current'].get('answer')
        if not ref or not self._fresh(state, ref):
            raise ValueError('No fresh candidate answer to review')
        if args['answer_id'] != ref:
            raise ValueError(f'Review must bind current answer_id {ref!r}; do not review an older candidate')
        review = args['review']; statuses = [review[x]['status'] for x in ASPECTS]
        verdict = review['verdict']
        if verdict == 'approved' and any(s not in ('ok', 'not_applicable') for s in statuses):
            raise ValueError('approved requires every check ok, or calculation not_applicable; resolve problem/unknown first')
        if verdict == 'needs_revision' and 'problem' not in statuses:
            raise ValueError('needs_revision requires a concrete problem check and issue')
        if verdict == 'insufficient_evidence' and 'unknown' not in statuses:
            raise ValueError('insufficient_evidence requires an unknown check and an issue identifying missing information')
        # Reuse the authoritative public checker without recording two runtime
        # artifacts or making agent-reported issues look like evidence failures.
        probe = deepcopy(state)
        consistency_ref, _ = super()._verify(env, probe, {})
        consistency = probe['history'][consistency_ref]['data']
        data = dict(completion_review_protocol=PROTOCOL, answer_id=ref,
            evidence_consistent=consistency['passed'], consistency_issue=consistency.get('issue'),
            review=deepcopy(review), review_issue=args.get('issue'),
            passed=bool(consistency['passed'] and verdict == 'approved'),
            issue=consistency.get('issue') or args.get('issue'))
        return self._record(state, 'verification', data, [ref])

    def execute_tool(self, env, tool_name, arguments=None, *, actor_role=None):
        if tool_name != 'verify_answer':
            return super().execute_tool(env, tool_name, arguments, actor_role=actor_role)
        args = dict(arguments or {}); state = self._state(env)
        try:
            jsonschema.validate(args, REVIEW_SCHEMA)
            if self._input_versions(env) != state['input_versions']:
                raise ValueError('Immutable public input changed; restore the original packet')
            ref, changed = self._verify_review(env, state, args)
            data = state['history'][ref]['data']; issue = data.get('issue')
            if issue:
                state['last_error'] = {'tool': tool_name, 'message': issue}
            elif changed or (state['last_error'] or {}).get('tool') == tool_name:
                state['last_error'] = None
            output = {'artifact_id': ref, 'kind': 'verification', 'data': deepcopy(data)}
            status = 'failed' if issue else 'success' if changed else 'no_progress'
        except (ValueError, KeyError, IndexError, jsonschema.ValidationError) as error:
            message = error.message if isinstance(error, jsonschema.ValidationError) else str(error)
            output = {'error': message}
            if isinstance(error, jsonschema.ValidationError):
                output.update(code='argument_schema', field='arguments.' + '.'.join(map(str, error.absolute_path)))
            state['last_error'] = {'tool': tool_name, 'message': message}
            status = 'invalid_output'
        write_json(env.workspace_dir / 'state.json', state)
        result = ToolResult(tool_name, status, output, json.dumps(output, ensure_ascii=False))
        self._remember(env, tool_name, args, result, role=actor_role)
        return result

    def public_observation(self, env):
        observation = super().public_observation(env)
        ref = observation['current'].get('answer')
        check = observation['verification_status']['artifact_id']
        data = observation['artifacts'].get(check, {}).get('data', {})
        reviewed = bool(check and data.get('completion_review_protocol') == PROTOCOL and data.get('answer_id') == ref)
        verdict = data['review']['verdict'] if reviewed else 'not_reviewed'
        consistency = ('passed' if data['evidence_consistent'] else 'failed') if reviewed else 'not_checked'
        ready = bool(reviewed and consistency == 'passed' and verdict == 'approved')
        observation.update(completion_review_protocol=PROTOCOL, ready_to_stop=ready, terminal=ready,
            evidence_consistency={'status': consistency, 'issue': data.get('consistency_issue') if reviewed else None},
            completion_review={'answer_id': ref, 'artifact_id': check if reviewed else None, 'status': verdict})
        status = observation['task_status']
        if status['candidate_fresh']:
            status['status'] = ('review_not_completed' if not reviewed else
                'evidence_check_failed' if consistency == 'failed' else 'review_' + verdict)
        status.update(ready_to_stop=ready, review_status=verdict, evidence_consistency=consistency,
            public_check_scope='Public evidence consistency and agent review; not independent task correctness.')
        contract = deepcopy(observation['public_execution_contract'])
        contract['completion'] = ('Ready-to-stop requires a fresh candidate, consistent public evidence and an approved '
            'structured review bound to that candidate. terminal is a compatibility alias, not a gold-correctness signal. '
            'One verify_answer action performs both checks; no extra role, source quota or minimum calls required.')
        contract['completion_review_protocol'] = PROTOCOL
        contract['task_status_contract'] = (
            'candidate_missing/stale, review_not_completed, evidence_check_failed or review_<verdict>. '
            'ready_to_stop and terminal require fresh approved review plus evidence consistency; '
            'independent task correctness is unavailable online.')
        contract['feedback_contract']['text_limits']['verify_answer.review.*.reason'] = 1000
        observation['public_execution_contract'] = contract
        return observation
