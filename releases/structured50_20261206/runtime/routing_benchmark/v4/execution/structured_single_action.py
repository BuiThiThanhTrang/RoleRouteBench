"""Frozen opt-in Structured Data contract: one tool action per role dispatch."""
from pathlib import Path
import hashlib
import json

from .shared_actor import SharedRoleActor

PROTOCOL='structured_single_action.v1'
INSTRUCTION=(
    'Return one JSON object: {"tool":"an allowed tool","arguments":{its typed arguments}}. '
    'You may make at most one tool call in this role turn, including reads. '
    'After that call, control returns to the router. Use only evidence in public context. '
    'Perform only the selected role. Do not choose another role.'
)


class StructuredSingleActionActor(SharedRoleActor):
    def __init__(self,*args,max_tool_calls=1,profile_metadata=None,**kwargs):
        if max_tool_calls!=1:raise ValueError('structured_single_action.v1 requires max_tool_calls=1')
        super().__init__(*args,max_tool_calls=1,
            profile_metadata={**dict(profile_metadata or {}),'protocol':PROTOCOL},**kwargs)

    def instruction_for(self,instruction,*,action,adapter,plain_tool):
        return INSTRUCTION

    def execute(self,**kwargs):
        if kwargs['adapter'].adapter_id!='structured_data.table_qa.v2.4':
            raise ValueError('structured_single_action.v1 requires Structured Data v2.4')
        return super().execute(**kwargs)


def verify_freeze(manifest_path,project_root,configuration=None):
    """Validate the versioned runtime/config hashes before any model request."""
    root=Path(project_root).resolve()
    manifest=json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    if manifest.get('protocol')!=PROTOCOL:raise ValueError('Unexpected frozen executor protocol')
    for relative,expected in manifest['files'].items():
        path=(root/relative).resolve()
        if not path.is_relative_to(root):raise ValueError('Freeze path is outside the project')
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError(f'Frozen harness file changed: {relative}. Create a new revision after validation.')
    if configuration is not None:
        import yaml
        known=[yaml.safe_load((root/p).read_text(encoding='utf-8')) for p in manifest['configs']]
        if configuration not in known:raise ValueError('Configuration differs from the frozen six-method configs')
    return manifest
