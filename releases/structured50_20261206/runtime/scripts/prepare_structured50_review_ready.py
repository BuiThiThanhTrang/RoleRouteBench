"""Prepare three opt-in configs without editing the frozen bank or runtime."""
from copy import deepcopy
from pathlib import Path
import sys
import yaml

PROJECT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PROJECT))
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.execution.adapters.common import read_json,write_json
from routing_benchmark.v4.execution.structured_single_action import verify_freeze
from routing_benchmark.v4.structured_review import PROTOCOL

BASE=PROJECT/'config/shared_environment/structured50_single_action_frozen_20261205'
CONFIGS=PROJECT/'config/shared_environment/structured50_review_ready_v1_20261205'


def main():
    manifest=deepcopy(verify_freeze(BASE/'harness_manifest.json',PROJECT))
    CONFIGS.mkdir(exist_ok=False)
    old_roles=PROJECT/'config/shared_environment/structured40_single_action_frozen_20261204'
    for name in ('roles.json','single_agent_role.json'):
        roles=read_json(old_roles/name)
        for role in roles:
            if role['agent_id']=='Evidence Verifier':
                role['role_goal']=('Review the current candidate against the public question, scope, source coverage, '
                    'calculation and complete answer representation. Use verify_answer with the current answer_id '
                    'and structured review. Approve only supported conclusions; otherwise report a concrete issue '
                    'or missing information. Evidence consistency alone is not task correctness. '
                    'Do not require extra sources or work when the question is already answered. No gold access.')
            elif role['agent_id']=='Table QA Agent':
                role['role_goal'] += (' Before stopping, verify the current answer_id with the structured scope, '
                    'coverage, calculation and representation review. Report problems or missing evidence; '
                    'evidence consistency alone is not correctness. Do not perform extra work when solved.')
        write_json(CONFIGS/name,roles)
    paths=[]
    for method in ('jev','single_agent','predefined'):
        config=yaml.safe_load((BASE/f'{method}_qwen9b.yaml').read_text(encoding='utf-8'))
        role='single_agent_role.json' if method=='single_agent' else 'roles.json'
        config.update(role_cards=(CONFIGS/role).relative_to(PROJECT).as_posix(),
            output_root='runs/structured_data/structured50_review_ready_v1_20261205',
            completion_review_protocol=PROTOCOL,
            harness_freeze=(CONFIGS/'harness_manifest.json').relative_to(PROJECT).as_posix())
        p=CONFIGS/f'{method}_qwen9b.yaml';p.write_text(yaml.safe_dump(config,sort_keys=False),encoding='utf-8');paths.append(p)
    manifest.update(configs=[p.relative_to(PROJECT).as_posix() for p in paths],
        completion_review_protocol=PROTOCOL,entrypoint='scripts/run_structured50_review_ready.py',
        parent_manifest=(BASE/'harness_manifest.json').relative_to(PROJECT).as_posix(),
        parent_manifest_sha256=sha256_file(BASE/'harness_manifest.json'),
        dataset_status='Same official50 bank; opt-in structured public readiness review, not a gold oracle')
    extra=paths+[CONFIGS/'roles.json',CONFIGS/'single_agent_role.json',BASE/'harness_manifest.json']
    extra += [PROJECT/p for p in ('routing_benchmark/v4/structured_review.py',
        'scripts/run_structured50_review_ready.py','scripts/prepare_structured50_review_ready.py',
        'scripts/check_structured50_review_ready.py','tests/test_structured50_review_ready.py')]
    manifest['files'].update({p.relative_to(PROJECT).as_posix():sha256_file(p) for p in extra})
    write_json(CONFIGS/'harness_manifest.json',manifest)
    for p in paths:verify_freeze(CONFIGS/'harness_manifest.json',PROJECT,yaml.safe_load(p.read_text(encoding='utf-8')))
    print('Prepared JEV, single-agent, predefined full50 configs; one action, HF Qwen3.5-9B, budget12.')


if __name__=='__main__':main()
