"""Versioned evaluator-only equivalences for the frozen Structured50 bank.

Never imported by an adapter, actor or router. Public verification is unchanged.
"""
from copy import deepcopy
from decimal import localcontext
from pathlib import Path
import re

import jsonschema

from .artifacts.schema import sha256_file
from .execution.adapters.common import read_json
from .execution.adapters.table_qa import ANSWER_SCHEMA, decimal_value
from .execution.adapters.table_qa_v2_1 import normalize_text
from .execution.adapters.table_qa_v2_2 import score_answer as strict_score
from .execution.adapters.table_qa_v2_4 import TableQAV24Adapter
from .execution.structured_single_action import verify_freeze

PROJECT = Path(__file__).resolve().parents[2]
PROFILE = PROJECT / 'benchmarks/structured50_scoring_v1_20261205/profile.json'
REVISION = 'structured50.semantic.v1'
YEAR = r'[1-9][0-9]{3}'
YEAR_LIST = re.compile(rf'{YEAR}(?:(?:\s*,\s*(?:and\s+)?|\s*;\s*|\s+and\s+){YEAR})*', re.I)


def load_profile(path=PROFILE):
    path = Path(path)
    release = read_json(path.parent / 'scoring_manifest.json')
    if path.resolve() != (PROJECT / release['profile']).resolve():
        raise ValueError('Profile is not bound to the scoring manifest')
    for relative, expected in release['files'].items():
        target = (PROJECT / relative).resolve()
        if not target.is_relative_to(PROJECT) or sha256_file(target) != expected:
            raise ValueError(f'Scoring revision integrity failed: {relative}')
    profile = read_json(path)
    if profile['revision'] != REVISION or not profile['offline_only']:
        raise ValueError('Unsupported scoring profile')
    verify_freeze(PROJECT / profile['runtime_manifest'], PROJECT)
    bank = PROJECT / profile['bank_root']
    if sha256_file(bank / 'integrity_manifest.json') != profile['bank_integrity_sha256']:
        raise ValueError('Frozen bank inventory changed')
    if sha256_file(bank / 'question_freeze.json') != profile['question_freeze_sha256']:
        raise ValueError('Frozen questions changed')
    for relative, expected in read_json(bank / 'integrity_manifest.json')['files'].items():
        if sha256_file(bank / relative) != expected:
            raise ValueError(f'Frozen bank changed: {relative}')
    return profile


def complete_text(text):
    # Only case/Unicode/whitespace and one optional final period, never clauses.
    return normalize_text(text).removesuffix('.')


def year_values(answer):
    years = []
    for item in answer:
        text = str(item['value']).strip()
        if item['type'] == 'number':
            value = decimal_value(item['value'])
            if item.get('unit', '') or value != value.to_integral_value() or not 1000 <= value <= 9999:
                raise ValueError('Expected an unscaled four-digit year')
            years.append(str(int(value)))
        elif item['type'] == 'date':
            if not re.fullmatch(YEAR, text):
                raise ValueError('A month/day is not a year-only answer')
            years.append(text)
        elif item['type'] == 'text' and YEAR_LIST.fullmatch(text):
            years.extend(re.findall(YEAR, text))
        else:
            raise ValueError('Not a complete year-list expression')
    return years


