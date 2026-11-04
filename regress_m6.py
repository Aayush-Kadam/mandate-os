"""M6 regression replay: historical M1-M5 artifacts are read-only."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest

OUT=Path('results/m6')


def main():
    start=time.perf_counter();suite=unittest.defaultTestLoader.discover('tests')
    with (OUT/'tests-final.txt').open('w') as log:r=unittest.TextTestRunner(stream=log,verbosity=2).run(suite)
    report={'executed':r.testsRun,'passed':r.testsRun-len(r.failures)-len(r.errors)-len(r.skipped),'failed':len(r.failures),'errors':len(r.errors),'skipped':len(r.skipped),'runtime_seconds':time.perf_counter()-start}
    (OUT/'tests.json').write_text(json.dumps(report,indent=2));print(report,flush=True);assert r.wasSuccessful()
    env=os.environ.copy();env['MANDATE_M2_RESULTS']=str(OUT/'m2-regression')
    with (OUT/'m2-regression-console.txt').open('w') as log:subprocess.run([sys.executable,'campaign_m2.py'],env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    with (OUT/'m1r-regression-console.txt').open('w') as log:subprocess.run([sys.executable,'-c',"from acceptance_m1r import run;raise SystemExit(not run('results/m6/m1r-acceptance.json'))"],stdout=log,stderr=subprocess.STDOUT,check=True)
    target=OUT/'m3-regression';target.mkdir(exist_ok=True)
    import campaign_m3
    campaign_m3.OUT=target;campaign_m3.crashes()
    import acceptance_m3
    acceptance_m3.OUT=target;acceptance_m3.flagship_pair()
    target=OUT/'m4-regression';target.mkdir(exist_ok=True)
    for name in ['frozen-corpus.jsonl','corpus-manifest.json','supplemental-controls.jsonl','supplemental-manifest.json']:shutil.copy2(Path('results/m4')/name,target/name)
    paths=list(Path('mandate_os/lab').glob('*.py'))+[Path(x) for x in ['mandate_os/transactions.py','mandate_os/risk.py','mandate_os/lifecycle.py','reference_finance.py','run_m4_lab.py']]
    (target/'evaluation-freeze.json').write_text(json.dumps({'source_sha256':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},'purpose':'regression replay of unchanged frozen M4 cases against M5-instrumented code, not a new blind benchmark'},indent=2))
    import run_m4_lab
    run_m4_lab.OUT=target;run_m4_lab.evaluate()
    import supplement_m4
    supplement_m4.OUT=target;supplement_m4.evaluate()
    import rescore_m4
    rescore_m4.OUT=target;rescore_m4.main()
    base=json.loads((OUT/'historical-baseline.json').read_text())
    checks={f:hashlib.sha256(Path(f).read_bytes()).hexdigest()==h for f,h in base.items()}
    (OUT/'preservation.json').write_text(json.dumps(checks,indent=2));assert all(checks.values())
    import recheck_m5_for_m6
    recheck_m5_for_m6.main()
    print('Full prior regression replay completed; historical artifacts unchanged.',flush=True)


if __name__=='__main__':main()
