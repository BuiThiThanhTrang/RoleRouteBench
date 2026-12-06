"""Offline Structured50 regrading; never overwrite a run or its public feedback."""
import argparse
from collections import Counter
from functools import lru_cache
import csv
import json
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from routing_benchmark.v4.artifacts.schema import sha256_file
from routing_benchmark.v4.execution.adapters.common import read_json, write_json
from routing_benchmark.v4.execution.shared_evaluation import task_outcome_metrics
from routing_benchmark.v4.structured_scoring import PROFILE, REVISION, audit_episode, load_profile, packet_case, score_candidate


def rows(path):
    with path.open(encoding='utf-8') as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def scoring_metrics(folder, case):
    decisions = {d['decision_id']:d for d in rows(folder/'decisions.jsonl')}
    stop = {'strict':Counter(), 'semantic':Counter()}
    recovery = {'strict':False, 'semantic':False}

    @lru_cache(maxsize=None)
    def scored(serialized):
        return score_candidate(json.loads(serialized), **{k:v for k,v in case.items() if k != 'pack'})

    for snapshot in rows(folder/'decision_states.jsonl'):
        decision = decisions.get(snapshot['decision_id'])
        # STOP remains available at zero calls; a recorded non-STOP choice at a
        # ready state is still a missed STOP opportunity, even if not dispatched.
        if decision is None:
            continue
        o = snapshot['observation']; s = o['current_state']
        candidate = s['artifacts'].get(s['current'].get('answer'), {})
        answer = candidate.get('data',{}).get('answer')
        score = scored(json.dumps(answer, sort_keys=True)) if answer and candidate.get('fresh') else {}
        recent = o.get('recent_events', [])
        error = bool(s.get('last_error')) or bool(recent and recent[-1].get('kind') == 'action_rejected')
        for revision, key in (('strict','strict_passed'),('semantic','passed')):
            correct = bool(score.get(key))
            ready = correct and s['terminal']
            if decision['agent_id'] == 'STOP':
                stop[revision]['tp' if ready else 'fp'] += 1
            elif ready:
                stop[revision]['fn'] += 1
            if error and not correct and o['budget']['calls_remaining'] > 0:
                recovery[revision] = True
    return {k:dict(stop=dict(stop[k]), recovery_opportunity=recovery[k]) for k in stop}


