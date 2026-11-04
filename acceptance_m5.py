"""Standalone isolation, new concurrency/crash evidence and resource acceptance."""
import ast
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from evidence_format import canonical,loads
from m3_support import setup,intent,executor
from m5_support import export_case
from mandate_verify.engine import verify

OUT=Path('results/m5')


def audit_imports():
    found=[]
    for file in Path('mandate_verify').glob('*.py'):
        tree=ast.parse(file.read_text())
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):found.extend(a.name for a in node.names)
            if isinstance(node,ast.ImportFrom) and node.module:found.append(node.module)
    forbidden=['mandate_os','reference_finance','m3_support']
    assert not any(name.startswith(tuple(forbidden)) for name in found)
    return sorted(set(found))


def fresh_processes():
    start=time.perf_counter();reports=[];trusted=OUT/'trusted';trusted.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        isolated=Path(directory);shutil.copytree('mandate_verify',isolated/'mandate_verify',ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy2('evidence_format.py',isolated/'evidence_format.py')
        (isolated/'sitecustomize.py').write_text("import sys,importlib.abc\nclass Deny(importlib.abc.MetaPathFinder):\n def find_spec(self,fullname,path=None,target=None):\n  if fullname.startswith(('mandate_os','reference_finance','m3_support')):raise RuntimeError('PRODUCTION_IMPORT_FORBIDDEN')\nsys.meta_path.insert(0,Deny())\n")
        env=os.environ.copy();env.pop('PYTHONPATH',None)
        cases=[('flagship','VERIFIED',0),('concurrency','VERIFIED',0)]
        cases += [(f'cases/CASE-{n:04}','VERIFIED',0) for n in [0,1,9,10,50,99,100,200,333,500,750,999]]
        for name,expected,exitcode in cases:
            folder=(OUT/name).resolve();label=name.replace('/','-');trust=trusted/(label+'.trust.json');checkpoint=trusted/(label+'.checkpoint.json')
            shutil.copy2(folder/'trust.json',trust);shutil.copy2(folder/'checkpoint.json',checkpoint)
            command=[sys.executable,'-m','mandate_verify','--bundle',str(folder/'bundle.json'),'--trust',str(trust.resolve()),'--checkpoint',str(checkpoint.resolve()),'--json','--strict']
            process=subprocess.run(command,cwd=isolated,env=env,capture_output=True,text=True,timeout=30);result=json.loads(process.stdout)
            assert process.returncode==exitcode and result['verdict']==expected,(name,result,process.stderr)
            reports.append({'case':name,'exit_code':process.returncode,'result':result,'isolated_without_production_files':True})
        # Negative controls through the same independent CLI.
        original=(OUT/'mutation-original-expanded').resolve();trust=original/'trust.json';cp=original/'checkpoint.json'
        targets=[(OUT/'mutations-expanded/A06-00.json',cp,'INVALID_HASH_CHAIN'),(OUT/'semantic-mutations-expanded/fees.json',None,'FINANCIAL_MISMATCH')]
        for target,checkpoint,expected in targets:
            if checkpoint is None:
                checkpoint=isolated/'semantic-checkpoint.json';checkpoint.write_bytes(canonical(loads(target.read_bytes())['checkpoint']))
            process=subprocess.run([sys.executable,'-m','mandate_verify','--bundle',str(target.resolve()),'--trust',str(trust),'--checkpoint',str(checkpoint.resolve()),'--strict','--json'],cwd=isolated,env=env,capture_output=True,text=True)
            result=json.loads(process.stdout);assert process.returncode==2 and result['verdict']==expected,result
            reports.append({'case':str(target),'exit_code':2,'result':result,'isolated_without_production_files':True})
        bad=loads((original/'bundle.json').read_bytes());bad['checkpoint']['signature']='00'*64
        bad_bundle=isolated/'invalid-signature.json';bad_cp=isolated/'invalid-signature-checkpoint.json'
        bad_bundle.write_bytes(canonical(bad));bad_cp.write_bytes(canonical(bad['checkpoint']))
        process=subprocess.run([sys.executable,'-m','mandate_verify','--bundle',str(bad_bundle),'--trust',str(trust),'--checkpoint',str(bad_cp),'--json','--strict'],cwd=isolated,env=env,capture_output=True,text=True)
        result=json.loads(process.stdout);assert process.returncode==2 and result['verdict']=='INVALID_SIGNATURE'
        reports.append({'case':'invalid checkpoint signature','exit_code':2,'result':result})
        process=subprocess.run([sys.executable,'-m','mandate_verify','--bundle',str(original/'bundle.json'),'--trust',str(trust),'--json','--strict'],cwd=isolated,env=env,capture_output=True,text=True)
        result=json.loads(process.stdout);assert process.returncode==3 and result['verdict']=='INCONCLUSIVE'
        reports.append({'case':'embedded checkpoint without separately retained checkpoint','exit_code':3,'result':result})
        legacy=Path('results/m3/flagship-pair.json').resolve()
        process=subprocess.run([sys.executable,'-m','mandate_verify','--bundle',str(legacy),'--trust',str(trust),'--json'],cwd=isolated,env=env,capture_output=True,text=True)
        result=json.loads(process.stdout);assert process.returncode==3 and result['verdict']=='INCOMPLETE_EVIDENCE'
        reports.append({'case':'unchanged legacy M3 race','exit_code':3,'result':result})
        # Repeated verification deterministic in conclusions, excluding measured timing.
        bundle=loads((OUT/'flagship/bundle.json').read_bytes());root=loads((OUT/'flagship/trust.json').read_bytes());checkpoint=loads((OUT/'flagship/checkpoint.json').read_bytes())
        a=verify(bundle,root,checkpoint);b=verify(bundle,root,checkpoint)
        assert {k:v for k,v in a.items() if not k.endswith('seconds')}=={k:v for k,v in b.items() if not k.endswith('seconds')}
    report={'fresh_process_cases':len(reports),'passed':len(reports),'failed':0,'runtime_seconds':time.perf_counter()-start,
            'imports':audit_imports(),'blocked_import_prefixes':['mandate_os','reference_finance','m3_support'],'cases':reports}
    (OUT/'fresh-process-results.json').write_text(json.dumps(report,indent=2));print('fresh-process acceptance passed',len(reports),flush=True)


def crash_exports():
    reports=[]
    with tempfile.TemporaryDirectory() as directory:
        for stage in ['F05','F07']:
            path=Path(directory)/(stage+'.sqlite');owner,e,public=setup(path)
            if stage=='F05':e.propose(intent(),'KEY')
            child=subprocess.run([sys.executable,'campaign_m3.py','--crash-worker',str(path),public,stage],capture_output=True,text=True,timeout=20)
            assert child.returncode==73
            b,t,c,k=export_case(path,public,OUT/'crash-native'/stage/'before-retry');before=verify(b,t,c);assert before['verdict']=='VERIFIED',before
            restarted=executor(path,public);restarted.recover();r=restarted.submit(intent(),'KEY')
            assert r['status']=='COMMITTED'
            for _ in range(3):assert restarted.submit(intent(),'KEY')==r
            b,t,c,k=export_case(path,public,OUT/'crash-native'/stage/'after-retry');after=verify(b,t,c)
            assert after['verdict']=='VERIFIED' and after['fills']==1
            reports.append({'stage':stage,'before':before,'after':after,'child_exit_code':73})
    (OUT/'crash-native-results.json').write_text(json.dumps(reports,indent=2));print('native crash exports verified',flush=True)


def benchmarks():
    import statistics
    from campaign_m3 import peak_memory
    reports=[]
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/'larger.sqlite';owner,e,public=setup(path,updates={'max_concentration':'1','minimum_cash_usd':'0'})
        for n in range(100):assert e.submit(intent(f'LARGE-{n}',quantity=1),'K'+str(n))['status']=='COMMITTED'
        b,t,c,k=export_case(path,public,OUT/'larger-bundle');v=verify(b,t,c);assert v['verdict']=='VERIFIED' and v['fills']==100
    for name in ['flagship','larger-bundle']:
        folder=OUT/name;raw=(folder/'bundle.json').read_bytes();start=time.perf_counter();bundle=loads(raw);parse_seconds=time.perf_counter()-start
        root=loads((folder/'trust.json').read_bytes());checkpoint=loads((folder/'checkpoint.json').read_bytes());timings=[];last=None
        for _ in range(10 if name=='larger-bundle' else 100):
            tick=time.perf_counter();last=verify(bundle,root,checkpoint);timings.append(time.perf_counter()-tick);assert last['verdict']=='VERIFIED'
        reports.append({'bundle':name,'bytes':len(raw),'records':len(bundle['records']),'decisions':last['decisions'],'fills':last['fills'],
                        'parse_seconds':parse_seconds,'runs':len(timings),'p50_seconds':statistics.median(timings),'p95_seconds':sorted(timings)[int(.95*len(timings))],
                        'max_seconds':max(timings),'chain_seconds_last':last['chain_seconds'],'financial_replay_seconds_last':last['replay_seconds']})
    (OUT/'benchmark-results.json').write_text(json.dumps({'workloads':reports,'acceptance_process_peak_bytes':peak_memory(),
        'methodology':'bounded warm verification on 4-decision flagship and 300-decision/100-fill larger bundle; process peak includes acceptance imports, separate fresh verifier peak measured by profiler'},indent=2));print('benchmarks complete',flush=True)


if __name__=='__main__':fresh_processes();crash_exports();benchmarks()
