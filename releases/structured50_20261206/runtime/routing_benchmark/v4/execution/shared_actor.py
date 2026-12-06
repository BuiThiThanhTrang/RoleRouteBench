"""Bounded role executor with explicit public context and complete usage metadata."""
from __future__ import annotations
import json
import re
import time
from typing import Any

from .adapters.database import TEXT_TOOLS
from .transport_diagnostics import transport_error_details


class RoleTransportError(RuntimeError):
    def __init__(self,error):
        self.cause_type=type(error).__name__
        self.http_status=getattr(error,'status_code',None)
        self.diagnostics=transport_error_details(error)
        super().__init__(self.cause_type)


class SharedRoleActor:
    def __init__(self, client, model, *, max_tokens=16384, transport_retries=5, timeout_retries=0, max_tool_calls=3,
                 generation_options=None, profile_metadata=None):
        self.client, self.model = client, model
        self.max_tokens = max_tokens
        self.transport_retries = transport_retries
        self.timeout_retries = timeout_retries
        self.max_tool_calls = max_tool_calls
        self.request_options = dict(generation_options or {})
        reserved = {'model', 'messages', 'max_tokens'} & set(self.request_options)
        if reserved:
            raise ValueError(f'Generation options may not override request identity fields: {sorted(reserved)}')
        self.profile_metadata = dict(profile_metadata or {})

    def instruction_for(self, instruction, *, action, adapter, plain_tool):
        return instruction

    def prepare_payload(self, payload, *, adapter, instruction):
        return payload

    def prepare_work_product(self, raw, metadata):
        return raw

    def render_payload(self, payload, adapter):
        rendered = json.dumps(payload, ensure_ascii=False)
        if getattr(adapter, 'adapter_id', '').startswith('formal_proof.lean4.'):
            display = json.loads(rendered)
            source = display['public_context']['state'].pop('source', '')
            display['public_context']['state']['source_rendering'] = 'Verbatim Lean block below'
            rendered = json.dumps(display, ensure_ascii=False) + '\n\nCURRENT LEAN SOURCE\n```lean4\n' + source + '\n```'
        return rendered

    def request_options_for(self, *, tools, action, adapter):
        """Return request options derived from the current public tool contract."""
        return {}

    @staticmethod
    def _is_timeout_error(error):
        """Recognize SDK and HTTP timeout failures without coupling to one client version."""
        current = error
        seen = set()
        timeout_names = {
            'APITimeoutError', 'TimeoutError', 'TimeoutException',
            'ConnectTimeout', 'ReadTimeout', 'WriteTimeout', 'PoolTimeout',
        }
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            if any(base.__name__ in timeout_names for base in type(current).__mro__):
                return True
            current = getattr(current, '__cause__', None) or getattr(current, '__context__', None)
        return getattr(error, 'status_code', None) in (408, 504)

    def _query(self, messages, request_options=None):
        call_options = {**self.request_options, **dict(request_options or {})}
        transport_attempt = 0
        timeout_attempt = 0
        while True:
            started = time.perf_counter()
            try:
                parameters = {'model': self.model, 'messages': messages, 'temperature': 0,
                              'max_tokens': self.max_tokens, **call_options}
                response = self.client.chat.completions.create(**parameters)
                choice = response.choices[0]
                return choice.message.content or '', {'model':response.model, 'generation_id':response.id,
                    'finish_reason':choice.finish_reason, 'usage':response.usage.model_dump() if response.usage else {},
                    'latency_ms':int((time.perf_counter()-started)*1000),
                    'transport_attempt':transport_attempt, 'timeout_attempt':timeout_attempt}
            except Exception as error:
                status = getattr(error,'status_code',None)
                if self._is_timeout_error(error):
                    if timeout_attempt >= self.timeout_retries:
                        raise RoleTransportError(error) from None
                    timeout_attempt += 1
                    retry_index = timeout_attempt
                else:
                    if transport_attempt >= self.transport_retries or status not in (None,409,429,500,502,503):
                        raise RoleTransportError(error) from None
                    transport_attempt += 1
                    retry_index = transport_attempt
                time.sleep(min(2**retry_index,30))

    def execute(self, *, env, adapter, action, role_profile, task):
        tools = list(adapter.tool_spec(env,action,role_profile))
        if not tools:
            return {'status':'invalid_output','raw_output':'No executable tool for role','tool_events':[], 'responses':[]}
        allowed = {t.name:t for t in tools}
        # Legacy Formal v1 accepts an unstructured work product only when the
        # selected tool contract is exactly {content: string}.  Formal v2's
        # write_diagnosis is a typed object and must never be wrapped as content.
        plain_tool = next((
            name for name in ('write_source', 'write_diagnosis')
            if name in allowed
            and set(allowed[name].input_schema.get('properties', {})) == {'content'}
        ), None) if getattr(adapter, 'adapter_id', '').startswith('formal_proof.lean4.') else None
        python_submission = getattr(adapter, 'plain_python_submission', None)
        python_work = python_submission(env, allowed) if python_submission else None
        context = adapter.executor_context(env,action,role_profile) if hasattr(adapter,'executor_context') else {'state':adapter.public_observation(env)}
        payload = {'task':task,'role':role_profile,'public_context':context,
            'allowed_tools':[t.to_dict() for t in tools],
            'constraints':{'perform_only_selected_role':True,'private_reference_visible':False,'do_not_choose_next_agent':True}}
        direct = len(tools)==1 and tools[0].name in TEXT_TOOLS
        direct = direct or (len(tools)==1 and tools[0].name.startswith('write_') and set(tools[0].input_schema.get('properties',{}))=={'content'})
        sql = tools[0].name=='write_sql'
        deterministic = len(tools)==1 and not tools[0].input_schema.get('properties')
        instruction = ('Return ONLY the complete SQLite migration SQL. Do not include transaction control statements because the packet runner supplies the transaction.' if sql else
            'Return only the Lean proof term beginning with by, preserving the immutable task context and statement.' if direct and tools[0].name=='write_source' else
            'Return the complete work product for your selected role; do not claim unobserved tool execution.' if direct else
            'Return one JSON object: {"tool": "an allowed tool", "arguments": {its typed arguments}}. Use only evidence in public context. Bounded reads may precede the role work product; successful work product completes your turn. Do not choose another role.')
        if plain_tool:
            instruction=('Return a Lean proof term or the original theorem declaration with its completed proof. Preserve the original statement and context.' if plain_tool=='write_source' else 'Return your diagnosis grounded in the public evidence.')+' If you need an artifact fragment first, return JSON {"tool":"read_artifact","arguments":{"artifact":"key","offset":0,"max_chars":8000}}; otherwise return the work product directly. Do not choose another role.'
        if python_work:
            instruction = (
                python_work[2]
                + ' Return Python directly or inside a Python code fence. '
                'If you need more evidence, call read_artifact with the JSON tool schema below. '
                'Do not choose another role.'
            )
        instruction = self.instruction_for(instruction, action=action, adapter=adapter, plain_tool=plain_tool)
        payload = self.prepare_payload(payload, adapter=adapter, instruction=instruction)
        rendered = self.render_payload(payload, adapter)
        messages = [{'role':'system','content':'You are a bounded executor in a multi-agent workflow.'},
                    {'role':'user','content':instruction+'\n'+rendered}]
        call_options = self.request_options_for(tools=tools, action=action, adapter=adapter)
        events, responses, requests = [], [], []
        limit = 1 if direct or deterministic else self.max_tool_calls
        final = ''

        def invalid_output(raw, code, message, *, tool=None, field=None):
            result = {'status':'invalid_output','raw_output':raw,'tool_events':events,'responses':responses,'requests':requests}
            if hasattr(adapter, 'record_contract_error') and getattr(adapter, 'supports_executor_errors', True):
                result['contract_error'] = {
                    'role': action, 'code': code, 'message': message, 'field': field,
                    'tool': tool or (tools[0].name if len(tools) == 1 else None),
                }
                if getattr(adapter, 'supports_error_attempt_context', False):
                    result['contract_error']['submitted_output'] = raw
            return result

        for _ in range(limit):
            if deterministic:
                name, arguments = tools[0].name, {}
            else:
                requests.append({'model':self.model,'messages':list(messages),'max_tokens':self.max_tokens,'temperature':0,
                                 **self.request_options, **call_options, 'executor_profile':self.profile_metadata})
                if getattr(adapter,'adapter_id','').startswith('formal_proof.lean4.'): requests[-1]['executor_payload']=payload
                raw, metadata = self._query(messages, request_options=call_options)
                final = raw
                if metadata.get('request_sent') is False:
                    requests[-1]['request_sent'] = False
                else:
                    responses.append({'raw_output':raw,'metadata':metadata})
                if metadata.get('generation_error'):
                    return invalid_output(raw, metadata['generation_error'], metadata.get('error_message', 'Generation failed'), field='output')
                if not raw.strip():
                    return invalid_output(raw, 'empty_output', 'The executor returned an empty response.')
                raw = self.prepare_work_product(raw, metadata)
                if direct:
                    name, arguments = tools[0].name, {'content':raw}
                else:
                    block = re.search(r'```(?:json)?\s*\n(.*?)```',raw,re.S)
                    try:
                        parsed = json.loads(block.group(1) if block else raw)
                        if not isinstance(parsed, dict):
                            raise TypeError('Tool call must be an object')
                        if 'tool' in parsed:
                            name, arguments = parsed['tool'], parsed.get('arguments', {})
                        else:
                            # Some OpenAI-compatible structured-output servers
                            # return the arguments object directly.  Bind it only
                            # when the role has exactly one authoritative work
                            # tool; typed validation below remains unchanged.
                            if getattr(adapter, 'adapter_id', '') != 'formal_proof.lean4.coordination.v2':
                                raise KeyError('Missing tool name')
                            work_tools = [candidate for candidate in allowed if candidate not in (
                                'inspect_inputs', 'inspect_repository_file', 'search_repository',
                                'read_artifact', 'read_public_source')]
                            if len(work_tools) != 1:
                                raise KeyError('Ambiguous bare arguments object')
                            name, arguments = work_tools[0], parsed
                        if name not in allowed or not isinstance(arguments,dict):
                            raise ValueError('Unauthorized tool')
                    except (ValueError,KeyError,TypeError) as error:
                        if plain_tool:
                            name,arguments=plain_tool,{'content':raw}
                        elif python_work:
                            name, defaults, _, source_field = python_work
                            arguments = {**defaults, source_field: raw}
                        else:
                            if isinstance(error, json.JSONDecodeError):
                                return invalid_output(raw, 'invalid_json', 'The response could not be parsed as JSON.')
                            return invalid_output(raw, 'invalid_tool_call', 'Use an allowed tool with an arguments object.')
            # Typed argument validation is independent of model identity.
            import jsonschema
            try:
                jsonschema.validate(arguments,dict(allowed[name].input_schema))
            except jsonschema.ValidationError as error:
                field = '.'.join(['arguments', *map(str, error.absolute_path)])
                message = f'Value violates the {error.validator} constraint.'
                if error.validator in ('minLength', 'maxLength', 'minItems', 'maxItems', 'required', 'type'):
                    message = f'Expected {error.validator}: {error.validator_value}.'
                return invalid_output(final, 'argument_schema', message, tool=name, field=field)
            if getattr(adapter, 'supports_error_attempt_context', False):
                result = adapter.execute_tool(env,name,arguments,actor_role=action)
            else:
                result = adapter.execute_tool(env,name,arguments)
            events.append({'tool_call':{'name':name,'arguments':arguments},'tool_result':result.to_dict()})
            final = result.observable_message
            # Preserve the proven code actor semantics: reads may precede one
            # authoritative role operation, whose success completes this turn.
            completed_work = result.status=='success' and name not in ('inspect_inputs','inspect_repository_file','search_repository','read_artifact','read_public_source')
            retry_python = (
                python_work and name == python_work[0]
                and result.status == 'invalid_output'
                and result.output.get('error_type') == 'CandidatePolicyError'
            )
            if direct or deterministic or completed_work or (
                result.status not in ('success', 'no_progress') and not retry_python
            ) or len(tools) == 1:
                break
            messages += [{'role':'assistant','content':raw},{'role':'user','content':json.dumps(result.to_dict(),ensure_ascii=False)}]
        status=events[-1]['tool_result']['status'] if events else 'invalid_output'
        if len(tools)>1 and not any(e['tool_call']['name'] not in ('inspect_inputs','inspect_repository_file','search_repository','read_artifact','read_public_source') and e['tool_result']['status']=='success' for e in events):
            if status=='success': status='no_progress'
        return {'status':status, 'raw_output':final,
                'tool_events':events,'responses':responses,'requests':requests}
