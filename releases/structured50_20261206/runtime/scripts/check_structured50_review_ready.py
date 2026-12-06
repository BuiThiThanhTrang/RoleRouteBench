"""Deterministic full50 reference checks and offline CLI smoke; no hosted calls."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from unittest.mock import Mock, patch
import yaml

PROJECT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PROJECT))
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.execution.adapters.common import read_json,write_json
from routing_benchmark.v4.execution.structured_single_action import StructuredSingleActionActor,verify_freeze
from routing_benchmark.v4.structured_review import ASPECTS,PROTOCOL,ReviewReadyTableQAAdapter
from scripts.check_structured_reasoning_v2 import resolve_aliases
from scripts.check_structured40_v2_2 import ROLE
from scripts.prepare_structured50_review_ready import BASE,CONFIGS

BANK=PROJECT/'data/RoutingBench/structured_reasoning_official50_20261205'
REPORT=PROJECT/'report/structured50_review_ready_v1_20261205'


def witness_review(env):
    """Synthetic approval for a known executed reference, not an SLM evaluation."""
    state=read_json(env.workspace_dir/'state.json');ref=state['current']['answer']
    deps=state['history'][ref]['depends_on']
    operations=[x['data'].get('operation') for x in state['history'].values() if x['kind']=='calculation']
    checks={
        'scope':dict(status='ok',reason=('Reference checks the public question: '+env.manifest.task)[:240]),
        'coverage':dict(status='ok',reason=('Fresh public evidence used: '+', '.join(deps))[:240]),
        'calculation':dict(status='ok' if operations else 'not_applicable',
            reason=('Executed public operations: '+', '.join(str(x) for x in operations))[:240] if operations else 'The reference answer is a public text/header span; no arithmetic is required.'),
        'representation':dict(status='ok',reason='The reference submits complete typed values with the question-requested unit and rounding.')}
    return {'answer_id':ref,'review':{'verdict':'approved',**checks}}


def execute(adapter,env,role,tool,args):
    roles=read_json(CONFIGS/('single_agent_role.json' if role=='Table QA Agent' else 'roles.json'))
    profile=next(x for x in roles if x['agent_id']==role)
    actor=StructuredSingleActionActor(None,'offline-mock')
    actor._query=Mock(return_value=(json.dumps({'tool':tool,'arguments':args}),{}))
    result=actor.execute(env=env,adapter=adapter,action=role,role_profile=profile,task=env.manifest.task)
    actor._query.assert_called_once()
    assert len(result['requests'])==1 and len(result['tool_events'])==1
    assert result['status'] in ('success','no_progress'),(env.manifest.base_workflow_id,tool,result)
    return result['tool_events'][0]['tool_result']


def main():
    verify_freeze(BASE/'harness_manifest.json',PROJECT)
    manifest=verify_freeze(CONFIGS/'harness_manifest.json',PROJECT)
    REPORT.mkdir(exist_ok=True)
    attempt=REPORT/f'checks_{len(list(REPORT.glob("checks_*")))+1:02}'
    attempt.mkdir(exist_ok=False)
    for name in ('jev','single_agent','predefined'):
        config=yaml.safe_load((CONFIGS/f'{name}_qwen9b.yaml').read_text(encoding='utf-8'))
        old=yaml.safe_load((BASE/f'{name}_qwen9b.yaml').read_text(encoding='utf-8'))
        verify_freeze(CONFIGS/'harness_manifest.json',PROJECT,config)
        assert config['executor']==old['executor'] and config['router']==old['router']
        assert config['max_calls']==12 and config['workers']==1
    roles=read_json(CONFIGS/'roles.json')+read_json(CONFIGS/'single_agent_role.json')
    results=[]
    for path in sorted((BANK/'packs/structured_data_processing').glob('*/manifest.json')):
        adapter=ReviewReadyTableQAAdapter();folder=attempt/path.parent.name
        env=adapter.materialize(path,folder/'workspace');bindings={};events=[]
        steps=read_json(path.parent/'private/reference_actions.json')['steps']
        for step in steps:
            tool=step['tool'];args=resolve_aliases(step['arguments'],bindings)
            if tool=='verify_answer':args=witness_review(env)
            role=ROLE[tool]
            assert adapter.public_preconditions(env,role).executable
            result=execute(adapter,env,role,tool,args)
            if step.get('bind'):bindings[step['bind']]=result['output']['artifact_id']
            events.append(dict(tool=tool,arguments=args,result=result))
        assert len(events)==len(steps)<=12
        assert adapter.final_audit(path,folder)['passed'] and adapter.public_observation(env)['ready_to_stop']
        for role in roles:
            context=adapter.executor_context(env,role['agent_id'],role)
            assert context['ready_to_stop'] and context['completion_review']['status']=='approved'
            for field in ('"reference_actions"','"source_answer"','"answer_formulas"','"modality_necessity"','"primary_family"'):
                assert field not in json.dumps(context)
        write_json(folder/'reference_events.json',events)
        results.append(dict(packet_id=path.parent.name,witness_calls=len(events),public_ready=True,private_pass=True))
        print('PASS',path.parent.name,flush=True)
    # Exercise the real wrapper+runner+actor with model transport mocked only.
    # Use the frozen configs. Redirect only smoke output directories to report,
    # so mocked episodes cannot be mistaken for actual benchmark runs.
    from scripts import run_structured50_review_ready as wrapper
    from scripts import run_shared_environment as shared
    smoke_packet='structuredv4-16-sa-tatqa'
    pack=BANK/'packs/structured_data_processing'/smoke_packet
    reference=read_json(attempt/smoke_packet/'reference_events.json')

    def mocked_query(actor,messages,**kwargs):
        payload=json.loads(messages[-1]['content'].split('\n',1)[1])
        context=payload['public_context'];role=payload['role']['agent_id']
        state=context['current'];answer=state.get('answer')
        if not state.get('inspection'):
            tool,args='inspect_text',{'document_id':'context'}
        elif not answer and role in ('Table QA Agent','Answer Composer'):
            tool,args='submit_answer',dict(answer=read_json(pack/'private/answer.json')['answer'],evidence_ids=[state['inspection']])
        else:
            # Unneeded fixed-workflow numerical steps are a policy artifact;
            # bounded read returns control, with no extra schema privilege.
            if answer and role in ('Table QA Agent','Evidence Verifier'):
                tool,args='verify_answer',deepcopy(reference[-1]['arguments']);args['answer_id']=answer
            else:
                tool,args='read_artifact',dict(artifact_id=state['inspection'],offset=0,max_chars=100)
        return json.dumps({'tool':tool,'arguments':args}),{}

    class SmokeRouter:
        def reset(self,seed=None):pass
        def select(self,observation,actions):
            from routing_benchmark.routers import RoutingDecision
            s=observation['current_state'];c=s['current']
            return RoutingDecision('STOP' if s['ready_to_stop'] else 'Table Inspector' if not c.get('inspection') else
                'Answer Composer' if not c.get('answer') else 'Evidence Verifier',{})

    real_build=shared.build_router
    def build(config,seed):return SmokeRouter() if config['type']=='decision' else real_build(config,seed)
    real_resolve=shared.resolve
    def resolve(path):
        if str(path)=='runs/structured_data/structured50_review_ready_v1_20261205':
            return attempt/'cli_smokes'
        return real_resolve(path)
    smokes=[]
    for name in ('jev','single_agent','predefined'):
        # Model transport and smoke-only output location are mocked.
        run_id=f'offline_smoke_{name}_{attempt.name}'
        argv=['run_structured50_review_ready.py','--config',str(CONFIGS/f'{name}_qwen9b.yaml'),
              '--run-id',run_id,'--packet',smoke_packet]
        with patch.object(sys,'argv',argv),patch.object(StructuredSingleActionActor,'_query',mocked_query), \
             patch.object(shared,'build_router',build),patch.object(shared,'resolve',resolve),patch.dict(os.environ,{'HF_TOKEN':'offline-placeholder'}):
            wrapper.main()
        run=attempt/'cli_smokes'/run_id
        outcome=read_json(run/'episodes'/smoke_packet/'result.json')
        assert outcome['passed'] and outcome['router_stop_selected']
        assert read_json(run/'freeze_verification.json')['unchanged']
        with patch.object(sys,'argv',argv+['--resume']),patch.object(StructuredSingleActionActor,'_query',side_effect=AssertionError('Resume must reuse completed result')), \
             patch.object(shared,'build_router',build),patch.object(shared,'resolve',resolve),patch.dict(os.environ,{'HF_TOKEN':'offline-placeholder'}):
            wrapper.main()
        write_json(run/'OFFLINE_SMOKE_NOT_BENCHMARK.json',{'model_calls_mocked':True,'do_not_include_in_results':True})
        smokes.append(dict(method=name,passed=True,calls=outcome['executor_calls'],run=run.relative_to(PROJECT).as_posix()))
    verify_freeze(BASE/'harness_manifest.json',PROJECT);verify_freeze(CONFIGS/'harness_manifest.json',PROJECT)
    write_json(REPORT/'validation.json',dict(passed=True,packets=results,cli_smokes=smokes,
        configurations_verified=3,original_freeze_unchanged=True,reference_calls_unchanged=True,
        hosted_model_calls=0,slm_accuracy_calibration='pending actual user rerun; references/mocks are not model calibration'))
    print('ALL50 witnesses and three mocked CLI/resume smokes passed; no hosted model calls.')


if __name__=='__main__':main()
