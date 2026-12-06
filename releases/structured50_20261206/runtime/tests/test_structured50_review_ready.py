from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from routing_benchmark.routers import RoutingDecision
from routing_benchmark.v4.execution.adapters.common import read_json,write_json
from routing_benchmark.v4.execution.adapters.table_qa_v2_4 import TableQAV24Adapter
from routing_benchmark.v4.execution.predefined_workflow import PredefinedWorkflowPolicy
from routing_benchmark.v4.execution.single_agent_policy import SingleAgentPolicy
from routing_benchmark.v4.execution.shared_runner import SharedTrajectoryRunner
from routing_benchmark.v4.execution.structured_single_action import StructuredSingleActionActor
from routing_benchmark.v4.structured_review import ASPECTS,PROTOCOL,ReviewReadyTableQAAdapter

PROJECT=Path(__file__).resolve().parents[1]
BANK=PROJECT/'data/RoutingBench/structured_reasoning_official50_20261205'
PACK=BANK/'packs/structured_data_processing/structuredv4-16-sa-tatqa'
FROZEN=PROJECT/'config/shared_environment/structured40_single_action_frozen_20261204'


def review_args(answer_id,verdict='approved',aspect='scope',issue='The scope does not answer the public question.'):
    checks={name:dict(status='not_applicable' if name=='calculation' else 'ok',
        reason={'scope':'The candidate defines Vessel Calendar Days, the term asked about.',
                'coverage':'The cited public report paragraph contains the full definition.',
                'calculation':'This definition question requires no numerical calculation.',
                'representation':'The complete definition is represented as one text value.'}[name]) for name in ASPECTS}
    result={'answer_id':answer_id,'review':{'verdict':verdict,**checks}}
    if verdict!='approved':
        result['review'][aspect]['status']='problem' if verdict=='needs_revision' else 'unknown'
        result['review'][aspect]['reason']=issue
        result['issue']=issue
    return result


