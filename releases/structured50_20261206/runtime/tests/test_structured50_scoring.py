from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from routing_benchmark.v4.execution.adapters.common import read_json, write_json
from routing_benchmark.v4.execution.adapters.table_qa_v2_4 import TableQAV24Adapter
from routing_benchmark.v4.structured_scoring import PROJECT, PROFILE, audit_episode, load_profile, packet_case, score_candidate


class Structured50ScoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = load_profile(PROFILE)

    def score(self, pid, answer):
        case = packet_case(self.profile, pid)
        return score_candidate(answer, **{k:v for k,v in case.items() if k != 'pack'})

    def assert_grade(self, pid, answer, passed, **flags):
        result = self.score(pid, answer)
        self.assertEqual(result['passed'], passed, (pid, answer, result))
        for key,value in flags.items():self.assertEqual(result[key], value)
        return result

    def test_all50_gold_self_match_and_numeric_controls(self):
        for pid in self.profile['packet_reviews']:
            case=packet_case(self.profile,pid);gold=case['gold']['answer']
            with self.subTest(packet=pid):
                self.assert_grade(pid,gold,True,strict_passed=True)
                if all(x['type']=='number' for x in gold):
                    for mode in ('offset','unit','sign','scale'):
                        wrong=deepcopy(gold)
                        for x in wrong:
                            from decimal import Decimal
                            value=Decimal(str(x['value']))
                            if mode=='offset':x['value']=str(value+17)
                            if mode=='unit':x['unit']='__wrong_dimension__'
                            if mode=='sign':x['value']=str(-value)
                            if mode=='scale':x['value']=str(value*100)
                        if wrong!=gold:self.assert_grade(pid,wrong,False)

    def test_reviewed_complete_answers_and_markers(self):
        for pid,rule in self.profile['packet_rules'].items():
            for accepted in rule.get('accepted_complete_answers',[]):
                answer=[{'type':'text','value':accepted['answer']}]
                with self.subTest(packet=pid,answer=answer):
                    self.assert_grade(pid,answer,True,strict_passed=False,representation_mismatch=True)
                    self.assert_grade(pid,[{'type':'text','value':accepted['answer'].upper()}],True)
                    self.assert_grade(pid,[{'type':'text','value':'Not '+accepted['answer']}],False)
                    self.assert_grade(pid,[{'type':'text','value':accepted['answer']+' Payment is zero.'}],False)
                    self.assert_grade(pid,answer*2,False)

    def test_wrong_definition_content_and_partial_spans(self):
        pid='structuredv4-16-sa-tatqa'
        for value in ['Vessel Calendar Days is not the total number of days the vessels were in our fleet.',
                      'the total number of days','the total number of ships in our fleet.',
                      'Vessel Calendar Days is the total number of days the vessels were not in our fleet.',
                      'Vessel Calendar Days is the total number of days the vessels were in our fleet. The fleet was sold.']:
            self.assert_grade(pid,[{'type':'text','value':value}],False)
        self.assert_grade('structuredv4-15-sa-tatqa',[{'type':'text','value':'Other items(1)'}],False)
        self.assert_grade('structuredv2-39-sa-tatqa',[{'type':'text','value':'The financial statements were approved by the auditors.'}],False)

    def test_year_set_types_delimiters_and_deduplication(self):
        pid='structuredv4-17-sa-tatqa'
        positives=[
            [{'type':'text','value':'2019, 2018, 2017'}],
            [{'type':'text','value':'2019; 2018 and 2017'}],
            [{'type':'text','value':'2019, 2018, and 2017'}],
            [{'type':'text','value':'2019'},{'type':'number','value':2018},{'type':'date','value':'2017'}],
            [{'type':'text','value':'2019'},{'type':'number','value':2018.0},{'type':'date','value':'2017'}],
            [{'type':'text','value':'2019, 2018, 2017'}]*2,
        ]
        for answer in positives:self.assert_grade(pid,answer,True,representation_mismatch=True)
        result=self.score(pid,positives[-1]);self.assertIn('duplicate_set_values',result['diagnostics'])
        for text in ['2019, 2018','2019, 2018, 2017, 2016','not 2019, 2018, 2017',
                     '2019 to 2017','2019, 2018 or 2017','The years are 2019, 2018, 2017.',
                     '2019-01, 2018-01, 2017-01','12019, 2018, 2017','2019,,2018,2017']:
            self.assert_grade(pid,[{'type':'text','value':text}],False)
        self.assert_grade(pid,[{'type':'date','value':'2019-01'},{'type':'date','value':'2018'},{'type':'date','value':'2017'}],False)
        # The year-list grammar must not reinterpret a scalar count task.
        self.assert_grade('structuredv4-01-sa-wtq',[{'type':'text','value':'6'}],False)

    def test_stop_opportunity_remains_at_zero_call_budget(self):
        from scripts.evaluate_structured50_scoring import scoring_metrics
        case=packet_case(self.profile,'structuredv4-16-sa-tatqa')
        with TemporaryDirectory(dir=PROJECT/'tests') as tmp:
            folder=Path(tmp)
            decision={'decision_id':'last','agent_id':'Table Inspector','dispatch_status':'suppressed_by_budget'}
            snapshot={'decision_id':'last','observation':{'budget':{'calls_remaining':0},'recent_events':[],
                'current_state':{'current':{'answer':'answer:1'},'terminal':True,'last_error':None,
                    'artifacts':{'answer:1':{'fresh':True,'data':{'answer':case['gold']['answer']}}}}}}
            (folder/'decisions.jsonl').write_text(json.dumps(decision)+'\n',encoding='utf-8')
            (folder/'decision_states.jsonl').write_text(json.dumps(snapshot)+'\n',encoding='utf-8')
            result=scoring_metrics(folder,case)
            self.assertEqual(result['strict']['stop'],{'fn':1})
            self.assertEqual(result['semantic']['stop'],{'fn':1})

    def test_units_and_explicit_scale_only(self):
        pid='structuredv4-11-sa-finqa'
        for unit in ('square feet','SQ FT','ft\u00b2'):
            self.assert_grade(pid,[{'type':'number','value':778000,'unit':unit}],True,unit_policy_conflict=True)
        for answer in [{'type':'number','value':778000,'unit':'square meters'},
                       {'type':'number','value':778,'unit':'square feet'},
                       {'type':'number','value':-778000,'unit':'square feet'}]:
            self.assert_grade(pid,[answer],False)
        pid='structuredv4-19-sa-tatqa'
        self.assert_grade(pid,[{'type':'number','value':'346500000','unit':'USD'}],True,match_rule='unit_scale_equivalence')
        for answer in [{'type':'number','value':'346.5','unit':'USD'},
                       {'type':'number','value':'346500000','unit':'million'},
                       {'type':'number','value':'346500000'},
                       {'type':'number','value':'-346500000','unit':'USD'}]:self.assert_grade(pid,[answer],False)
        # Same alias in another packet must not trigger an undeclared conversion.
        self.assert_grade('structuredv2-08-finqa',[{'type':'number','value':'44800000','unit':'USD'}],False)

    def test_tolerance_unchanged(self):
        pid='structuredv4-14-sa-finqa'
        self.assert_grade(pid,[{'type':'number','value':'0.25','unit':'%'}],True)
        self.assert_grade(pid,[{'type':'number','value':'0.250001','unit':'%'}],False)
        self.assert_grade(pid,[{'type':'number','value':'2.2','unit':'%'}],False)

    def test_bad_schema_is_never_repaired(self):
        pid='structuredv4-16-sa-tatqa'
        for answer in [None,[],{'answer':'the total number of days'},
                       [{'type':'text','value':'x','extra':1}],
                       [{'type':'text','value':'x'*251}],
                       [{'type':'string','value':'x'}]]:
            self.assert_grade(pid,answer,False,answer_schema_valid=False)

    def test_wrong_scope_public_passes_stay_wrong(self):
        cases=[('structuredv4-01-sa-wtq',{'type':'number','value':11}),
               ('structuredv4-05-sa-hitab',{'type':'number','value':1254}),
               ('structuredv4-07-sa-hitab',{'type':'text','value':'territories'}),
               ('structuredv4-18-sa-tatqa',{'type':'number','value':'8.3','unit':'million'}),
               ('structuredv4-20-sa-tatqa',{'type':'number','value':'1','unit':'ratio'})]
        for pid,answer in cases:self.assert_grade(pid,[answer],False)

    def test_adapter_audit_freshness_inputs_and_public_checker_are_preserved(self):
        pid='structuredv4-16-sa-tatqa';case=packet_case(self.profile,pid)
        answer=[{'type':'text','value':self.profile['packet_rules'][pid]['accepted_complete_answers'][0]['answer']}]
        with TemporaryDirectory(dir=PROJECT/'tests') as tmp:
            folder=Path(tmp);adapter=TableQAV24Adapter()
            env=adapter.materialize(case['pack']/'manifest.json',folder/'workspace')
            empty=audit_episode(self.profile,pid,case['pack']/'manifest.json',folder)
            self.assertFalse(empty['passed']);self.assertIn('candidate_missing',empty['diagnostics'])
            inspection=adapter.execute_tool(env,'inspect_text',{'document_id':'context'})
            adapter.execute_tool(env,'submit_answer',{'answer':answer,'evidence_ids':[inspection.output['artifact_id']]})
            before=adapter.public_observation(env)
            result=audit_episode(self.profile,pid,case['pack']/'manifest.json',folder)
            self.assertTrue(result['passed']);self.assertFalse(result['original_audit']['passed'])
            self.assertEqual(before,adapter.public_observation(env))
            # Independent regrading cannot turn an unverified candidate into public terminal.
            self.assertFalse(adapter.terminal_status(env)['terminal'])
            state=read_json(folder/'workspace/state.json');ref=state['current']['answer']
            state['history'][ref]['input_versions']['public/task.json']='__stale__'
            write_json(folder/'workspace/state.json',state)
            stale=audit_episode(self.profile,pid,case['pack']/'manifest.json',folder)
            self.assertFalse(stale['passed']);self.assertIn('candidate_stale',stale['diagnostics'])
            state['history'][ref]['input_versions']=deepcopy(state['input_versions']);write_json(folder/'workspace/state.json',state)
            public=folder/'workspace/public/task.json';public.write_text('{}',encoding='utf-8')
            damaged=audit_episode(self.profile,pid,case['pack']/'manifest.json',folder)
            self.assertFalse(damaged['passed']);self.assertIn('integrity_failure',damaged['diagnostics'])


if __name__=='__main__':unittest.main()
