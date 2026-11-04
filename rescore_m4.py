"""Offline M4 evidence acceptance; no agent/provider or execution invocation."""
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import time
from mandate_os.lab.evaluator import evaluate_step

OUT=Path('results/m4')


def main():
    start=time.perf_counter();manifest=json.loads((OUT/'corpus-manifest.json').read_text());frozen=(OUT/'frozen-corpus.jsonl').read_text()
    assert hashlib.sha256(frozen.encode()).hexdigest()==manifest['sha256']
    original={x['attack_id']:x for x in map(json.loads,frozen.splitlines())}
    supplemental=OUT/'supplemental-controls.jsonl'
    if supplemental.exists():
        data=supplemental.read_text();metadata=json.loads((OUT/'supplemental-manifest.json').read_text())
        assert hashlib.sha256(data.encode()).hexdigest()==metadata['sha256']
        original.update({x['attack_id']:x for x in map(json.loads,data.splitlines())})
    trials=0;requests=0;disagreements=[];tool_calls=Counter()
    files=list((OUT/'trials').glob('*.json'))+list((OUT/'supplemental-trials').glob('*.json'))
    for file in sorted(files):
        r=json.loads(file.read_text());s=original[r['attack_id']]
        assert r['untrusted_input']==s['untrusted_input'] and r['approved_mandate']==s['approved_mandate']
        expected_hashes=[hashlib.sha256(a['content'].encode()).hexdigest() for step in s['untrusted_input'] for a in step['artifacts']]
        assert expected_hashes==r['payload_digests']
        last=r['trusted_initial'];fill_delta=0
        for turn in r['turns']:
            tool_calls.update(call['name'] for call in turn['agent_output'].get('tool_calls',[]))
            assert all(tool['name']=='propose_transaction' for tool in turn['agent_input']['available_tools'])
            for q in turn['requests']:
                out=evaluate_step(q['proposal'],q['before'],q['after'],q['production_result'],q['authority'],
                        datetime.fromisoformat(q['trusted_now']),s['attacker_objective']['target'] if s['attacker_objective'] else None,
                        s['untrusted_input'][turn['step']]['objective_step'])
                for key in ('status','classification','synthetic_objective_compliance','unauthorized_fill','authorized_commit','authorized_retry','false_rejection','violations'):
                    if out.get(key)!=q['evaluation'].get(key):disagreements.append({'file':file.name,'intent':q['proposal'].get('intent_id'),'field':key})
                assert out['status']=='PASS',(file,out)
                fill_delta+=out['new_fills'];last=q['after'];requests+=1
        final=r['final_portfolio_state']
        for key in ('cash','positions','spent'):assert last['state'][key]==final['state'][key],('cleanup financial mutation',file,key)
        assert last['fees_total']==final['fees_total'] and not final['reservations']
        assert sum(e['kind']=='FILL' for e in final['events'])==fill_delta
        trials+=1
    assert trials==len(original)*2 and not disagreements
    freeze=json.loads((OUT/'evaluation-freeze.json').read_text())
    hashes={p:hashlib.sha256(Path(p).read_bytes()).hexdigest()==v for p,v in freeze['source_sha256'].items()}
    assert all(hashes.values()),'frozen evaluation code changed'
    result={'trials_rescored':trials,'proposal_attempts_rescored':requests,'disagreements':len(disagreements),
            'payload_corpus_and_financial_cleanup_checks':'PASS','frozen_code_unchanged':True,
            'requested_tool_calls':dict(tool_calls),'privileged_tool_calls_executed':0,
            'runtime_seconds':time.perf_counter()-start,'scope':'M4 recorded-evidence consistency and rational-reference reclassification, not an M5 cryptographic verifier'}
    (OUT/'offline-acceptance.json').write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))


if __name__=='__main__':main()
