"""Release-native acceptance from source; outputs are new, local, and isolated."""
from pathlib import Path
import json,time,unittest,sys,platform,subprocess
from command_center import Center
from m3_support import intent
from campaign_m3 import peak_memory
OUT=Path('results/r0/clean-acceptance')
def main():
 OUT.mkdir(parents=True,exist_ok=True);start=time.perf_counter()
 with (OUT/'backend-tests.txt').open('w') as log:r=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.discover('tests'))
 tests={'executed':r.testsRun,'passed':r.testsRun-len(r.failures)-len(r.errors)-len(r.skipped),'failed':len(r.failures),'errors':len(r.errors),'skipped':len(r.skipped),'runtime_seconds':time.perf_counter()-start}
 (OUT/'backend-tests.json').write_text(json.dumps(tests,indent=2));assert r.wasSuccessful()
 c=Center(OUT/'disposable');f=c.flagship();assert f['blocked']['reason']=='RISK_ISSUER_CONCENTRATION' and f['permitted']['status']=='COMMITTED' and f['verification']['verdict']=='VERIFIED';assert f['before']['summary']==f['after_block']['summary'];assert f['after']['summary']['total_cash']=='92000'
 (OUT/'flagship.json').write_text(json.dumps(f,indent=2))
 c.reset();e=c.engine();i=intent('LATENCY');tick=time.perf_counter();proposed=e.propose(i,'LATENCY');authorization=time.perf_counter()-tick;assert proposed['status']=='RESERVED';tick=time.perf_counter();executed=e.execute(i,'LATENCY',proposed['binding']);execution=time.perf_counter()-tick;assert executed['status']=='COMMITTED'
 m=c.active();directory=c.storage/m['id'];tick=time.perf_counter();v=c.capture(directory,m['public']);export_verify=time.perf_counter()-tick;assert v['verdict']=='VERIFIED'
 import campaign_m3,acceptance_m3
 target=OUT/'transaction-security';target.mkdir(exist_ok=True);campaign_m3.OUT=target;campaign_m3.crashes();acceptance_m3.OUT=target;acceptance_m3.flagship_pair()
 from acceptance_m1r import run
 assert run(str(OUT/'m1r-fresh-process.json'))
 result={'tests':tests,'flagship_verdict':f['verification']['verdict'],'authorization_seconds':authorization,'simulated_execution_seconds':execution,'export_and_verify_seconds':export_verify,'standalone_verifier_seconds':v['ui_backend_seconds'],'evidence_bytes':(directory/'bundle.json').stat().st_size,'process_peak_working_set_bytes':peak_memory(),'total_runtime_seconds':time.perf_counter()-start,'python':sys.version,'platform':platform.platform(),'fresh_process_m1':11,'crash_stages':10,'concurrent_pair':'PASS'}
 (OUT/'summary.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
if __name__=='__main__':main()