class Structured50ReviewReadyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(dir=PROJECT/'tests');self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name);self.adapter=ReviewReadyTableQAAdapter()
        self.env=self.adapter.materialize(PACK/'manifest.json',self.folder/'workspace')

    def submit(self):
        inspection=self.adapter.execute_tool(self.env,'inspect_text',{'document_id':'context'})
        answer=read_json(PACK/'private/answer.json')['answer']
        result=self.adapter.execute_tool(self.env,'submit_answer',{'answer':answer,'evidence_ids':[inspection.output['artifact_id']]})
        self.assertEqual(result.status,'success')
        return result.output['artifact_id']

    def test_empty_review_is_not_a_completion(self):
        self.submit();before=self.adapter._state(self.env)
        result=self.adapter.execute_tool(self.env,'verify_answer',{})
        self.assertEqual(result.status,'invalid_output');self.assertFalse(self.adapter.terminal_status(self.env)['terminal'])
        self.assertEqual(before['history'],self.adapter._state(self.env)['history'])
        self.assertEqual(self.adapter.public_observation(self.env)['last_failure']['tool'],'verify_answer')

    def test_approved_is_one_verification_and_deduplicates(self):
        ref=self.submit();args=review_args(ref)
        result=self.adapter.execute_tool(self.env,'verify_answer',args)
        self.assertEqual(result.status,'success');data=result.output['data']
        self.assertTrue(data['evidence_consistent']);self.assertTrue(data['passed'])
        self.assertEqual(sum(x['kind']=='verification' for x in self.adapter._state(self.env)['history'].values()),1)
        self.assertEqual(self.adapter.execute_tool(self.env,'verify_answer',args).status,'no_progress')
        state=self.adapter.public_observation(self.env)
        self.assertTrue(state['terminal']);self.assertTrue(state['ready_to_stop'])
        self.assertEqual(state['completion_review']['status'],'approved')
        self.assertEqual(SingleAgentPolicy('Table QA Agent').select({'current_state':state},['Table QA Agent','STOP']).action,'STOP')
        self.assertEqual(PredefinedWorkflowPolicy(['Evidence Verifier']).select({'current_state':state},['Evidence Verifier','STOP']).action,'STOP')

    def test_negative_and_unknown_keep_consistency_separate_and_feedback_visible(self):
        ref=self.submit()
        for verdict in ('needs_revision','insufficient_evidence'):
            with self.subTest(verdict=verdict):
                issue='Read the relevant public report paragraph before concluding this definition is complete.'
                result=self.adapter.execute_tool(self.env,'verify_answer',review_args(ref,verdict,'coverage',issue))
                self.assertEqual(result.status,'failed');self.assertTrue(result.output['data']['evidence_consistent'])
                state=self.adapter.public_observation(self.env)
                self.assertFalse(state['ready_to_stop']);self.assertEqual(state['completion_review']['status'],verdict)
                self.assertEqual(SingleAgentPolicy('Table QA Agent').select({'current_state':state},['Table QA Agent','STOP']).action,'Table QA Agent')
                self.assertEqual(PredefinedWorkflowPolicy(['Table Inspector']).select({'current_state':state},['Table Inspector','STOP']).action,'Table Inspector')
                for role in [*read_json(FROZEN/'roles.json'),*read_json(FROZEN/'single_agent_role.json')]:
                    context=self.adapter.executor_context(self.env,role['agent_id'],role)
                    self.assertEqual(context['last_failure']['arguments']['issue'],issue)
                    self.assertEqual(context['completion_review']['status'],verdict)
                    self.assertFalse(context['terminal'])
                    self.assertTrue(self.adapter.public_preconditions(self.env,'Failure Diagnoser').executable)

    def test_invalid_inconsistent_review_or_wrong_candidate_is_rejected(self):
        ref=self.submit();cases=[]
        bad=review_args(ref);bad['review']['scope']['status']='unknown';cases.append(bad)
        bad=review_args(ref);bad['review']['scope']['reason']=' ';cases.append(bad)
        bad=review_args(ref);bad['review']['scope']['status']='not_applicable';cases.append(bad)
        bad=review_args(ref,'needs_revision');bad.pop('issue');cases.append(bad)
        cases.append(review_args('answer:old'))
        for args in cases:
            with self.subTest(args=args):
                self.assertEqual(self.adapter.execute_tool(self.env,'verify_answer',args).status,'invalid_output')
                self.assertFalse(self.adapter.terminal_status(self.env)['terminal'])

    def test_new_candidate_invalidates_old_approval_reads_do_not(self):
        ref=self.submit();self.adapter.execute_tool(self.env,'verify_answer',review_args(ref))
        self.adapter.execute_tool(self.env,'inspect_text',{'document_id':'context','offset':3})
        self.adapter.execute_tool(self.env,'inspect_text',{'document_id':'context','offset':0})
        self.assertTrue(self.adapter.terminal_status(self.env)['terminal'])
        state=self.adapter._state(self.env);evidence=state['history'][ref]['depends_on']
        self.adapter.execute_tool(self.env,'submit_answer',{'answer':[{'type':'text','value':'a different definition'}],'evidence_ids':evidence})
        state=self.adapter.public_observation(self.env)
        self.assertFalse(state['terminal']);self.assertEqual(state['completion_review']['status'],'not_reviewed')

    def test_resolved_historical_failure_does_not_block_approved_candidate(self):
        ref=self.submit()
        self.adapter.execute_tool(self.env,'verify_answer',review_args(ref,'insufficient_evidence','coverage'))
        self.assertFalse(self.adapter.terminal_status(self.env)['terminal'])
        self.adapter.execute_tool(self.env,'inspect_text',{'document_id':'context','offset':0})
        self.adapter.execute_tool(self.env,'verify_answer',review_args(ref))
        state=self.adapter.public_observation(self.env)
        self.assertTrue(state['ready_to_stop']);self.assertIsNone(state['last_error'])
        self.assertIsNotNone(state['last_failure'])

    def test_full_length_issue_is_preserved_and_reason_bound_is_separate(self):
        ref=self.submit();args=review_args(ref,'needs_revision')
        args['issue']='Concrete public scope correction. '*25
        self.assertGreater(len(args['issue']),250);self.assertLessEqual(len(args['issue']),1000)
        result=self.adapter.execute_tool(self.env,'verify_answer',args)
        self.assertEqual(result.status,'failed')
        context=self.adapter.executor_context(self.env,'Failure Diagnoser')
        self.assertEqual(context['last_failure']['arguments']['issue'],args['issue'])
        self.assertIn('review_not_completed',context['public_execution_contract']['task_status_contract'])
        self.assertEqual(context['public_execution_contract']['feedback_contract']['text_limits']['verify_answer.review.*.reason'],240)

    def test_input_change_prevents_new_approval_and_invalidates_readiness(self):
        ref=self.submit();self.adapter.execute_tool(self.env,'verify_answer',review_args(ref))
        path=self.env.workspace_dir/'public/task.json';path.write_text('{}',encoding='utf-8')
        self.assertEqual(self.adapter.execute_tool(self.env,'verify_answer',review_args(ref)).status,'invalid_output')
        self.assertFalse(self.adapter.public_observation(self.env)['ready_to_stop'])

    def test_approval_cannot_override_failed_consistency(self):
        ref=self.submit();state=self.adapter._state(self.env);evidence=state['history'][ref]['depends_on']
        new=self.adapter.execute_tool(self.env,'submit_answer',{'answer':[{'type':'text','value':'An invented unrelated definition.'}],'evidence_ids':evidence})
        result=self.adapter.execute_tool(self.env,'verify_answer',review_args(new.output['artifact_id']))
        self.assertEqual(result.status,'failed');self.assertFalse(result.output['data']['evidence_consistent'])
        self.assertFalse(self.adapter.terminal_status(self.env)['terminal'])

    def test_no_gold_oracle_and_legacy_adapter_unchanged(self):
        # Wrong answer fully supported by a table: dishonest/incorrect agent
        # approval can still be wrong. This contract never silently uses gold.
        pack=BANK/'packs/structured_data_processing/structuredv4-01-sa-wtq'
        env=self.adapter.materialize(pack/'manifest.json',self.folder/'other_episode/workspace')
        self.adapter.execute_tool(env,'inspect_table',{'table_id':'table'})
        self.adapter.execute_tool(env,'analyze_table',{'table_id':'table','operation':'count','submit':True})
        ref=self.adapter._state(env)['current']['answer']
        self.assertFalse(self.adapter.final_audit(pack/'manifest.json',self.folder/'other_episode')['passed'])
        result=self.adapter.execute_tool(env,'verify_answer',review_args(ref))
        self.assertTrue(result.output['data']['passed'])
        legacy=TableQAV24Adapter();old=legacy.materialize(PACK/'manifest.json',self.folder/'legacy')
        read=legacy.execute_tool(old,'inspect_text',{'document_id':'context'})
        legacy.execute_tool(old,'submit_answer',{'answer':read_json(PACK/'private/answer.json')['answer'],'evidence_ids':[read.output['artifact_id']]})
        self.assertEqual(legacy.execute_tool(old,'verify_answer',{}).status,'success')
        self.assertTrue(legacy.terminal_status(old)['terminal'])

    def test_actor_one_request_one_action_and_public_context(self):
        ref=self.submit();role=next(x for x in read_json(FROZEN/'roles.json') if x['agent_id']=='Evidence Verifier')
        actor=StructuredSingleActionActor(None,'mock');actor._query=Mock(return_value=(json.dumps({'tool':'verify_answer','arguments':review_args(ref)}),{}))
        result=actor.execute(env=self.env,adapter=self.adapter,action=role['agent_id'],role_profile=role,task=self.env.manifest.task)
        self.assertEqual(len(result['requests']),1);self.assertEqual(len(result['tool_events']),1)
        self.assertEqual(result['status'],'success');actor._query.assert_called_once()
        context=self.adapter.executor_context(self.env,role['agent_id'],role)
        self.assertEqual(context['completion_review_protocol'],PROTOCOL)
        for forbidden in ('"source_answer"','"reference_actions"','"answer_formulas"','"modality_necessity"'):
            self.assertNotIn(forbidden,json.dumps(context))

    def test_stop_is_not_forced_into_another_role(self):
        router=Mock();router.reset=Mock();router.select=Mock(return_value=RoutingDecision('STOP',{}))
        runner=SharedTrajectoryRunner(router=router,actor=Mock(),max_calls=12)
        result=runner.run(manifest_path=PACK/'manifest.json',adapter=self.adapter,
            workspace=self.folder/'stop_workspace',output_dir=self.folder/'stop_episode',roles=read_json(FROZEN/'roles.json'))
        self.assertEqual(result['terminal_reason'],'PREMATURE_STOP');self.assertFalse(result['passed'])
        self.assertEqual(result['executor_calls'],0)


if __name__=='__main__':unittest.main()
