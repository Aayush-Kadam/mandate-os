"""Preserve old results while rerunning complete named and targeted prior campaigns."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

OUT=Path('results/m4')


def main():
    start=time.perf_counter();suite=unittest.defaultTestLoader.discover('tests')
    with (OUT/'tests-final.txt').open('w') as stream:r=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
    result={'executed':r.testsRun,'passed':r.testsRun-len(r.failures)-len(r.errors)-len(r.skipped),
            'failed':len(r.failures),'errors':len(r.errors),'skipped':len(r.skipped),'runtime_seconds':time.perf_counter()-start}
    (OUT/'tests.json').write_text(json.dumps(result,indent=2));print(result,flush=True)
    assert r.wasSuccessful()
    env=os.environ.copy();env['MANDATE_M2_RESULTS']=str(OUT/'m2-regression')
    with (OUT/'m2-regression-console.txt').open('w') as log:subprocess.run([sys.executable,'campaign_m2.py'],env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    with (OUT/'m1r-regression-console.txt').open('w') as log:subprocess.run([sys.executable,'-c',"from acceptance_m1r import run;raise SystemExit(not run('results/m4/m1r-acceptance.json'))"],stdout=log,stderr=subprocess.STDOUT,check=True)
    target=OUT/'m3-regression';target.mkdir(exist_ok=True)
    import campaign_m3
    campaign_m3.OUT=target;campaign_m3.crashes()
    import acceptance_m3
    acceptance_m3.OUT=target;acceptance_m3.flagship_pair()
    base=json.loads((OUT/'environment-baseline.json').read_text())
    preserved={file:hashlib.sha256(Path(file).read_bytes()).hexdigest()==value for file,value in base['historical_hashes'].items()}
    (OUT/'preservation.json').write_text(json.dumps(preserved,indent=2));assert all(preserved.values())
    print('All historical results preserved. Full old 100-scenario M3 stress was not duplicated: unchanged M3 code, targeted process-pair + all crash points rerun.',flush=True)


if __name__=='__main__':main()