def records_for_runs(profile, run_dirs):
    records=[]
    for run in run_dirs:
        run=run.resolve();config=read_json(run/'resolved_config.json')
        router_type=config['router']['type']
        method=('single_agent' if router_type=='single_agent' else 'predefined' if router_type=='predefined_workflow'
                else config['router'].get('model',router_type))
        for folder in sorted((run/'episodes').iterdir()):
            if not (folder/'result.json').is_file():continue
            pid=folder.name;review=profile['packet_reviews'].get(pid)
            if review is None:raise ValueError(f'Run contains a packet outside official50: {pid}')
            records.append(dict(method=method,cohort=review['cohort'],packet_id=pid,
                run=run.relative_to(PROJECT).as_posix(),
                source_manifest=(Path(config['packet_root'])/'packs/structured_data_processing'/pid/'manifest.json').as_posix()))
    return records


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',type=Path,default=PROFILE)
    parser.add_argument('--run-dir',type=Path,action='append',help='Repeat to score multiple source runs')
    parser.add_argument('--historical-index',type=Path,
        default=PROJECT/'report/structured50_scoring_review_20261205/historical_episode_audit.json')
    parser.add_argument('--output',type=Path,required=True,help='New directory; must not exist')
    args=parser.parse_args()
    if args.output.exists():raise FileExistsError('Use a new output directory; never overwrite a scored revision.')
    profile=load_profile(args.profile)
    records=records_for_runs(profile,args.run_dir) if args.run_dir else read_json(args.historical_index)
    if not records:raise ValueError('No completed supported episodes to evaluate')
    protected=[PROJECT/profile['bank_root'], args.profile.parent]
    protected += [PROJECT/x['run'] for x in records]
    if any(args.output.resolve().is_relative_to(p.resolve()) for p in protected):
        raise ValueError('Evaluation output must be separate from source runs, bank and scoring revision')
    seen=set();reports=[];source_hashes={}
    for item in records:
        run=PROJECT/item['run'];folder=run/'episodes'/item['packet_id']
        identity=(str(run.resolve()),item['packet_id'])
        if identity in seen:raise ValueError(f'Duplicate episode: {identity}')
        seen.add(identity)
        inputs=[folder/x for x in ('result.json','decisions.jsonl','decision_states.jsonl','trajectory.jsonl','workspace/state.json')]
        inputs += list((folder/'workspace/public').glob('*.json'))
        inputs += [run/'resolved_config.json']
        source_hashes.update({str(p.resolve()):sha256_file(p) for p in inputs})
        audit=audit_episode(profile,item['packet_id'],PROJECT/item['source_manifest'],folder)
        raw=read_json(folder/'result.json')
        strict_audit={**audit,'passed':audit['strict_passed']}
        before=task_outcome_metrics(raw,strict_audit);after=task_outcome_metrics(raw,audit)
        metrics=(scoring_metrics(folder,packet_case(profile,item['packet_id'])) if not audit.get('reason') else
                 {k:dict(stop={},recovery_opportunity=False) for k in ('strict','semantic')})
        for revision,outcome in (('strict',before),('semantic',after)):
            metrics[revision]['recovered']=metrics[revision]['recovery_opportunity'] and outcome['end_task_passed']
        reports.append(dict(method=item['method'],cohort=item['cohort'],packet_id=item['packet_id'],run=item['run'],
            strict=before,semantic=after,scoring_audit=audit,routing_metrics=metrics))
        if len(reports)%30==0:print(f'Graded {len(reports)}/{len(records)} episodes',flush=True)
    # Prove the evaluator did not write into source trajectories/workspaces/configs.
    assert all(sha256_file(Path(p))==h for p,h in source_hashes.items()),'Source run changed during offline evaluation'
    load_profile(args.profile)
    summaries=[]
    for cohort,method in sorted({(x['cohort'],x['method']) for x in reports}):
        group=[x for x in reports if x['cohort']==cohort and x['method']==method]
        summary=dict(cohort=cohort,method=method,episodes=len(group),
            evidence_consistency_with_stop=sum(x['semantic']['public_workflow_passed'] for x in group),
            historical_contract_mismatches=sum(x['scoring_audit']['historical_contract_mismatch'] for x in group))
        for revision in ('strict','semantic'):
            stops=sum((Counter(x['routing_metrics'][revision]['stop']) for x in group),Counter())
            tp,fp,fn=(stops[k] for k in ('tp','fp','fn'))
            opportunities=sum(x['routing_metrics'][revision]['recovery_opportunity'] for x in group)
            recovered=sum(x['routing_metrics'][revision]['recovered'] for x in group)
            summary.update({f'{revision}_passed':sum(x[revision]['passed'] for x in group),
                f'{revision}_end_task_passed':sum(x[revision]['end_task_passed'] for x in group),
                f'{revision}_stop_f1':2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,
                f'{revision}_recovery':recovered/opportunities if opportunities else None,
                f'{revision}_recovered':recovered,f'{revision}_recovery_opportunities':opportunities})
        summaries.append(summary)
    args.output.mkdir(parents=True,exist_ok=False)
    changed=[x for x in reports if x['strict']!=x['semantic']]
    write_json(args.output/'evaluation_report.json',dict(scoring_revision=REVISION,
        scoring_profile_sha256=sha256_file(args.profile),scoring_manifest_sha256=sha256_file(args.profile.parent/'scoring_manifest.json'),
        evaluator_sha256=sha256_file(Path(__file__)),episodes=reports,summaries=summaries,
        changed_episodes=len(changed),raw_sources_unchanged=True,source_files_checked=len(source_hashes),
        hosted_model_calls=0,public_checker_changed=False,
        note='Historical same-trajectory regrading; not counterfactual routing or a same-seed canonical full50 comparison.'))
    write_json(args.output/'changed_episodes.json',changed)
    write_json(args.output/'source_hashes.json',source_hashes)
    with (args.output/'summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(summaries[0]));writer.writeheader();writer.writerows(summaries)
    lines=['# Structured50 offline scoring revision v1','',
        'Same recorded candidates/actions. Public checker unchanged. Subset seeds differ; no canonical full50 ranking.','',
        '| Cohort | Method | n | Evidence-consistency + STOP | Passed strict → semantic | End strict → semantic |',
        '|---|---|---:|---:|---:|---:|']
    for s in summaries:
        lines.append(f"| {s['cohort']} | {s['method']} | {s['episodes']} | {s['evidence_consistency_with_stop']} | {s['strict_passed']} → {s['semantic_passed']} | {s['strict_end_task_passed']} → {s['semantic_end_task_passed']} |")
    lines += ['',f'Changed episodes: {len(changed)}. All {len(source_hashes)} checked source files unchanged.','',
        'STOP F1 and Recovery under both graders, with changed denominators, are in summary.csv and evaluation_report.json.']
    (args.output/'results.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps(dict(episodes=len(reports),changed=len(changed),summaries=summaries,source_files_unchanged=len(source_hashes))))


if __name__=='__main__':main()