def score_candidate(answer, gold, policy, question, paragraphs, rule=None):
    """Validate before normalization; match entire approved answers, never overlap."""
    rule = rule or {}
    result = dict(scoring_revision=REVISION, passed=False, strict_passed=False,
                  answer_schema_valid=False, representation_mismatch=False,
                  unit_policy_conflict=False, diagnostics=[], match_rule=None)
    try:
        jsonschema.validate(answer, ANSWER_SCHEMA)
    except jsonschema.ValidationError:
        result['diagnostics'] = ['invalid_answer_schema']
        return result
    result['answer_schema_valid'] = True
    result['strict_passed'] = bool(strict_score(answer, gold, policy, question, paragraphs))
    if result['strict_passed']:
        return {**result, 'passed': True, 'match_rule': 'strict'}

    diagnostics = []
    if len(answer) == 1 and answer[0]['type'] == 'text':
        accepted = {complete_text(x['answer']) for x in rule.get('accepted_complete_answers', [])}
        if complete_text(answer[0]['value']) in accepted:
            return {**result, 'passed': True, 'representation_mismatch': True,
                    'match_rule': 'reviewed_complete_answer', 'diagnostics': ['accepted_complete_answer']}
    if rule.get('year_set'):
        # Scoped to reviewed multi-span year tasks; never generic digit extraction.
        if gold.get('order') != 'set':
            raise ValueError('Year set rule requires set-valued gold')
        try:
            actual, expected = year_values(answer), year_values(gold['answer'])
            if set(actual) == set(expected):
                return {**result, 'passed': True, 'representation_mismatch': True,
                        'match_rule': 'year_set', 'diagnostics': ['year_representation_equivalent'] +
                        (['duplicate_set_values'] if len(actual) != len(set(actual)) else [])}
            diagnostics.append('year_set_incomplete_or_extra')
        except ValueError:
            diagnostics.append('invalid_year_list')

    revised_policy = deepcopy(policy)
    aliases = rule.get('additional_unit_aliases', [])
    revised_policy['numeric_unit']['accepted'] += aliases
    revised_answer = deepcopy(answer)
    unit_changed = scaled = False
    try:
        for item in revised_answer:
            if item['type'] != 'number':
                continue
            unit = normalize_text(item.get('unit', ''))
            conversion = rule.get('unit_conversions', {}).get(unit)
            if conversion:
                with localcontext() as context:
                    context.prec = 220
                    item['value'] = str(decimal_value(item['value']) * decimal_value(conversion['factor']))
                item['unit'] = conversion['target_unit']
                scaled = unit_changed = True
            elif unit in aliases:
                unit_changed = True
        if unit_changed and strict_score(revised_answer, gold, revised_policy, question, paragraphs):
            return {**result, 'passed': True, 'unit_policy_conflict': True,
                    'match_rule': 'unit_scale_equivalence' if scaled else 'unit_alias',
                    'diagnostics': ['unit_scale_equivalence' if scaled else 'unit_alias_equivalence']}
    except (ValueError, ArithmeticError):
        diagnostics.append('invalid_numeric_value')
    if any(x['type'] == 'number' and normalize_text(x.get('unit', '')) not in revised_policy['numeric_unit']['accepted']
           for x in answer):
        diagnostics.append('unit_not_accepted')
    return {**result, 'diagnostics': diagnostics + ['answer_mismatch']}


def packet_case(profile, packet_id):
    if packet_id not in profile['packet_reviews']:
        raise ValueError(f'Packet is not in the frozen scoring cohort: {packet_id}')
    pack = PROJECT / profile['bank_root'] / 'packs/structured_data_processing' / packet_id
    return dict(pack=pack, gold=read_json(pack / 'private/answer.json'),
                policy=read_json(pack / 'public/execution_contract.json')['answer_policy'],
                question=read_json(pack / 'public/task.json')['question'],
                paragraphs=[p['text'] for d in read_json(pack / 'public/documents.json')['documents'] for p in d['paragraphs']],
                rule=profile['packet_rules'].get(packet_id, {}))


def audit_episode(profile, packet_id, source_manifest, episode_folder):
    """Preserve original integrity/freshness gates before revising answer matching."""
    case = packet_case(profile, packet_id)
    source_manifest, episode_folder = Path(source_manifest), Path(episode_folder)
    source = source_manifest.parent
    for name in ('public/task.json', 'public/tables.json', 'public/documents.json', 'private/answer.json'):
        if sha256_file(source / name) != sha256_file(case['pack'] / name):
            raise ValueError(f'Source differs from frozen scoring cohort: {packet_id}/{name}')
    historical_contract = sha256_file(source / 'public/execution_contract.json') != sha256_file(case['pack'] / 'public/execution_contract.json')
    try:
        original = TableQAV24Adapter().final_audit(source_manifest, episode_folder)
    except ValueError as error:
        original = dict(passed=False, hard_pass=False, reason=str(error))
    base = dict(scoring_revision=REVISION, historical_contract_mismatch=historical_contract,
                original_audit=original, strict_passed=False, passed=False, hard_pass=False,
                representation_mismatch=False, unit_policy_conflict=False)
    if original.get('reason'):
        return {**base, 'reason': original['reason'], 'diagnostics': ['integrity_failure']}
    if not original.get('candidate_fresh'):
        reason = 'candidate_stale' if original.get('candidate_artifact_id') else 'candidate_missing'
        return {**base, 'candidate_fresh': False, 'diagnostics': [reason]}
    state = read_json(episode_folder / 'workspace/state.json')
    ref = original['candidate_artifact_id']
    answer = state['history'][ref]['data']['answer']
    scored = score_candidate(answer, **{k:v for k,v in case.items() if k != 'pack'})
    return {**base, **scored, 'hard_pass': scored['passed'], 'candidate_fresh': True,
            'candidate_artifact_id': ref, 'final_answer': answer}
