"""Remove only duplicate older public-context fields; keep the latest intact."""
from copy import deepcopy
import json


_OMIT = object()


def _older_difference(older, latest):
    if isinstance(older, dict) and isinstance(latest, dict):
        if not older:
            return {} if latest else _OMIT
        result = {}
        for key, value in older.items():
            kept = _older_difference(value, latest[key]) if key in latest else deepcopy(value)
            if kept is not _OMIT:
                result[key] = kept
        return result if result else _OMIT
    # JSON comparison also distinguishes bool/int and nested values in lists.
    if type(older) is type(latest) and json.dumps(older, sort_keys=True) == json.dumps(latest, sort_keys=True):
        return _OMIT
    return deepcopy(older)


def compact_public_snapshots(messages):
    """Keep chronology, assistant responses and full tool results unchanged.

    Only public_context in older user messages is pruned, against the latest
    full context. Distinct old values and lists are retained verbatim. The first
    request (one snapshot) is byte-identical, including JSON whitespace.
    """
    result = deepcopy(messages)
    snapshots = []
    for index, message in enumerate(result):
        if message.get('role') != 'user':
            continue
        content = message.get('content', '')
        prefix = ''
        try:
            payload = json.loads(content)
        except (ValueError, TypeError):
            if not isinstance(content, str) or '\n' not in content:
                continue
            prefix, content = content.split('\n', 1)
            prefix += '\n'
            try:
                payload = json.loads(content)
            except ValueError:
                continue
        if isinstance(payload, dict) and isinstance(payload.get('public_context'), dict):
            snapshots.append((index, prefix, payload))
    if len(snapshots) < 2:
        return result
    latest = snapshots[-1][2]['public_context']
    for index, prefix, payload in snapshots[:-1]:
        kept = _older_difference(payload['public_context'], latest)
        if kept is _OMIT:
            payload.pop('public_context')
        else:
            payload['public_context'] = kept
        result[index]['content'] = prefix + json.dumps(payload, ensure_ascii=False)
    return result


class CompactSnapshotMixin:
    """Orthogonal transport/logging wrapper; no executor policy changes."""
    def _query(self, messages, request_options=None):
        return super()._query(compact_public_snapshots(messages), request_options=request_options)

    def execute(self, **kwargs):
        result = super().execute(**kwargs)
        # SharedRoleActor records requests before _query. Apply the same pure
        # transformation so the audit log matches the actual wire payload.
        for request in result.get('requests', []):
            request['messages'] = compact_public_snapshots(request['messages'])
        return result
