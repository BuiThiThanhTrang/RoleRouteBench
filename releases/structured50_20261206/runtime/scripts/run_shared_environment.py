"""Collect live trajectories using a common runner and configurable decision adapter."""
from __future__ import annotations
import argparse
import concurrent.futures
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys

PROJECT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PROJECT))
from routing_benchmark.routers import DecisionModelRouter, RandomRouter
from routing_benchmark.v4.artifacts.manifest import load_manifest
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.domain_packets.roles import role_cards_for
from routing_benchmark.v4.execution.adapters.common import write_json
from routing_benchmark.v4.execution.registry import live_adapter_for_manifest
from routing_benchmark.v4.execution.shared_actor import SharedRoleActor
from routing_benchmark.v4.execution.runtime import resolve_runtime
from routing_benchmark.v4.execution.shared_runner import SharedTrajectoryRunner, write_jsonl
from routing_benchmark.v4.execution.predefined_workflow import PredefinedWorkflowPolicy
from routing_benchmark.v4.execution.single_agent_policy import SingleAgentPolicy
from routing_benchmark.v4.execution.table_qa_policy import (
    TableQAFixedPolicy,
    TableQAPredefinedPolicy,
    TableQASingleAgentPolicy,
)


def source_hashes(packet_root):
    paths=list(packet_root.rglob('*'))+list((PROJECT/'routing_benchmark/v4/execution').rglob('*.py'))+list((PROJECT/'routing_benchmark/v4/domain_packets').glob('*.py'))
    paths += [PROJECT/'routing_benchmark/routers.py',PROJECT/'inference/policy/decision_model_client.py',Path(__file__)]
    paths += list((PROJECT/'routing_benchmark/v4/execution/lean').glob('*.lean'))
    return {str(p.relative_to(PROJECT)) if p.is_relative_to(PROJECT) else str(p):sha256_file(p)
            for p in sorted(paths) if p.is_file() and '__pycache__' not in p.parts}


def resolve(path):
    path=Path(path)
    return path.resolve() if path.is_absolute() else (PROJECT/path).resolve()


def build_router(configuration,seed):
    """Shared benchmarks use raw choices by default; optional guards are explicit."""
    config=dict(configuration)
    kind=config.pop('type','decision')
    profile=config.pop('orchestration_profile','structured')
    guard=config.pop('observable_rejection_guard_enabled',False)
    if not isinstance(guard,bool):
        raise ValueError('observable_rejection_guard_enabled must be a boolean')
    if kind=='random':
        return RandomRouter(seed)
    if kind==TableQAFixedPolicy.name:
        return TableQAFixedPolicy()
    if kind==TableQAPredefinedPolicy.name:
        return TableQAPredefinedPolicy()
    if kind==TableQASingleAgentPolicy.name:
        return TableQASingleAgentPolicy()
    if kind==PredefinedWorkflowPolicy.name:
        sequence=config.pop('sequence',None)
        stop_on_terminal=config.pop('stop_on_terminal',True)
        if config:
            raise ValueError(f'Unknown predefined_workflow options: {sorted(config)}')
        return PredefinedWorkflowPolicy(sequence,stop_on_terminal=stop_on_terminal)
    if kind==SingleAgentPolicy.name:
        agent_id=config.pop('agent_id',None)
        if config:
            raise ValueError(f'Unknown single_agent options: {sorted(config)}')
        return SingleAgentPolicy(agent_id)
    if kind=='decision':
        return DecisionModelRouter(config,orchestration_profile=profile,observable_rejection_guard_enabled=guard)
    raise ValueError('Unknown router adapter type')


