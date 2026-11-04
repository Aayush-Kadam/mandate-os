"""Final-code recheck of retained positive/negative artifacts, no re-signing."""
import json
from pathlib import Path
import time
from evidence_format import loads
from mandate_verify.engine import verify

OUT=Path('results/m5')


def main():
    start=time.perf_counter();positive=0;decisions=0;failures=[]
    folders=sorted((OUT/'cases').glob('CASE-*'))+[OUT/'flagship',OUT/'concurrency']+sorted((OUT/'m4-native').glob('*'))+list((OUT/'crash-native').glob('*/*'))
    for folder in folders:
        result=verify(loads((folder/'bundle.json').read_bytes()),loads((folder/'trust.json').read_bytes()),loads((folder/'checkpoint.json').read_bytes()))
        if result['verdict']!='VERIFIED':failures.append({'path':str(folder),'result':result})
        else:positive+=1;decisions+=result['decisions']
    root=loads((OUT/'mutation-original-expanded/trust.json').read_bytes());checkpoint=loads((OUT/'mutation-original-expanded/checkpoint.json').read_bytes());detected=0
    for file in sorted((OUT/'mutations-expanded').glob('*.json')):
        try:result=verify(loads(file.read_bytes()),root,checkpoint)
        except ValueError:result={'verdict':'UNSUPPORTED_FORMAT'}
        if result['verdict']=='VERIFIED':failures.append({'path':str(file),'result':result})
        else:detected+=1
    semantic=0
    for file in (OUT/'semantic-mutations-expanded').glob('*.json'):
        b=loads(file.read_bytes());r=verify(b,root,b['checkpoint'])
        if r['verdict']!='FINANCIAL_MISMATCH':failures.append({'path':str(file),'result':r})
        else:semantic+=1
    result={'valid_bundles':len(folders),'valid_verified':positive,'risk_decisions_replayed':decisions,'protected_mutations_detected':detected,
            'semantic_reanchored_inconsistencies_detected':semantic,'failures':failures,'runtime_seconds':time.perf_counter()-start}
    (Path('results/m6')/'m5-recheck.json').write_text(json.dumps(result,indent=2));print(result,flush=True);assert not failures


if __name__=='__main__':main()
