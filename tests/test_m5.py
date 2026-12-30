from contextlib import closing
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from evidence_format import canonical,loads,wire,digest,record_hash
from mandate_os.authority import new_owner_key
from mandate_os.fixtures import draft_v2,million
from mandate_os.risk import RiskLimit
from mandate_os.transactions import update_market
from mandate_verify.engine import verify
from m3_support import setup,intent,NOW,executor
from m5_support import export_case


def resign(bundle,key):
    previous='0'*64
    for n,r in enumerate(bundle['records'],1):
        r['body']['sequence']=n;r['previous_hash']=previous;r['hash']=record_hash(r['body'],previous);previous=r['hash']
    cp=deepcopy(bundle['checkpoint']);cp['body']['sequence']=len(bundle['records']);cp['body']['head_hash']=previous
    cp['signature']=key.sign(b'MANDATE-OS-CHECKPOINT-v1\x00'+canonical(cp['body'])).hex();bundle['checkpoint']=cp
    return cp


class M5Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'audit.sqlite'
        self.now=NOW;self.owner,self.e,self.public=setup(self.path,clock=lambda:self.now)
    def exported(self):return export_case(self.path,self.public,Path(self.tmp.name)/'bundle')
    def check(self):
        b,t,c,k=self.exported();r=verify(b,t,c);self.assertEqual(r['verdict'],'VERIFIED',r);return b,t,c,k
    def test_blocked_and_permitted(self):
        self.e.submit(intent('BLOCK',quantity=250),'BLOCK');self.e.submit(intent('BUY'),'BUY');self.check()
    def test_sale(self):self.e.submit(intent(side='SELL'),'KEY');self.check()
    def test_revoked_rejection(self):self.owner.revoke('MND-002',1);self.e.submit(intent(),'KEY');self.check()
    def test_expired_rejection(self):self.now=NOW+timedelta(days=28);self.e.submit(intent(),'KEY');self.check()
    def test_supersession_historical_fill(self):
        self.e.submit(intent('OLD',quantity=10),'OLD');p=draft_v2();p['version']=2;self.owner.approve(p,lambda t,d:'APPROVE '+d)
        self.e.submit(intent('REUSE',quantity=10),'REUSE');self.e.submit(intent('NEW',quantity=10,mandate_version=2),'NEW');self.check()
    def test_pending_reservation(self):self.e.propose(intent(),'KEY');self.check()
    def test_cancel(self):self.e.propose(intent(),'KEY');self.e.cancel(intent(),'KEY');self.check()
    def test_recovery(self):self.e.propose(intent(),'KEY');self.now+=timedelta(seconds=31);self.e.recover();self.check()
    def test_duplicate_receipt(self):self.e.submit(intent(),'KEY');self.e.submit(intent(),'KEY');self.check()
    def test_conflict(self):self.e.submit(intent(),'KEY');self.e.submit(intent(quantity=81),'KEY');self.check()
    def test_invalid_raw(self):self.e.submit({'digest':'forged'},'KEY');self.check()
    def test_market_changes(self):
        r=self.e.propose(intent(),'KEY');snap=self.e.inspect()['market']
        update_market(self.path,'PORT',replace(snap,snapshot_id='NEW',prices=tuple(replace(p,price=D(200)) if p.instrument_id=='COMPANY-A' else p for p in snap.prices)))
        self.e.execute(intent(),'KEY',r['binding']);self.check()
    def test_fees_slippage(self):
        path=Path(self.tmp.name)/'fee.sqlite';_,e,pub=setup(path,policy=RiskLimit(fixed_fee=D('.25'),slippage=D('.01')))
        e.submit(intent(),'KEY');b,t,c,k=export_case(path,pub,Path(self.tmp.name)/'fee-export');self.assertEqual(verify(b,t,c)['verdict'],'VERIFIED')
    def test_no_self_trust(self):
        b,t,c,k=self.check();self.assertEqual(verify(b,{'owners':{},'audit_keys':{},'registry':t['registry']},c)['verdict'],'INVALID_CHECKPOINT')
    def test_no_checkpoint(self):
        b,t,c,k=self.check();self.assertEqual(verify(b,t)['verdict'],'INCONCLUSIVE')
    def test_unknown_owner(self):
        b,t,c,k=self.check();t['owners']={};self.assertEqual(verify(b,t,c)['verdict'],'INVALID_SIGNATURE')
    def test_modified_signature(self):
        b,t,c,k=self.check();c=deepcopy(c);c['signature']='00'*64;self.assertNotEqual(verify(b,t,c)['verdict'],'VERIFIED')
    def test_truncation(self):
        b,t,c,k=self.check();b['records'].pop();self.assertEqual(verify(b,t,c)['verdict'],'INCOMPLETE_EVIDENCE')
    def test_financial_lie_even_reanchored(self):
        self.e.submit(intent(),'KEY');b,t,c,k=self.check()
        next(r for r in b['records'] if r['body']['kind']=='DECISION')['body']['data']['calculations']['fees']='1'
        c=resign(b,k);self.assertEqual(verify(b,t,c)['verdict'],'FINANCIAL_MISMATCH')
    def test_cash_lie_even_reanchored(self):
        self.e.submit(intent(),'KEY');b,t,c,k=self.check();b['records'][-1]['body']['data']['state']['cash']['total']='1'
        c=resign(b,k);self.assertEqual(verify(b,t,c)['verdict'],'STATE_MISMATCH')
    def test_missing_event_even_reanchored(self):
        self.e.submit(intent(),'KEY');b,t,c,k=self.check();b['records']=[r for r in b['records'] if not(r['body']['kind']=='EVENT' and r['body']['data']['event_kind']=='FILL')]
        c=resign(b,k);self.assertNotEqual(verify(b,t,c)['verdict'],'VERIFIED')
    def test_duplicate_snapshot_position_rejected_even_reanchored(self):
        self.e.submit(intent(),'KEY');b,t,c,k=self.check()
        rows=b['records'][-1]['body']['data']['state']['positions']
        fake=deepcopy(rows[0]);fake['quantity']+=777;rows.insert(0,fake)
        self.assertEqual(verify(b,t,resign(b,k))['verdict'],'STATE_MISMATCH')
    def test_duplicate_snapshot_spending_rejected_even_reanchored(self):
        self.e.submit(intent(),'KEY');b,t,c,k=self.check()
        rows=b['records'][-1]['body']['data']['state']['spent']
        fake=deepcopy(rows[0]);fake[1]='9999999';rows.insert(0,fake)
        self.assertEqual(verify(b,t,resign(b,k))['verdict'],'STATE_MISMATCH')
    def test_duplicate_snapshot_transaction_rejected_even_reanchored(self):
        self.e.submit(intent(),'KEY');b,t,c,k=self.check()
        rows=b['records'][-1]['body']['data']['transactions']
        fake=deepcopy(rows[0]);fake['status']='FABRICATED';rows.insert(0,fake)
        self.assertEqual(verify(b,t,resign(b,k))['verdict'],'TRANSACTION_MISMATCH')
    def test_duplicate_snapshot_reservation_rejected_even_reanchored(self):
        self.e.propose(intent(),'KEY');b,t,c,k=self.check()
        rows=b['records'][-1]['body']['data']['reservations'];rows.insert(0,deepcopy(rows[0]))
        self.assertEqual(verify(b,t,resign(b,k))['verdict'],'STATE_MISMATCH')
    def _assert_duplicate_projected_field_rejected(self,field):
        self.e.submit(intent(),'KEY');b,t,c,k=self.check()
        rows=next(r['body']['data']['projected'][field] for r in reversed(b['records']) if r['body']['kind']=='DECISION' and r['body']['data']['projected'] and r['body']['data']['projected'][field])
        fake=deepcopy(rows[0]);fake[1]=9999999 if field=='quantities' else '9999999';rows.insert(0,fake)
        self.assertEqual(verify(b,t,resign(b,k))['verdict'],'FINANCIAL_MISMATCH')
    def test_duplicate_projected_quantities_rejected(self):
        self._assert_duplicate_projected_field_rejected('quantities')
    def test_duplicate_projected_spent_rejected(self):
        self._assert_duplicate_projected_field_rejected('spent')
    def test_duplicate_projected_issuer_values_rejected(self):
        self._assert_duplicate_projected_field_rejected('issuer_values')
    def test_duplicate_projected_issuer_bounds_rejected(self):
        self._assert_duplicate_projected_field_rejected('issuer_bounds')
    def test_duplicate_marked_positions_rejected_even_reanchored(self):
        self.e.submit(intent(),'KEY');b,t,c,k=self.check()
        rows=next(r['body']['data']['calculations']['marked_positions'] for r in b['records'] if r['body']['kind']=='DECISION' and len(r['body']['data']['calculations'].get('marked_positions',[]))>=2)
        rows[1]=deepcopy(rows[0])
        self.assertEqual(verify(b,t,resign(b,k))['verdict'],'FINANCIAL_MISMATCH')
    def test_duplicate_bootstrap_spending_rejected(self):
        b,t,c,k=self.check()
        bootstrap=next(r['body']['data']['state'] for r in b['records'] if r['body']['kind']=='BOOTSTRAP')
        bootstrap['spent']=[['MND-002','9999999'],['MND-002','0']]
        b['records'][-1]['body']['data']['state']['spent']=[['MND-002','0']]
        self.assertEqual(verify(b,t,resign(b,k))['verdict'],'STATE_MISMATCH')
    def test_duplicate_market_quote_rejected(self):
        snap=self.e.inspect()['market']
        update_market(self.path,'PORT',replace(snap,snapshot_id='NEW'));b,t,c,k=self.check()
        market=next(r['body']['data']['snapshot'] for r in b['records'] if r['body']['kind']=='MARKET')
        duplicate=deepcopy(market['prices'][0]);duplicate['price']='9999999'
        market['prices'].insert(0,duplicate)
        b['records'][-1]['body']['data']['market']['prices']=deepcopy(market['prices'])
        self.assertEqual(verify(b,t,resign(b,k))['verdict'],'STATE_MISMATCH')
    def test_fabricated_persisted_pending_rejected(self):
        self.e.propose(intent(),'KEY');b,t,c,k=self.check()
        snapshot=b['records'][-1]['body']['data']
        self.assertEqual(snapshot['state']['pending'],[])
        self.assertTrue(snapshot['reservations'])
        snapshot['state']['pending']=[{'mandate_id':'MND-002','order':{'intent_id':'FABRICATED'}}]
        self.assertEqual(verify(b,t,resign(b,k))['verdict'],'STATE_MISMATCH')
    def test_canonical_dict_order(self):self.assertEqual(canonical({'b':'1','a':None}),canonical({'a':None,'b':'1'}))
    def test_canonical_decimal_equivalence(self):self.assertEqual(canonical(wire({'cash':D('1.00')})),canonical(wire({'cash':D('1')})))
    def test_canonical_nan(self):
        with self.assertRaises(ValueError):wire(D('NaN'))
    def test_canonical_float(self):
        with self.assertRaises(ValueError):canonical({'cash':1.0})
    def test_duplicate_json_keys(self):
        with self.assertRaises(ValueError):loads('{"cash":"1","cash":"2"}')
    def test_unicode_ambiguity(self):
        with self.assertRaises(ValueError):canonical({'name':'e\u0301'})
    def test_json_float(self):
        with self.assertRaises(ValueError):loads('{"cash":1.0}')
    def test_legacy_insufficient(self):self.assertEqual(verify({'initial_nav':'1000000','final':{}},{})['verdict'],'INCOMPLETE_EVIDENCE')
    def test_no_audit_signer_on_executor(self):self.assertFalse(hasattr(self.e,'sign_checkpoint'))
    def test_equivalent_utc_instants(self):
        from mandate_verify.finance import moment
        self.assertEqual(moment('2026-11-04T12:00:00Z'),moment('2026-11-04T12:00:00+00:00'))
    def test_offset_instants(self):
        from mandate_verify.finance import moment
        self.assertEqual(moment('2026-11-04T12:00:00Z'),moment('2026-11-04T17:30:00+05:30'))
    def test_fractional_seconds(self):
        from mandate_verify.finance import moment
        self.assertLess(moment('2026-11-04T12:00:00.001Z'),moment('2026-11-04T12:00:00.002Z'))
    def test_expiration_boundary_half_open(self):
        from mandate_verify.finance import moment
        expiry=moment('2026-12-01T00:00:00Z')
        self.assertFalse(moment('2026-12-01T00:00:00+00:00')<expiry)
    def test_malformed_time(self):
        from mandate_verify.finance import moment
        for value in ['2026-11-04T12:00:00','not-a-time','2026-02-30T00:00:00Z']:
            with self.assertRaises(ValueError):moment(value)
    def test_equivalent_signed_time_change_invalidates_signature(self):
        b,t,c,k=self.check();event=next(r for r in b['records'] if r['body']['kind']=='MANDATE_EVENT')
        event['body']['data']['approval']['body']['approved_at']='2026-11-04T12:00:00+00:00'
        c=resign(b,k);self.assertEqual(verify(b,t,c)['verdict'],'INVALID_SIGNATURE')
    def test_lifecycle_before_approval(self):
        b,t,c,k=self.check();b['records'][0]['body']['time']='2026-11-04T11:00:00Z';c=resign(b,k)
        self.assertEqual(verify(b,t,c)['verdict'],'MANDATE_MISMATCH')
    def test_nonce_substitution_even_reanchored(self):
        self.e.submit(intent(),'KEY');b,t,c,k=self.check()
        next(r for r in b['records'] if r['body']['kind']=='BINDING')['body']['data']['material']['nonce']='0'*32
        c=resign(b,k);self.assertEqual(verify(b,t,c)['verdict'],'TRANSACTION_MISMATCH')
    def test_deterministic_export_of_unchanged_capture(self):
        from datetime import datetime,timezone
        from mandate_os.vault import export_bundle
        key=new_owner_key();when=datetime.now(timezone.utc)
        paths=Path(self.tmp.name)
        b,c=export_bundle(self.path,'PORT',key,paths/'b1',paths/'c1',checkpoint_clock=lambda:when)
        b2,c2=export_bundle(self.path,'PORT',key,paths/'b2',paths/'c2',checkpoint_clock=lambda:when)
        self.assertEqual(canonical(b),canonical(b2));self.assertEqual(c,c2)
    def test_audit_rotation_is_explicit_trust_configuration(self):
        import hashlib
        from mandate_os.vault import export_bundle
        b,t,c,k=self.check();new=new_owner_key();public=new.public_key().public_bytes_raw()
        b2,c2=export_bundle(self.path,'PORT',new,Path(self.tmp.name)/'newbundle',Path(self.tmp.name)/'newcheckpoint')
        self.assertEqual(verify(b2,t,c2)['verdict'],'INVALID_CHECKPOINT')
        t['audit_keys'][hashlib.sha256(public).hexdigest()]=public.hex()
        self.assertEqual(verify(b2,t,c2)['verdict'],'VERIFIED');self.assertEqual(verify(b,t,c)['verdict'],'VERIFIED')
    def test_bootstrap_scope_even_if_reanchored(self):
        b,t,c,k=self.check()
        for r in b['records']:
            if r['body']['kind'] in ('BOOTSTRAP','SNAPSHOT'):r['body']['data']['state']['portfolio']['portfolio_id']='OTHER'
        c=resign(b,k);self.assertEqual(verify(b,t,c)['verdict'],'STATE_MISMATCH')
    def test_financial_boolean_is_not_a_decimal(self):
        other=Path(self.tmp.name)/'bool.sqlite';_,e,pub=setup(other,policy=RiskLimit(fixed_fee=D(1)))
        e.submit(intent(quantity=10),'KEY');b,t,c,k=export_case(other,pub,Path(self.tmp.name)/'bool-export')
        next(r for r in b['records'] if r['body']['kind']=='DECISION')['body']['data']['calculations']['fees']=True
        c=resign(b,k);self.assertEqual(verify(b,t,c)['verdict'],'UNSUPPORTED_FORMAT')
    def test_auditor_cli_not_an_agent_signing_endpoint(self):
        import subprocess,sys
        key=Path(self.tmp.name)/'not-created.pem'
        p=subprocess.run([sys.executable,'-m','mandate_os.audit_cli','init','--key',str(key)],input='',capture_output=True,text=True)
        self.assertEqual(p.returncode,2);self.assertFalse(key.exists())
    def test_unsigned_owner_artifact_even_reanchored(self):
        b,t,c,k=self.check()
        next(r for r in b['records'] if r['body']['kind']=='MANDATE_EVENT')['body']['data']['approval'].pop('signature')
        c=resign(b,k);self.assertEqual(verify(b,t,c)['verdict'],'MANDATE_MISMATCH')
