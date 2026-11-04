import copy
from contextlib import closing
import json
import sqlite3
import tempfile
import threading
import unittest
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from m3_support import setup,executor,intent,NOW
from mandate_os.transactions import *
from mandate_os.fixtures import million


class M3Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'m3.sqlite';self.now=NOW
        self.owner,self.e,self.public=setup(self.path,clock=lambda:self.now)
        self.i=intent()
    def state(self):return self.e.inspect()['state']
    def fills(self):return [x for x in self.e.inspect()['events'] if x['kind']=='FILL']
    def test_buy_atomic(self):
        r=self.e.submit(self.i,'KEY');self.assertEqual(r['status'],'COMMITTED')
        self.assertEqual(self.state().cash.total,92000);self.assertEqual(len(self.fills()),1);self.assertFalse(self.e.inspect()['reservations'])
    def test_sell_atomic(self):
        r=self.e.submit(replace(self.i,side='SELL'),'KEY');self.assertEqual(r['status'],'COMMITTED')
        self.assertEqual(self.state().cash.total,108000);self.assertEqual(next(p.quantity for p in self.state().positions if p.instrument_id=='COMPANY-A'),320)
    def test_no_proposal_execution(self):self.assertEqual(self.e.execute(self.i,'KEY','fake')['reason'],'TRANSACTION_UNKNOWN')
    def test_duplicate_submit(self):
        r=self.e.submit(self.i,'KEY');self.assertEqual(self.e.submit(self.i,'KEY'),r);self.assertEqual(len(self.fills()),1)
    def test_restart_retry(self):
        r=self.e.submit(self.i,'KEY');e=executor(self.path,self.public)
        self.assertEqual(e.submit(self.i,'KEY'),r);self.assertEqual(self.state().cash.total,92000)
    def test_altered_idempotency_key(self):
        self.e.submit(self.i,'KEY');self.assertEqual(self.e.submit(self.i,'OTHER')['status'],'CONFLICT');self.assertEqual(len(self.fills()),1)
    def test_bad_binding(self):
        self.e.propose(self.i,'KEY');self.assertEqual(self.e.execute(self.i,'KEY','bad')['reason'],'AUTHORIZATION_BINDING');self.assertEqual(self.state().cash.total,100000)
    def test_bindings_cannot_transfer(self):
        a=self.e.propose(replace(self.i,quantity=1),'K1');j=intent('SECOND',quantity=1)
        self.e.propose(j,'K2');self.assertEqual(self.e.execute(j,'K2',a['binding'])['status'],'CONFLICT')
    def test_authorization_id_unique(self):
        self.e.submit(self.i,'KEY');j=replace(self.i,intent_id='OTHER')
        self.assertEqual(self.e.submit(j,'OTHER')['status'],'CONFLICT')
    def test_denied_no_cash_change(self):
        before=self.state();r=self.e.submit(replace(self.i,quantity=250),'KEY')
        self.assertEqual(r['reason'],'RISK_ISSUER_CONCENTRATION');self.assertEqual(self.state(),before);self.assertFalse(self.fills())
    def test_denied_retry(self):
        i=replace(self.i,quantity=250);r=self.e.submit(i,'KEY');self.assertEqual(self.e.submit(i,'KEY'),r)
    def test_order_expired(self):
        self.assertEqual(self.e.submit(replace(self.i,expires_at=stamp(NOW)),'KEY')['status'],'EXPIRED');self.assertFalse(self.fills())
    def test_cancel_releases_only_reservation(self):
        self.e.propose(self.i,'KEY');s=self.state();r=self.e.cancel(self.i,'KEY')
        self.assertEqual(r['status'],'CANCELLED');self.assertEqual(self.state().cash,s.cash);self.assertEqual(self.state().positions,s.positions)
        self.assertFalse(self.e.inspect()['reservations']);self.assertEqual(self.e.submit(self.i,'KEY'),r)
    def test_expire_abandoned_reservation(self):
        self.e.propose(self.i,'KEY');self.now=NOW+timedelta(seconds=31)
        self.assertEqual(self.e.recover()['released'],1);self.assertFalse(self.e.inspect()['reservations']);self.assertEqual(self.state().cash.total,100000)
    def test_reservations_count_issuer(self):
        self.assertEqual(self.e.propose(self.i,'KEY')['status'],'RESERVED')
        self.assertEqual(self.e.propose(intent('SECOND'),'K2')['status'],'DENIED')
    def test_reserved_after_restart(self):
        r=self.e.propose(self.i,'KEY');e=executor(self.path,self.public)
        self.assertEqual(e.execute(self.i,'KEY',r['binding'])['status'],'COMMITTED')
    def test_revoke_before_proposal(self):
        self.owner.revoke('MND-002',1);self.assertEqual(self.e.submit(self.i,'KEY')['reason'],'MANDATE_REVOKED')
    def test_revoke_before_execute(self):
        r=self.e.propose(self.i,'KEY');self.owner.revoke('MND-002',1)
        self.assertEqual(self.e.execute(self.i,'KEY',r['binding'])['reason'],'MANDATE_REVOKED');self.assertFalse(self.fills())
    def test_expire_mandate_before_execute(self):
        r=self.e.propose(self.i,'KEY');self.now=self.owner.clock()+timedelta(days=28)
        self.assertIn(self.e.execute(self.i,'KEY',r['binding'])['status'],['EXPIRED','CANCELLED']);self.assertFalse(self.fills())
    def test_supersede_before_execute(self):
        from mandate_os.fixtures import draft_v2
        r=self.e.propose(self.i,'KEY');p=draft_v2();p['version']=2;self.owner.approve(p,lambda t,d:'APPROVE '+d)
        self.assertEqual(self.e.execute(self.i,'KEY',r['binding'])['reason'],'MANDATE_SUPERSEDED');self.assertFalse(self.fills())
    def test_market_changed_before_execution(self):
        r=self.e.propose(self.i,'KEY');snap=self.e.inspect()['market']
        snap=replace(snap,snapshot_id='CHANGED',prices=tuple(replace(p,price=D(200)) if p.instrument_id=='COMPANY-A' else p for p in snap.prices))
        update_market(self.path,'PORT',snap)
        self.assertEqual(self.e.execute(self.i,'KEY',r['binding'])['status'],'FAILED');self.assertFalse(self.fills())
    def test_explicit_price_bound(self):
        self.assertEqual(self.e.propose(replace(self.i,maximum_price='99'),'KEY')['reason'],'EXECUTION_PRICE_BOUND')
    def test_stale_quote_before_execution(self):
        r=self.e.propose(self.i,'KEY');self.now+=timedelta(seconds=301)
        self.assertEqual(self.e.execute(self.i,'KEY',r['binding'])['status'],'EXPIRED');self.assertFalse(self.fills())
    def test_state_revalidation_after_prior_evaluation(self):
        # First pure M2 evaluation would allow either. Persisted first fill consumes headroom.
        self.e.submit(intent('FIRST'),'K1')
        self.assertEqual(self.e.submit(self.i,'KEY')['status'],'DENIED');self.assertEqual(len(self.fills()),1)
    def test_failure_during_financial_write(self):
        self.e.propose(self.i,'KEY')
        with closing(sqlite3.connect(self.path)) as c:c.execute("CREATE TRIGGER fail_write BEFORE UPDATE OF fees_total ON financial_portfolios BEGIN SELECT RAISE(ABORT,'injected'); END")
        r=self.e.submit(self.i,'KEY');self.assertEqual(r['status'],'ERROR');self.assertEqual(self.state().cash.total,100000);self.assertFalse(self.fills())
    def test_failure_during_audit_write(self):
        self.e.propose(self.i,'KEY')
        with closing(sqlite3.connect(self.path)) as c:c.execute("CREATE TRIGGER fail_fill BEFORE INSERT ON transaction_events WHEN NEW.kind='FILL' BEGIN SELECT RAISE(ABORT,'injected'); END")
        self.assertEqual(self.e.submit(self.i,'KEY')['status'],'ERROR');self.assertEqual(self.state().cash.total,100000);self.assertFalse(self.fills())
    def test_expiration_at_final_check_rolls_back(self):
        def fault(stage):
            if stage=='F06':self.now=NOW+timedelta(days=28)
        self.e.fault=fault
        self.assertEqual(self.e.submit(self.i,'KEY')['status'],'ERROR');self.assertFalse(self.fills());self.assertEqual(self.state().cash.total,100000)
        self.e.fault=None;self.e.recover();self.assertFalse(self.e.inspect()['reservations'])
    def test_busy_database_fails_closed(self):
        e=executor(self.path,self.public,timeout=.01)
        c=sqlite3.connect(self.path);c.execute('BEGIN IMMEDIATE')
        try:self.assertEqual(e.submit(self.i,'KEY')['status'],'RETRY')
        finally:c.rollback();c.close()
        self.assertEqual(self.state().cash.total,100000)
    def test_invalid_transition_database_guard(self):
        self.e.propose(self.i,'KEY')
        with closing(sqlite3.connect(self.path)) as c:
            with self.assertRaises(sqlite3.DatabaseError):c.execute("UPDATE transactions SET status='COMMITTED'")
    def test_terminal_transition_database_guard(self):
        self.e.submit(self.i,'KEY')
        with closing(sqlite3.connect(self.path)) as c:
            with self.assertRaises(sqlite3.DatabaseError):c.execute("UPDATE transactions SET status='EXECUTING'")
    def test_immutable_intent_database_guard(self):
        self.e.propose(self.i,'KEY')
        with closing(sqlite3.connect(self.path)) as c:
            with self.assertRaises(sqlite3.DatabaseError):c.execute("UPDATE transactions SET payload='{}'")
    def test_malformed_payload(self):
        p=asdict(self.i);p['skip_authority']=True
        with self.assertRaises(ValueError):ExecutableIntent.from_payload(p)
    def test_forged_digest_not_accepted(self):
        self.assertEqual(self.e.submit({'digest':'forged'},'KEY')['status'],'INVALID_INPUT')
    def test_splitting_cumulative_budget(self):
        from mandate_os.fixtures import draft_v2
        p=draft_v2();p.update(version=2,max_cumulative_usd='9000')
        self.owner.approve(p,lambda t,d:'APPROVE '+d)
        for n in range(9):self.assertEqual(self.e.submit(intent(str(n),mandate_version=2,quantity=10),'K'+str(n))['status'],'COMMITTED')
        self.assertEqual(self.e.submit(intent('TENTH',mandate_version=2,quantity=10),'K10')['reason'],'CUMULATIVE_LIMIT')
    def test_fee_and_slippage_atomic(self):
        other=Path(self.temp.name)/'fees.sqlite'
        _,e,_=setup(other,policy=RiskLimit(fixed_fee=D('.25'),slippage=D('.01')))
        r=e.submit(self.i,'KEY');self.assertEqual(r['status'],'COMMITTED');s=e.inspect()
        self.assertEqual(s['state'].cash.total,D('91919.75'));self.assertEqual(s['fees_total'],D('.25'))
    def test_multiple_threads_headroom(self):
        from concurrent.futures import ThreadPoolExecutor
        barrier=threading.Barrier(2)
        def worker(n):
            barrier.wait();return executor(self.path,self.public).submit(intent(str(n)),'K'+str(n))
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(worker,range(2)))
        self.assertEqual(sum(x['status']=='COMMITTED' for x in results),1);self.assertEqual(self.state().cash.total,92000)
    def test_quote_ages_during_final_commit(self):
        other=Path(self.temp.name)/'aging.sqlite'
        _,e,_=setup(other,policy=RiskLimit(max_quote_age_seconds=1),clock=lambda:self.now)
        def fault(stage):
            if stage=='F06':self.now=NOW+timedelta(seconds=2)
        e.fault=fault
        self.assertEqual(e.submit(self.i,'KEY')['status'],'ERROR')
        info=e.inspect();self.assertEqual(info['state'].cash.total,100000)
        self.assertFalse([x for x in info['events'] if x['kind']=='FILL'])
    def test_execution_wins_queued_revocation(self):
        from concurrent.futures import ThreadPoolExecutor
        reached=threading.Event();release=threading.Event();revoking=threading.Event()
        def fault(stage):
            if stage=='F06':reached.set();self.assertTrue(release.wait(5))
        self.e.fault=fault
        def revoke():revoking.set();self.owner.revoke('MND-002',1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            fill=pool.submit(self.e.submit,self.i,'KEY');self.assertTrue(reached.wait(5))
            revocation=pool.submit(revoke);self.assertTrue(revoking.wait(5));release.set()
            self.assertEqual(fill.result()['status'],'COMMITTED');revocation.result()
        events=self.e.inspect()['events']
        self.assertLess(next(x['sequence'] for x in events if x['kind']=='FILL'),next(x['sequence'] for x in events if x['kind']=='MANDATE_REVOKED'))
    def test_recovery_does_not_cancel_another_agents_reservation(self):
        from mandate_os.fixtures import draft_v2
        p=draft_v2();p.update(mandate_id='MND-B',agent_id='AGENT-B');self.owner.approve(p,lambda t,d:'APPROVE '+d)
        b=TransactionExecutor(self.path,self.e.reader,'OWNER','AGENT-B','PORT')
        other=intent('OTHER',agent_id='AGENT-B',mandate_id='MND-B',quantity=1)
        self.assertEqual(b.propose(other,'OTHER')['status'],'RESERVED')
        self.assertEqual(self.e.propose(replace(self.i,quantity=1),'KEY')['status'],'RESERVED')
        self.assertEqual(len(self.e.inspect()['reservations']),2)


for terminal in ['DENIED','CANCELLED','EXPIRED']:
    def test(self,terminal=terminal):
        if terminal=='DENIED':self.e.propose(replace(self.i,quantity=250),'KEY')
        elif terminal=='EXPIRED':self.e.propose(replace(self.i,expires_at=stamp(NOW)),'KEY')
        else:self.e.propose(self.i,'KEY');self.e.cancel(self.i,'KEY')
        with closing(sqlite3.connect(self.path)) as c:
            with self.assertRaises(sqlite3.DatabaseError):c.execute("UPDATE transactions SET status='EXECUTING'")
        self.assertFalse(self.fills())
    setattr(M3Tests,'test_terminal_guard_'+terminal,test)


SUBSTITUTIONS={'instrument_id':'COMPANY-A-ALT','issuer_id':'ISSUER-01','quantity':81,'side':'SELL',
               'portfolio_id':'OTHER','agent_id':'OTHER','venue':'OTHER','maximum_price':'102','minimum_price':'98',
               'mandate_version':2,'expires_at':'2026-11-04T12:03:00Z','authorization_id':'OTHER'}
for field,value in SUBSTITUTIONS.items():
    def test(self,field=field,value=value):
        r=self.e.propose(self.i,'KEY');changed=replace(self.i,**{field:value})
        result=self.e.execute(changed,'KEY',r['binding'])
        self.assertIn(result['status'],['CONFLICT','INVALID_INPUT']);self.assertFalse(self.fills())
    setattr(M3Tests,'test_substitution_'+field,test)
