"""Opt-in Structured Data actor: bounded batches and lossless visible evidence."""
from copy import deepcopy
import json
import re

import jsonschema

from .shared_actor import SharedRoleActor, RoleTransportError

PROTOCOL = 'structured_bounded.v1'
FINAL_TOOLS = {'submit_answer', 'verify_answer', 'diagnose_failure'}
INSTRUCTION = (
    'Return one JSON object. For one call use {"tool":"an allowed tool","arguments":{},"continue":false}. '
    'For two independent calls use {"calls":[{"tool":"an allowed tool","arguments":{}},{"tool":"an allowed tool","arguments":{}}],"continue":false}. '
    'All referenced artifacts must already exist before the batch. '
    'Only use tools of your current role. continue is optional and defaults to false. Set continue=true only if you need to see results and do more work in this role; '
    'otherwise return control after these calls. At most 3 tool calls and 3 model requests per role turn. '
    'Submit, verify and diagnose must stand alone and end the turn. An error ends the turn. '
    'public_context is the current authoritative state; observed_tool_results/observed_reads retain evidence already shown. '
    'execution_trace records earlier calls in this turn. Do not choose another role or invent tool results.'
)


class VisibleEvidence:
    """Retain previously exposed facts, including output richer than its preview."""
    def __init__(self):
        self.artifacts, self.outputs, self.reads = {}, [], []

    def observe_output(self, output):
        if not isinstance(output, dict): return
        if output.get('content') is not None and 'artifact_id' in output and 'offset' in output:
            if output not in self.reads: self.reads.append(deepcopy(output))
        elif output not in self.outputs:
            self.outputs.append(deepcopy(output))

    def project(self, current):
        context = deepcopy(current)
        self.artifacts.update(deepcopy(context.get('artifacts', {})))
        self.observe_output(context.get('last_read'))
        self.observe_output((context.get('last_attempt') or {}).get('result'))
        fresh = {x['artifact_id']: x['fresh'] for x in context.get('artifact_index', [])}
        for ref, item in self.artifacts.items():
            if ref not in context['artifacts']:
                context['artifacts'][ref] = {**deepcopy(item), 'fresh': fresh.get(ref, False)}
        extras = []
        for output in self.outputs:
            if output in [(context.get('last_attempt') or {}).get('result'), (context.get('last_failure') or {}).get('result')]:
                continue
            ref = output.get('artifact_id')
            if ref in context['artifacts'] and output.get('data') == context['artifacts'][ref]['data']:
                continue
            extras.append({'output': deepcopy(output), **({'fresh': fresh.get(ref, False)} if ref else {})})
        reads = [{**deepcopy(x), 'fresh': fresh.get(x['artifact_id'], False)} for x in self.reads if x != context.get('last_read')]
        if extras: context['observed_tool_results'] = extras
        if reads: context['observed_reads'] = reads
        return context