def main():
    import yaml
    from dotenv import load_dotenv
    from openai import OpenAI
    parser=argparse.ArgumentParser()
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--packet',action='append',default=[])
    parser.add_argument('--run-id',required=True)
    parser.add_argument('--resume',action='store_true')
    args=parser.parse_args()
    config=yaml.safe_load(args.config.read_text(encoding='utf-8'))
    if config.get('harness_freeze'):
        from routing_benchmark.v4.execution.structured_single_action import verify_freeze
        verify_freeze(resolve(config['harness_freeze']),PROJECT,configuration=config)
    load_dotenv(PROJECT.parent/'.env')
    load_dotenv(PROJECT/'.env')
    packet_root=resolve(config['packet_root'])
    run=resolve(config.get('output_root','runs'))/args.run_id
    config['selected_packets']=args.packet
    digest=source_hashes(packet_root)
    if config.get('runtime_profiles'): digest[str(resolve(config['runtime_profiles']))]=sha256_file(resolve(config['runtime_profiles']))
    if config.get('role_cards'): digest[str(resolve(config['role_cards']))]=sha256_file(resolve(config['role_cards']))
    if run.exists():
        if not args.resume: raise SystemExit('Run exists; use a new ID or --resume')
        if json.loads((run/'source_hashes.json').read_text(encoding='utf-8'))!=digest:
            raise SystemExit('Frozen source changed; resume refused')
        if json.loads((run/'resolved_config.json').read_text(encoding='utf-8'))!=config:
            raise SystemExit('Config changed; resume refused')
    else:
        run.mkdir(parents=True)
        write_json(run/'resolved_config.json',config)
        write_json(run/'source_hashes.json',digest)
    domain=config['domain']
    packets=sorted((packet_root/'packs'/domain).glob('*/manifest.json'))
    if args.packet:
        packets=[p for p in packets if p.parent.name in args.packet]
        if {p.parent.name for p in packets}!=set(args.packet): raise SystemExit('Unknown packet selection')
    if not packets: raise SystemExit('No packets selected')
    roles=(json.loads(resolve(config['role_cards']).read_text(encoding='utf-8'))
           if config.get('role_cards') else role_cards_for(domain))
    write_json(run/'role_cards.json',roles)
    def episode(index,manifest_path):
        manifest=load_manifest(manifest_path)
        folder=run/'episodes'/manifest.base_workflow_id
        if (folder/'result.json').exists():
            return json.loads((folder/'result.json').read_text(encoding='utf-8'))
        if (folder/'workspace').exists():
            raise RuntimeError('Interrupted workspace cannot be silently reset; use a new run ID')
        adapter=live_adapter_for_manifest(manifest)
        if hasattr(adapter,'configure_runtime'):
            runtime=resolve_runtime(config,manifest_path,PROJECT)
            adapter.configure_runtime(runtime)
        write_json(folder/'runtime.json',runtime if hasattr(adapter,'configure_runtime') else {})
        router=build_router(config['router'],config.get('seed',42)+index)
        actor_config=config['executor']
        with ExitStack() as stack:
            def actor_from_profile(profile, role=None):
                profile=dict(profile)
                deterministic=bool(profile.get('deterministic'))
                provider=profile.get('provider','openrouter')
                native_format=profile.get('native_prompt_format','openai_chat')
                if native_format=='harmony' and not profile.get('server_applies_native_chat_template'):
                    raise ValueError('GPT-OSS Harmony profiles require server_applies_native_chat_template=true')
                client=None
                if not deterministic:
                    client=stack.enter_context(OpenAI(
                        api_key=os.environ[profile.get('api_key_env','OPENROUTER_API_KEY')],
                        base_url=profile.get('base_url','https://openrouter.ai/api/v1' if provider=='openrouter' else 'https://router.huggingface.co/v1'),
                        timeout=profile['timeout_seconds'],max_retries=0))
                from routing_benchmark.v4.execution.formal_coordination_actor import FormalCoordinationRoleActor
                return FormalCoordinationRoleActor(
                    client, profile.get('model','deterministic'), max_tokens=profile.get('max_tokens',16384),
                    transport_retries=profile.get('transport_retries',5),
                    timeout_retries=profile.get('timeout_retries',0), max_tool_calls=profile.get('max_tool_calls',3),
                    structured_outputs=profile.get('structured_outputs',False),
                    generation_options=profile.get('generation_options',{}),
                    profile_metadata={key:value for key,value in {
                        'role':role, 'model':profile.get('model','deterministic'), 'provider':provider if not deterministic else 'local',
                        'base_url':profile.get('base_url'), 'native_prompt_format':native_format,
                        'model_revision':profile.get('model_revision'), 'deterministic':deterministic,
                        'structured_outputs':profile.get('structured_outputs',False),
                    }.items() if value is not None})

            role_bindings=actor_config.get('role_bindings')
            if role_bindings:
                if manifest.adapter_id!='formal_proof.lean4.coordination.v2':
                    raise ValueError('Per-role executor bindings currently require the Formal Proof v2 coordination adapter')
                role_names={role['agent_id'] for role in roles}
                missing=sorted(role_names-set(role_bindings))
                extra=sorted(set(role_bindings)-role_names)
                if missing or extra:
                    raise ValueError(f'Executor role binding mismatch: missing={missing}, extra={extra}')
                from routing_benchmark.v4.execution.formal_coordination_actor import RoleBoundFormalActor
                actor=RoleBoundFormalActor({role:actor_from_profile(profile,role) for role,profile in role_bindings.items()})
            else:
                provider=actor_config.get('provider','openrouter')
                client=stack.enter_context(OpenAI(api_key=os.environ[actor_config.get('api_key_env','OPENROUTER_API_KEY')],
                    base_url=actor_config.get('base_url','https://openrouter.ai/api/v1' if provider=='openrouter' else 'https://router.huggingface.co/v1'),
                    timeout=actor_config['timeout_seconds'],max_retries=0))
            actor_type, actor_options = SharedRoleActor, {}
            if actor_config.get('protocol'):
                if manifest.adapter_id != 'structured_data.table_qa.v2.4':
                    raise ValueError('Structured executor protocols require Structured Data v2.4')
                if actor_config['protocol']=='structured_bounded.v1':
                    from routing_benchmark.v4.execution.structured_bounded_actor import StructuredBoundedActor
                    actor_type = StructuredBoundedActor
                elif actor_config['protocol']=='structured_single_action.v1':
                    from routing_benchmark.v4.execution.structured_single_action import StructuredSingleActionActor
                    actor_type = StructuredSingleActionActor
                else:raise ValueError('Unknown structured executor protocol')
            if actor_config.get('formal_protocol'):
                if domain != 'formal_proof' or manifest.adapter_id != 'formal_proof.lean4.v2':
                    raise ValueError('The formal executor protocol requires the formal v2 adapter')
                from routing_benchmark.v4.execution.formal_actor import FormalRoleActor
                actor_type, actor_options = FormalRoleActor, {'formal_protocol': actor_config['formal_protocol']}
            if not role_bindings:
                actor=actor_type(client,actor_config['model'],max_tokens=actor_config['max_tokens'],
                    transport_retries=actor_config.get('transport_retries',5),
                    timeout_retries=actor_config.get('timeout_retries',0),max_tool_calls=actor_config.get('max_tool_calls',3),
                    generation_options=actor_config.get('generation_options',{}),
                    profile_metadata={'model':actor_config['model'],'provider':provider,
                                      'native_prompt_format':actor_config.get('native_prompt_format','openai_chat')},
                    **actor_options)
            runner=SharedTrajectoryRunner(router=router,actor=actor,max_calls=config['max_calls'])
            print('[start] '+manifest.base_workflow_id,flush=True)
            result=runner.run(manifest_path=manifest_path,adapter=adapter,workspace=folder/'workspace',output_dir=folder,roles=roles,seed=config.get('seed',42)+index)
            print('[done] '+manifest.base_workflow_id+' '+result['terminal_reason']+' passed='+str(result['passed']),flush=True)
            return result
    results=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=config.get('workers',3)) as pool:
        futures=[pool.submit(episode,i,p) for i,p in enumerate(packets)]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())
            write_json(run/'summary.json',{'requested':len(packets),'completed':len(results),'passed':sum(r['passed'] for r in results),'episodes':results})
    after=source_hashes(packet_root)
    if config.get('runtime_profiles'): after[str(resolve(config['runtime_profiles']))]=sha256_file(resolve(config['runtime_profiles']))
    if config.get('role_cards'): after[str(resolve(config['role_cards']))]=sha256_file(resolve(config['role_cards']))
    write_json(run/'freeze_verification.json',{'unchanged':after==digest,'tracked_files':len(digest)})
    if after!=digest: raise RuntimeError('Source freeze mismatch')
    states=[]
    for file in sorted((run/'episodes').glob('*/decision_states.jsonl')):
        states += [json.loads(line) for line in file.read_text(encoding='utf-8').splitlines() if line]
    write_jsonl(run/'human_state_review_queue.jsonl',states)
    print('[complete] '+str(len(results))+' episodes; '+str(len(states))+' review states; sources unchanged',flush=True)


if __name__=='__main__': main()
