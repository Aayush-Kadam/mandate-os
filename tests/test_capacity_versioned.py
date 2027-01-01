"""Native simulated capacity regression and versioned signed replay (M2/M3/M5)."""
import unittest
import tempfile
from pathlib import Path
from dataclasses import replace
from decimal import Decimal as D
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from evidence_format import loads
from mandate_os.fixtures import million,draft_v2
from mandate_os.transactions import TransactionExecutor
from mandate_os.risk import evaluate_risk,RiskDecision,RiskLimit
from mandate_os.schema import Mandate
from mandate_verify.engine import verify
from m3_support import setup,intent,NOW,executor
from m5_support import export_case
from test_m5 import resign

def capacity_state(n,current=False):
    state,_=million()
    ids=[f'HIST-{i:03d}' for i in range(n-int(current))]
    if current:ids.append('MND-002')
    return replace(state,spent=tuple((mid,D('1')) for mid in ids))

class CapacityVersioned(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name)
    def model(self,n,current=False):
        path=self.dir/'test.sqlite'
        owner,e,public=setup(path,state=capacity_state(n,current))
        return path,owner,e,public
    def signed(self,path,public):
        b,t,c,k=export_case(path,public,self.dir/'bundle')
        self.assertEqual(verify(b,t,c)['verdict'],'VERIFIED')
        return b,t,c,k
    def versions(self,b):
        return [r['body']['schema_version'] for r in b['records'] if r['body']['kind']=='DECISION']
    def test_full_capacity_legacy_semantics_distinct(self):
        s=capacity_state(100);_,snap=million();m=Mandate.parse(draft_v2())
        order=intent(quantity=1).risk_order()
        v1=evaluate_risk(m,'AGENT',s,snap,order,RiskLimit(),lambda:NOW,rules_version=1)
        v2=evaluate_risk(m,'AGENT',s,snap,order,RiskLimit(),lambda:NOW)
        self.assertEqual(v1.decision,RiskDecision.ALLOW)
        self.assertEqual(len(v1.projected.spent),101)
        self.assertEqual(v2.decision,RiskDecision.DENY)
        self.assertEqual(v2.reasons,('MODEL_CAPACITY',))
        for version in (False,True,0,3,'2'):
            self.assertEqual(evaluate_risk(m,'AGENT',s,snap,order,RiskLimit(),lambda:NOW,rules_version=version).decision,RiskDecision.INVALID_INPUT)
    def test_native_denial_signed_and_idempotent(self):
        path,owner,e,pub=self.model(100);i=intent(quantity=1);before=e.inspect()['state']
        out=e.submit(i,'KEY')
        self.assertEqual((out['status'],out['reason']),('DENIED','MODEL_CAPACITY'))
        self.assertEqual(e.submit(i,'KEY'),out)
        info=e.inspect();self.assertEqual(info['state'],before)
        self.assertFalse(info['reservations'])
        self.assertFalse([x for x in info['events'] if x['kind']=='FILL'])
        b,_,_,_=self.signed(path,pub);self.assertEqual(self.versions(b),[2])
    def test_existing_id_at_capacity_native_fill(self):
        path,owner,e,pub=self.model(100,current=True);i=intent(quantity=1)
        out=e.submit(i,'KEY')
        self.assertEqual(out['status'],'COMMITTED')
        self.assertEqual(len(e.inspect()['state'].spent),100)
        self.assertEqual(e.submit(i,'KEY'),out)
        self.assertEqual(len([x for x in e.inspect()['events'] if x['kind']=='FILL']),1)
        b,_,_,_=self.signed(path,pub);self.assertEqual(self.versions(b),[2,2,2])
    def test_concurrent_unique_pending_buy_slots(self):
        path,owner,e,pub=self.model(99)
        m=draft_v2();m.update(mandate_id='MND-B',agent_id='AGENT-B')
        owner.approve(m,lambda text,d:'APPROVE '+d)
        b=TransactionExecutor(path,e.reader,'OWNER','AGENT-B','PORT')
        orders=[intent('A',quantity=1),intent('B',agent_id='AGENT-B',mandate_id='MND-B',quantity=1)]
        barrier=Barrier(2)
        def propose(k):
            barrier.wait();return [e,b][k].propose(orders[k],str(k))
        with ThreadPoolExecutor(max_workers=2) as pool:r=list(pool.map(propose,(0,1)))
        self.assertEqual(sorted(x['status'] for x in r),['DENIED','RESERVED'])
        win=next(k for k,x in enumerate(r) if x['status']=='RESERVED')
        self.assertEqual(r[1-win]['reason'],'MODEL_CAPACITY')
        self.assertEqual(len(e.inspect()['reservations']),1)
        out=[e,b][win].execute(orders[win],str(win),r[win]['binding'])
        self.assertEqual(out['status'],'COMMITTED')
        self.assertEqual(len(e.inspect()['state'].spent),100)
        self.assertFalse(e.inspect()['reservations'])
        self.signed(path,pub)
    def test_slot_release_after_cancellation(self):
        path,owner,e,pub=self.model(99)
        m=draft_v2();m.update(mandate_id='MND-B',agent_id='AGENT-B')
        owner.approve(m,lambda text,d:'APPROVE '+d)
        b=TransactionExecutor(path,e.reader,'OWNER','AGENT-B','PORT')
        x=intent('A',quantity=1);y=intent('B',agent_id='AGENT-B',mandate_id='MND-B',quantity=1)
        self.assertEqual(e.propose(x,'A')['status'],'RESERVED')
        self.assertEqual(b.propose(y,'B')['reason'],'MODEL_CAPACITY')
        self.assertEqual(e.cancel(x,'A')['status'],'CANCELLED')
        y2=intent('B2',agent_id='AGENT-B',mandate_id='MND-B',quantity=1)
        self.assertEqual(b.submit(y2,'B2')['status'],'COMMITTED')
        self.assertEqual(len(e.inspect()['state'].spent),100);self.signed(path,pub)
    def test_rollback_retry_at_capacity_boundary(self):
        path,owner,e,pub=self.model(99);i=intent(quantity=1)
        r=e.propose(i,'KEY');self.assertEqual(r['status'],'RESERVED')
        before=e.inspect()['state']
        def fault(stage):
            if stage=='F05':raise ValueError('injected synthetic transaction fault')
        e.fault=fault;self.assertEqual(e.execute(i,'KEY',r['binding'])['status'],'ERROR')
        self.assertEqual(e.inspect()['state'],before)
        self.assertFalse([x for x in e.inspect()['events'] if x['kind']=='FILL'])
        e.fault=None;self.assertEqual(e.execute(i,'KEY',r['binding'])['status'],'COMMITTED')
        self.assertEqual(len(e.inspect()['state'].spent),100)
        self.assertEqual(len([x for x in e.inspect()['events'] if x['kind']=='FILL']),1)
        b,_,_,_=self.signed(path,pub);self.assertEqual(self.versions(b),[2,2,2])
    def test_signed_rule_version_downgrade_and_invalid_versions(self):
        path,owner,e,pub=self.model(99);e.submit(intent(quantity=1),'KEY')
        b,t,c,k=self.signed(path,pub)
        candidates=[r for r in b['records'] if r['body']['kind']=='DECISION']
        self.assertEqual(len(candidates),3)
        for v in (1,3,True,'2'):
            m=deepcopy(b)
            ds=[r for r in m['records'] if r['body']['kind']=='DECISION']
            ds[-1]['body']['schema_version']=v
            self.assertEqual(verify(m,t,resign(m,k))['verdict'],'UNSUPPORTED_FORMAT')
        m=deepcopy(b);next(r for r in m['records'] if r['body']['kind']=='EVENT')['body']['schema_version']=2
        self.assertEqual(verify(m,t,resign(m,k))['verdict'],'UNSUPPORTED_FORMAT')
    def test_immutable_historical_signed_fixtures(self):
        for path in [Path('fixtures/release-history/m5/cases/CASE-0999'),Path('fixtures/release-history/m5/flagship')]:
            with self.subTest(path=path):
                args=[loads((path/n).read_bytes()) for n in ('bundle.json','trust.json','checkpoint.json')]
                self.assertTrue(all(r['body']['schema_version']==1 for r in args[0]['records']))
                self.assertEqual(verify(*args)['verdict'],'VERIFIED')