class StructuredBoundedActor(SharedRoleActor):
    def __init__(self, *args, max_tool_calls=3, **kwargs):
        if not 1 <= max_tool_calls <= 3:
            raise ValueError('structured_bounded.v1 permits 1-3 model requests per role')
        super().__init__(*args, max_tool_calls=max_tool_calls, **kwargs)

    def execute(self, *, env, adapter, action, role_profile, task):
        if adapter.adapter_id != 'structured_data.table_qa.v2.4':
            raise ValueError('structured_bounded.v1 requires Structured Data v2.4')
        tools = list(adapter.tool_spec(env, action, role_profile))
        allowed = {t.name: t for t in tools}
        events, requests, responses, trace, skipped = [], [], [], [], []
        ledger = VisibleEvidence()
        initial_context = adapter.executor_context(env, action, role_profile)
        ledger.project(initial_context)
        batches, final = [], ''

        def finish(status, reason, contract_error=None, **extra):
            turn = {'protocol': PROTOCOL, 'role': action, 'status': status, 'stop_reason': reason,
                    'model_requests': len(requests), 'tool_calls': len(events), 'steps': trace,
                    'batches': batches, 'skipped_calls': skipped}
            # A batch may finish without another model request. Expose any
            # result richer than the final preview to the router/next role too.
            context = adapter.executor_context(env, action, role_profile)
            visible_outputs = []
            for event in events:
                output = event['tool_result']['output']
                if output == (context.get('last_attempt') or {}).get('result') or output == context.get('last_read'):
                    continue
                ref = output.get('artifact_id')
                if ref in context['artifacts'] and output.get('data') == context['artifacts'][ref]['data']:
                    continue
                if output not in visible_outputs: visible_outputs.append(deepcopy(output))
            adapter.record_executor_turn(env, turn, visible_outputs=visible_outputs)
            result = {'status': status, 'raw_output': final, 'tool_events': events,
                      'requests': requests, 'responses': responses, 'executor_turn': turn,
                      'visible_outputs': visible_outputs, **extra}
            if contract_error: result['contract_error'] = contract_error
            return result

        def reject(raw, code, message, field=None, call=None):
            error = {'role': action, 'code': code, 'message': message, 'field': field,
                     'tool': call.get('tool') if isinstance(call, dict) else None,
                     'submitted_output': raw}
            if isinstance(call, dict): error['batch_call'] = deepcopy(call)
            return finish('invalid_output', code, error)

        if not tools: return reject('', 'invalid_role', 'No executable tool for the selected role.')
        envelope = {
            'type': 'object', 'additionalProperties': False, 'required': ['calls'],
            'properties': {
                'continue': {'type': 'boolean'},
                'calls': {'type': 'array', 'minItems': 1, 'maxItems': 2,
                          'items': {'type': 'object', 'additionalProperties': False,
                                    'required': ['tool', 'arguments'],
                                    'properties': {'tool': {'type': 'string'}, 'arguments': {'type': 'object'}}}},
            },
        }
        single_envelope = {
            'type': 'object', 'additionalProperties': False, 'required': ['tool','arguments'],
            'properties': {'tool': {'type':'string'}, 'arguments': {'type':'object'}, 'continue': {'type':'boolean'}},
        }
        for request_index in range(self.max_tool_calls):
            current = adapter.executor_context(env, action, role_profile)
            payload = {'task': task, 'role': role_profile, 'allowed_tools': [t.to_dict() for t in tools],
                'constraints': {'perform_only_selected_role': True, 'private_reference_visible': False, 'do_not_choose_next_agent': True},
                'public_context': ledger.project(current), 'execution_trace': deepcopy(trace),
                'turn_budget': {'model_requests_remaining': self.max_tool_calls-request_index, 'tool_calls_remaining': 3-len(events)}}
            messages = [{'role': 'system', 'content': 'You are a bounded executor in a multi-agent workflow.'},
                        {'role': 'user', 'content': INSTRUCTION + '\n' + json.dumps(payload, ensure_ascii=False)}]
            options = self.request_options_for(tools=tools, action=action, adapter=adapter)
            requests.append({'model': self.model, 'messages': deepcopy(messages), 'max_tokens': self.max_tokens, 'temperature': 0,
                             **self.request_options, **options, 'executor_profile': {**self.profile_metadata, 'protocol': PROTOCOL}})
            try:
                raw, metadata = self._query(messages, request_options=options)
            except RoleTransportError as error:
                details = {**error.diagnostics, 'failure_origin': 'executor_service',
                           'error_type': error.cause_type, 'http_status': error.http_status}
                return finish('transport_error', 'executor_service', **details)
            final = raw
            if metadata.get('request_sent') is False: requests[-1]['request_sent'] = False
            else: responses.append({'raw_output': raw, 'metadata': metadata})
            if metadata.get('generation_error'):
                return reject(raw, metadata['generation_error'], metadata.get('error_message', 'Generation failed'), 'output')
            if not raw.strip(): return reject(raw, 'empty_output', 'The executor returned an empty response.', 'output')
            block = re.search(r'```(?:json)?\s*\n(.*?)```', raw, re.S)
            try:
                parsed = json.loads(block.group(1) if block else raw)
            except ValueError as error:
                return reject(raw, 'invalid_json', f'Invalid JSON: {error.msg} at character {error.pos}. Return one complete JSON object.', 'output')
            try:
                jsonschema.validate(parsed, envelope if isinstance(parsed,dict) and 'calls' in parsed else single_envelope)
            except jsonschema.ValidationError as error:
                field = '.'.join(map(str,error.absolute_path)) or 'output'
                return reject(raw, 'batch_schema', f'{error.message} Use tool/arguments/continue for one call, or calls/continue for a batch.', field)
            parsed.setdefault('continue', False)
            if 'calls' not in parsed:
                parsed = {'calls': [{'tool':parsed['tool'],'arguments':parsed['arguments']}], 'continue':parsed['continue']}
            calls = parsed['calls']
            batch = {'calls': deepcopy(calls), 'continue': parsed['continue'], 'completed': 0}
            batches.append(batch)
            if len(calls) > 3-len(events):
                skipped.extend(deepcopy(calls))
                return reject(raw, 'tool_call_budget', 'The batch exceeds the visible remaining tool-call budget.', 'calls')
            # Validate every call before any side effect. This also prevents
            # guessing IDs for artifacts that a preceding batch member may create.
            known = {x['artifact_id'] for x in current['artifact_index']}
            for index, call in enumerate(calls):
                name, arguments = call['tool'], call['arguments']
                message = None; code = 'invalid_tool_call'; field = f'calls.{index}'
                if name not in allowed:
                    message = 'Use only a tool allowed for the selected role.'
                else:
                    try: jsonschema.validate(arguments, dict(allowed[name].input_schema))
                    except jsonschema.ValidationError as error:
                        code = 'argument_schema'; field += '.arguments.' + '.'.join(map(str, error.absolute_path))
                        message = f'Expected {error.validator}: {error.validator_value}.' if error.validator in ('maxLength','minLength','minItems','maxItems','required','type') else f'Value violates {error.validator}.'
                if message is None and len(calls) > 1 and (name in FINAL_TOOLS or arguments.get('submit')):
                    code = 'batch_finalization'; message = 'Submit, verify and diagnose must stand alone.'
                if message is None:
                    refs = list(arguments.get('evidence_ids', []))
                    refs += [arguments[key] for key in ('selection_id','artifact_id') if key in arguments]
                    refs += [x['artifact_id'] for x in arguments.get('operands', []) if isinstance(x,dict) and 'artifact_id' in x]
                    missing = next((ref for ref in refs if ref not in known), None)
                    if missing is not None:
                        code = 'batch_reference'; message = (
                            f'Runtime artifact {missing!r} did not exist before this batch. '
                            'Use IDs from artifact_index/artifact_usage; paragraph, row and table IDs are source IDs, not runtime evidence IDs. '
                            'Produce needed artifacts in an earlier request; batch calls cannot consume each other\'s new artifacts.')
                if message:
                    skipped.extend(deepcopy(calls))
                    return reject(raw, code, message, field, call)
            for index, call in enumerate(calls):
                result = adapter.execute_tool(env, call['tool'], call['arguments'], actor_role=action)
                events.append({'tool_call': {'name': call['tool'], 'arguments': deepcopy(call['arguments'])}, 'tool_result': result.to_dict()})
                final = result.observable_message; batch['completed'] += 1
                ledger.observe_output(dict(result.output))
                trace.append({'tool': call['tool'], 'arguments': deepcopy(call['arguments']), 'status': result.status,
                              'artifact_id': result.output.get('artifact_id'), 'cost': result.cost,
                              **{key: result.output[key] for key in ('error','code','field') if key in result.output}})
                if result.status not in ('success','no_progress'):
                    skipped.extend(deepcopy(calls[index+1:]))
                    return finish(result.status, 'tool_error')
                if call['tool'] in FINAL_TOOLS or result.output.get('kind') == 'answer':
                    return finish(result.status, 'role_finalization')
            if not parsed['continue']: break
            if len(events) >= 3: break
        status = events[-1]['tool_result']['status'] if events else 'no_progress'
        if events and all(e['tool_call']['name']=='read_artifact' or e['tool_result']['status']=='no_progress' for e in events):
            status = 'no_progress'
        return finish(status, 'returned_control' if not parsed['continue'] else 'turn_budget')
