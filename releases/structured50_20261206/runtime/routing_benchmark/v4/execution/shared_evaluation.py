"""Accounting and review export without modifying raw execution records."""
from collections import Counter


def task_outcome_metrics(run_result, end_task_audit):
    """Normalize offline task success; never change runner feedback or records."""
    public_pass = bool(run_result.get('public_workflow_passed', run_result.get('passed', False)))
    audited = end_task_audit.get('passed') if isinstance(end_task_audit, dict) else None
    end_pass = audited if isinstance(audited, bool) else None
    return {'public_workflow_passed': public_pass, 'end_task_passed': end_pass,
            'passed': None if end_pass is None else public_pass and end_pass,
            'task_evaluated': end_pass is not None, 'task_metric_version': 'task_success_with_stop.v1'}


def decision_accounting(decisions):
    groups=Counter(d['dispatch_status'] for d in decisions)
    return {'router_decisions':len(decisions),'dispatched':groups['dispatched'],
        'precondition_rejected':groups['precondition_rejected'],'stop_handled':groups['stop_handled'],
        'suppressed_by_budget':groups['suppressed_by_budget'],
        'primary_routing_decisions':len(decisions)-groups['suppressed_by_budget']}


def classify_legacy(states,events):
    by_id={s['decision_id']:s for s in states}
    records=[]
    for event in events:
        if event['kind']!='router_decision': continue
        remaining=by_id[event['decision_id']]['observation']['budget']['calls_remaining']
        status='stop_handled' if event['agent_id']=='STOP' else 'suppressed_by_budget' if remaining==0 else 'dispatched'
        records.append({**event,'dispatch_status':status})
    return decision_accounting(records)


def episode_metrics(decisions,events,labels=None):
    output=decision_accounting(decisions)
    eligible=[d for d in decisions if d['dispatch_status']!='suppressed_by_budget']
    outcomes=Counter()
    roles=Counter()
    usage=Counter()
    generation_failures=Counter()
    missing_usage=0
    observed_tokens=0
    transitions=Counter()
    executed=[d['agent_id'] for d in decisions if d['dispatch_status']=='dispatched']
    for left,right in zip(executed,executed[1:]): transitions[f'{left} -> {right}']+=1
    for event in events:
        if event.get('kind')!='role_execution': continue
        roles[event['agent_id']]+=1
        outcomes[event['status']]+=1
        for response in event['result'].get('responses',[]):
            metadata=response['metadata']
            if metadata.get('usage') is None:
                missing_usage+=1
            if metadata.get('generation_error'):
                generation_failures[metadata['generation_error']]+=1
            observed_tokens+=metadata.get('observed_completion_tokens',0)
            for key,value in (metadata.get('usage') or {}).items():
                if isinstance(value,(int,float)): usage[key]+=value
    output.update({'role_calls':dict(roles),'role_transitions':dict(transitions),'executor_outcomes':dict(outcomes),
        'token_usage':dict(usage),'valid_action_accuracy':None,'human_review_status':'pending'})
    output.update(executor_generation_failures=dict(generation_failures),
                  responses_without_provider_usage=missing_usage,
                  observed_completion_tokens=observed_tokens,
                  provider_token_usage_complete=missing_usage==0)
    if labels is not None:
        scored=[d for d in eligible if d['decision_id'] in labels]
        output['human_labeled_decisions']=len(scored)
        output['valid_action_accuracy']=sum(d['agent_id'] in labels[d['decision_id']] for d in scored)/len(scored) if scored else None
    return output


def table_qa_metrics(states, decisions, events):
    """Measure public progress and stopping opportunities from recorded observations."""
    observations = [row["observation"] for row in states]
    ready = next((i for i, row in enumerate(observations) if row["current_state"]["terminal"]), None)
    final_stop = next((i for i, row in enumerate(decisions) if row["dispatch_status"] == "stop_handled"), None)
    seen = set()
    failure_before_ready = False
    for i, row in enumerate(observations):
        state = row["current_state"]
        seen.update(item["kind"] for item in state["artifacts"].values())
        if state["last_error"] and (ready is None or i < ready):
            failure_before_ready = True
    return {
        "milestones": sorted(seen),
        "ready_with_budget": any(row["current_state"]["terminal"] and row["budget"]["calls_remaining"] > 0
                                 for row in observations),
        "premature_stop_with_budget": bool(final_stop is not None and
            not observations[final_stop]["current_state"]["terminal"] and
            observations[final_stop]["budget"]["calls_remaining"] > 0),
        "calls_after_first_ready": (
            sum(row["dispatch_status"] in ("dispatched", "precondition_rejected") for row in decisions[ready:])
            if ready is not None else None
        ),
        "public_failure_observed_before_ready": failure_before_ready,
        "ready_after_public_failure": failure_before_ready and ready is not None,
        "no_progress_role_calls": sum(event.get("status") == "no_progress" for event in events),
    }


def formal_v2_metrics(states, decisions, events):
    """Derive obligation progress and recovery only from recorded public states."""
    observations = [row["observation"]["current_state"] for row in states]
    if not observations:
        return {}
    def progress(state):
        return sum(row.get("candidate_status") != "placeholder" for row in state.get("obligations", []))
    failed_compile = False
    failed_verification = False
    for state in observations:
        compilation = state.get("artifacts", {}).get("compilation", {})
        verification = state.get("artifacts", {}).get("verification", {})
        if compilation.get("fresh") and '"returncode": 0' not in compilation.get("content", ""):
            failed_compile = True
        if verification.get("fresh") and '"passed": true' not in verification.get("content", "").lower():
            failed_verification = True
    terminal_index = next((index for index, state in enumerate(observations) if state.get("terminal")), None)
    proof_hashes = {row["obligation_id"]: set() for row in observations[0].get("obligations", [])}
    for state in observations:
        for row in state.get("obligations", []):
            proof_hashes.setdefault(row["obligation_id"], set()).add(row.get("proof_hash"))
    return {
        "obligation_count": len(observations[0].get("obligations", [])),
        "initial_candidate_obligations": progress(observations[0]),
        "max_candidate_obligations": max(map(progress, observations)),
        "final_candidate_obligations": progress(observations[-1]),
        "obligations_with_candidate_change": sum(len(hashes) > 1 for hashes in proof_hashes.values()),
        "authoritative_failure_observed": failed_compile or failed_verification,
        "recovered_to_terminal": bool((failed_compile or failed_verification) and terminal_index is not None),
        "first_terminal_state_index": terminal_index,
        "semantic_progress_role_calls": sum(event.get("kind") == "role_execution" and event.get("semantic_delta") == "state_changed" for event in events),
    }
