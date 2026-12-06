from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import unittest
import yaml

import test_structured50_review_ready as inherited
from routing_benchmark.v4.execution.adapters.common import read_json
from routing_benchmark.v4.structured_review import REVIEW_SCHEMA as OLD_SCHEMA
from routing_benchmark.v4.structured_review_reason1000 import ASPECTS,PROTOCOL,REVIEW_SCHEMA,ReviewReadyTableQAAdapter

PROJECT=Path(__file__).resolve().parents[1]


class Reason1000Tests(inherited.Structured50ReviewReadyTests):
    def setUp(self):
        for name,value in (('ReviewReadyTableQAAdapter',ReviewReadyTableQAAdapter),('PROTOCOL',PROTOCOL)):
            guard=patch.object(inherited,name,value);guard.start();self.addCleanup(guard.stop)
        super().setUp()

    def test_full_length_issue_is_preserved_and_reason_bound_is_separate(self):
        ref=self.submit();args=inherited.review_args(ref,'needs_revision')
        args['issue']='Concrete public scope correction. '*25
        result=self.adapter.execute_tool(self.env,'verify_answer',args)
        self.assertEqual(result.status,'failed')
        context=self.adapter.executor_context(self.env,'Failure Diagnoser')
        self.assertEqual(context['last_failure']['arguments']['issue'],args['issue'])
        self.assertEqual(context['public_execution_contract']['feedback_contract']['text_limits']['verify_answer.review.*.reason'],1000)

    def test_only_reason_bounds_changed_in_schema(self):
        expected=deepcopy(OLD_SCHEMA)
        for name in ASPECTS:expected['properties']['review']['properties'][name]['properties']['reason']['maxLength']=1000
        self.assertEqual(REVIEW_SCHEMA,expected)

    def test_length_boundaries_and_complete_feedback_handoff(self):
        ref=self.submit()
        for length in (245,999,1000):
            args=inherited.review_args(ref,'needs_revision')
            args['review']['scope']['reason']='r'*length
            result=self.adapter.execute_tool(self.env,'verify_answer',args)
            self.assertEqual(result.status,'failed')
            for role in [*read_json(inherited.FROZEN/'roles.json'),*read_json(inherited.FROZEN/'single_agent_role.json')]:
                context=self.adapter.executor_context(self.env,role['agent_id'],role)
                self.assertEqual(context['last_failure']['arguments']['review']['scope']['reason'],'r'*length)
        args['review']['scope']['reason']='r'*1001
        self.assertEqual(self.adapter.execute_tool(self.env,'verify_answer',args).status,'invalid_output')
        self.assertFalse(self.adapter.public_observation(self.env)['ready_to_stop'])

    def test_missing_issue_is_not_synthesized_and_error_can_be_repaired(self):
        ref=self.submit();args=inherited.review_args(ref,'needs_revision');issue=args.pop('issue')
        result=self.adapter.execute_tool(self.env,'verify_answer',args)
        self.assertEqual(result.status,'invalid_output')
        for role in [*read_json(inherited.FROZEN/'roles.json'),*read_json(inherited.FROZEN/'single_agent_role.json')]:
            context=self.adapter.executor_context(self.env,role['agent_id'],role)
            self.assertIn('issue',context['last_error']['message'])
            self.assertEqual(context['last_failure']['arguments'],args)
        args['issue']=issue
        self.assertEqual(self.adapter.execute_tool(self.env,'verify_answer',args).status,'failed')
        self.assertFalse(self.adapter.public_observation(self.env)['ready_to_stop'])

    def test_full_review_at_all_limits_reaches_every_role_without_truncation(self):
        ref=self.submit();args=inherited.review_args(ref,'needs_revision')
        for name in ASPECTS:args['review'][name]['reason']='r'*1000
        args['issue']='i'*1000
        self.assertEqual(self.adapter.execute_tool(self.env,'verify_answer',args).status,'failed')
        for role in [*read_json(inherited.FROZEN/'roles.json'),*read_json(inherited.FROZEN/'single_agent_role.json')]:
            context=self.adapter.executor_context(self.env,role['agent_id'],role)
            self.assertEqual(context['last_failure']['arguments'],args)
            self.assertFalse(context['last_failure']['result'].get('truncated',False))
            artifact=context['artifacts'][context['current']['verification']]
            self.assertEqual(artifact['data']['review'],args['review'])
            self.assertEqual(artifact['data']['review_issue'],args['issue'])

    def test_historical_sources_preserved_and_only_four_literal_edits(self):
        old=(PROJECT/'routing_benchmark/v4/structured_review.py').read_text(encoding='utf-8')
        new=(PROJECT/'routing_benchmark/v4/structured_review_reason1000.py').read_text(encoding='utf-8')
        for before,after in [("PROTOCOL = 'structured_public_review.v1'",f"PROTOCOL = '{PROTOCOL}'"),
            ("'maxLength': 240","'maxLength': 1000"),('max240 chars','max1000 chars'),
            ("['verify_answer.review.*.reason'] = 240","['verify_answer.review.*.reason'] = 1000")]:
            old=old.replace(before,after)
        self.assertEqual(old,new)
        base=PROJECT/'config/shared_environment/structured50_review_ready_v1_20261205'
        current=PROJECT/'config/shared_environment/structured50_review_reason1000_20261205'
        for method in ('jev','single_agent','predefined'):
            a=yaml.safe_load((base/f'{method}_qwen9b.yaml').read_text(encoding='utf-8'))
            b=yaml.safe_load((current/f'{method}_qwen9b.yaml').read_text(encoding='utf-8'))
            exclude={'completion_review_protocol','harness_freeze','output_root'}
            self.assertEqual({k:v for k,v in a.items() if k not in exclude},{k:v for k,v in b.items() if k not in exclude})


if __name__=='__main__':unittest.main()
