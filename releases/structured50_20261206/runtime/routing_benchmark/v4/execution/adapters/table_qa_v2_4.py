"""Versioned 1000-character feedback; unchanged v2.3 tools and task scoring."""
from copy import deepcopy
from dataclasses import replace
from decimal import InvalidOperation
import json

import jsonschema

from .table_qa_v2_3 import TableQAV23Adapter, TOOLS as V23_TOOLS
from .table_qa_v2_3 import bounded
from .common import write_json
from ..base import ToolResult

ADAPTER_ID = 'structured_data.table_qa.v2.4'
FEEDBACK_MAX_CHARS = 1000
TOOLS = dict(V23_TOOLS)
for name, field in (('verify_answer', 'issue'), ('diagnose_failure', 'problem')):
    original = TOOLS[name]
    schema = deepcopy(dict(original.input_schema))
    schema['properties'][field]['maxLength'] = FEEDBACK_MAX_CHARS
    description = original.description.replace('1-250', '1-1000').replace('1–250', '1–1000')
    if name == 'diagnose_failure':
        description += ' problem must be at most 1000 characters.'
    TOOLS[name] = replace(original, input_schema=schema, description=description)


class TableQAV24Adapter(TableQAV23Adapter):
    adapter_id = ADAPTER_ID

    def tool_spec(self, env, action_id, role_profile=None):
        return tuple(TOOLS[t.name] for t in super().tool_spec(env, action_id, role_profile))

    def public_observation(self, env):
        observation = super().public_observation(env)
        turn = self._state(env).get('last_executor_turn')
        if turn is not None: observation['last_executor_turn'] = turn
        outputs = self._state(env).get('last_executor_visible_outputs')
        if outputs:
            fresh = {x['artifact_id']: x['fresh'] for x in observation['artifact_index']}
            observation['last_executor_visible_outputs'] = [
                {'output': item, **({'fresh': fresh.get(item['artifact_id'],False)} if 'artifact_id' in item else {})}
                for item in outputs]
        return observation

    @staticmethod
    def progress_observation(observation):
        return {k:v for k,v in TableQAV23Adapter.progress_observation(observation).items()
                if k not in ('last_executor_turn','last_executor_visible_outputs')}

    def record_executor_turn(self, env, turn, visible_outputs=None):
        state = self._state(env)
        state['last_executor_turn'] = bounded(turn, 16000)
        state['last_executor_visible_outputs'] = visible_outputs or []
        write_json(env.workspace_dir / 'state.json', state)

    def record_contract_error(self, env, error):
        call = error.get('batch_call')
        if not isinstance(call, dict): return super().record_contract_error(env, error)
        output = {'error': error['message'], 'code': error.get('code'), 'field': error.get('field')}
        self._remember(env, call.get('tool'), call.get('arguments'),
                       ToolResult(call.get('tool') or 'executor_output', 'invalid_output', output, error['message']),
                       role=error.get('role'), submitted_output=error.get('submitted_output'))

    def execute_tool(self, env, tool_name, arguments=None, *, actor_role=None):
        if tool_name not in ('verify_answer', 'diagnose_failure'):
            return super().execute_tool(env, tool_name, arguments, actor_role=actor_role)
        # The legacy validators use their own frozen 250-character schemas.
        # Execute only these two versioned feedback operations here; reuse the
        # authoritative _verify, _record, freshness and feedback implementation.
        args = dict(arguments or {})
        state = self._state(env)
        try:
            jsonschema.validate(args, TOOLS[tool_name].input_schema)
            if self._input_versions(env) != state['input_versions']:
                raise ValueError('Immutable public input changed; restore the original packet')
            if tool_name == 'verify_answer':
                ref, changed = self._verify(env, state, args)
            else:
                if not state['last_error']:
                    raise ValueError('No public failure to diagnose')
                ref, changed = self._record(state, 'diagnosis', args)
            item = state['history'][ref]
            issue = item['data'].get('issue') if item['kind'] == 'verification' else None
            if issue:
                state['last_error'] = {'tool': tool_name, 'message': issue}
            elif (changed and item['kind'] == 'verification') or (state['last_error'] or {}).get('tool') == tool_name:
                state['last_error'] = None
            output = {'artifact_id': ref, 'kind': item['kind'], 'data': dict(item['data'])}
            status = 'failed' if issue else 'success' if changed else 'no_progress'
        except (ValueError, KeyError, IndexError, InvalidOperation, jsonschema.ValidationError) as error:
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
