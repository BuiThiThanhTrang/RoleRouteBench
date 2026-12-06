"""Length-only revision of the frozen public review contract; no semantic repair."""
from copy import deepcopy
from pathlib import Path
import sys
import yaml

PROJECT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PROJECT))
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.execution.adapters.common import read_json,write_json
from routing_benchmark.v4.execution.structured_single_action import verify_freeze

BASE=PROJECT/'config/shared_environment/structured50_review_ready_v1_20261205'
CONFIGS=PROJECT/'config/shared_environment/structured50_review_reason1000_20261205'
PROTOCOL='structured_public_review.v1.reason1000'


def main():
    base=verify_freeze(BASE/'harness_manifest.json',PROJECT)
    module=PROJECT/'routing_benchmark/v4/structured_review_reason1000.py'
    wrapper=PROJECT/'scripts/run_structured50_review_reason1000.py'
    if CONFIGS.exists() or module.exists() or wrapper.exists():
        raise FileExistsError('Never overwrite a versioned runtime; choose a new revision')
    # Historical source snapshots stay executable. Only these four literal
    # substitutions change the contract; no task IDs or repair rules are added.
    source=(PROJECT/'routing_benchmark/v4/structured_review.py').read_text(encoding='utf-8')
    replacements=[("PROTOCOL = 'structured_public_review.v1'",f"PROTOCOL = '{PROTOCOL}'"),
        ("'maxLength': 240", "'maxLength': 1000"),('max240 chars','max1000 chars'),
        ("['verify_answer.review.*.reason'] = 240", "['verify_answer.review.*.reason'] = 1000")]
    for before,after in replacements:
        assert source.count(before)==1,before
        source=source.replace(before,after)
    module.write_text(source,encoding='utf-8')
    source=(PROJECT/'scripts/run_structured50_review_ready.py').read_text(encoding='utf-8')
    source=source.replace('from routing_benchmark.v4.structured_review import','from routing_benchmark.v4.structured_review_reason1000 import')
    source=source.replace("PROJECT/'routing_benchmark/v4/structured_review.py'", "PROJECT/'routing_benchmark/v4/structured_review_reason1000.py'")
    wrapper.write_text(source,encoding='utf-8')
    CONFIGS.mkdir()
    paths=[]
    for method in ('jev','single_agent','predefined'):
        config=yaml.safe_load((BASE/f'{method}_qwen9b.yaml').read_text(encoding='utf-8'))
        config.update(completion_review_protocol=PROTOCOL,
            output_root='runs/structured_data/structured50_review_reason1000_20261205',
            harness_freeze=(CONFIGS/'harness_manifest.json').relative_to(PROJECT).as_posix())
        path=CONFIGS/f'{method}_qwen9b.yaml';path.write_text(yaml.safe_dump(config,sort_keys=False),encoding='utf-8');paths.append(path)
    manifest=deepcopy(base)
    manifest.update(configs=[p.relative_to(PROJECT).as_posix() for p in paths],completion_review_protocol=PROTOCOL,
        entrypoint=wrapper.relative_to(PROJECT).as_posix(),
        parent_manifest=(BASE/'harness_manifest.json').relative_to(PROJECT).as_posix(),
        parent_manifest_sha256=sha256_file(BASE/'harness_manifest.json'),
        revision_scope='Only review reason maxLength240 ->1000, description and runtime contract; protocol label versioned. '
                       'No issue synthesis, no verdict repair, no scoring/prompt/bank/budget changes.')
    files=paths+[module,wrapper,BASE/'harness_manifest.json',Path(__file__),PROJECT/'tests/test_structured50_review_reason1000.py']
    manifest['files'].update({p.relative_to(PROJECT).as_posix():sha256_file(p) for p in files})
    write_json(CONFIGS/'harness_manifest.json',manifest)
    for p in paths:verify_freeze(CONFIGS/'harness_manifest.json',PROJECT,yaml.safe_load(p.read_text(encoding='utf-8')))
    print('Prepared length-only reason1000 revision; all historical files retained.')


if __name__=='__main__':main()
