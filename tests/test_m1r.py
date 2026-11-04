import copy
import json
import sqlite3
import tempfile
import unittest
from datetime import timedelta,datetime
from pathlib import Path
from unittest.mock import patch
from support import NOW,draft,confirm,setup
from mandate_os.schema import Mandate,InvalidMandate
from mandate_os.lifecycle import OwnerAuthority,AuthorityReader,connect,verify,key_id
from mandate_os.gateway import Gateway
from mandate_os.core import Order,Simulator
from mandate_os.authority import new_owner_key
from mandate_os.owner_cli import main,load_json,review


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'authority.sqlite';self.now=NOW
        self.owner,self.reader=setup(self.path,lambda:self.now)
        self.gateway=Gateway(self.reader,'OWNER','AGENT','PORT')

    def approve(self,**updates):
        p=draft();p.update(updates)
        return self.owner.approve(p,confirm)

    def check(self,version=1):
        return self.reader.check('MND-001',version,'OWNER','AGENT','PORT')[0]

    def trade(self,q=80,version=1):
        return self.gateway.submit(Order('BUY',q),'MND-001',version)

    def test_valid_schema(self):
        self.assertEqual(Mandate.parse(draft()).max_concentration.as_tuple().exponent,-2)

    def test_canonical_exact(self):
        p=Mandate.parse(draft()).payload()
        self.assertEqual(p['max_concentration'],'0.050000')
        self.assertEqual(Mandate.parse(p).payload(),p)

    def test_confirmation_required(self):
        with self.assertRaises(InvalidMandate): self.owner.approve(draft(),lambda t,d:'yes')
        self.assertEqual(self.check(),'MANDATE_UNKNOWN')

    def test_review_exact_payload(self):
        seen=[]
        self.owner.approve(draft(),lambda text,d:(seen.append(json.loads(text)),confirm(text,d))[1])
        self.assertEqual(seen,[Mandate.parse(draft()).payload()])

    def test_wrong_owner_approval(self):
        with self.assertRaises(InvalidMandate): self.approve(owner_id='OTHER')

    def test_unsigned_unknown(self):
        before=self.gateway.state
        self.assertEqual(self.trade()['verdict'],'DENY');self.assertIs(before,self.gateway.state)

    def test_no_legacy_execution(self):
        self.assertEqual(Simulator().submit(Order('BUY',80))['reason'],'MANDATE_REQUIRED')

    def test_no_agent_signing_capability(self):
        self.assertFalse(any(hasattr(self.reader,x) for x in ['key','approve','revoke','sign']))

    def test_before_effective(self):
        self.approve();self.now=NOW-timedelta(seconds=1)
        self.assertEqual(self.check(),'MANDATE_NOT_EFFECTIVE')

    def test_at_effective(self):
        self.approve();self.assertEqual(self.check(),'ACTIVE')

    def test_during_validity(self):
        self.approve();self.now=NOW+timedelta(days=1)
        self.assertEqual(self.check(),'ACTIVE')

    def test_at_expiry(self):
        self.approve();self.now=datetime.fromisoformat('2026-12-01T00:00:00+00:00')
        self.assertEqual(self.check(),'MANDATE_EXPIRED')

    def test_after_expiry(self):
        self.approve();self.now=datetime.fromisoformat('2026-12-02T00:00:00+00:00')
        self.assertEqual(self.trade()['reason'],'MANDATE_EXPIRED')

    def test_expired_approval_rejected(self):
        self.now=datetime.fromisoformat('2026-12-02T00:00:00+00:00')
        with self.assertRaises(InvalidMandate):self.approve()

    def test_future_approval(self):
        self.approve(effective_at='2026-11-05T00:00:00Z')
        self.assertEqual(self.check(),'MANDATE_NOT_EFFECTIVE')

    def test_revoke(self):
        self.approve();self.owner.revoke('MND-001',1)
        self.assertEqual(self.trade()['reason'],'MANDATE_REVOKED')
        self.assertEqual(self.gateway.state.cash,100000)

    def test_restart_revoked(self):
        self.approve();self.owner.revoke('MND-001',1)
        r=AuthorityReader(self.path,self.reader.trusted,lambda:self.now)
        self.assertEqual(r.check('MND-001',1,'OWNER','AGENT','PORT')[0],'MANDATE_REVOKED')

    def test_restart_active(self):
        self.approve();r=AuthorityReader(self.path,self.reader.trusted,lambda:self.now)
        self.assertEqual(r.check('MND-001',1,'OWNER','AGENT','PORT')[0],'ACTIVE')

    def test_supersession(self):
        self.approve();self.approve(version=2)
        self.assertEqual(self.check(),'MANDATE_SUPERSEDED');self.assertEqual(self.check(2),'ACTIVE')

    def test_historical_signature_still_valid_but_denied(self):
        e=self.approve();self.approve(version=2)
        verify(e,self.reader.trusted)
        self.assertEqual(self.trade(version=1)['reason'],'MANDATE_SUPERSEDED')
        with connect(self.path,True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM mandates').fetchone()[0],2)

    def test_skipped_version(self):
        self.approve()
        with self.assertRaises(InvalidMandate):self.approve(version=3)
        self.assertEqual(self.check(),'ACTIVE')

    def test_initial_version_two(self):
        with self.assertRaises(InvalidMandate):self.approve(version=2)

    def test_duplicate_version(self):
        self.approve()
        with self.assertRaises(InvalidMandate):self.approve()

    def test_scope_cannot_change_under_same_id(self):
        self.approve()
        with self.assertRaises(InvalidMandate):self.approve(agent_id='OTHER')

    def test_new_id_cannot_evade_scope_version(self):
        self.approve()
        with self.assertRaises(InvalidMandate):self.approve(mandate_id='OTHER')

    def test_wrong_owner_revoke(self):
        self.approve();other=OwnerAuthority(self.path,new_owner_key(),'OTHER',lambda:NOW)
        with self.assertRaises(InvalidMandate):other.revoke('MND-001',1)
        self.assertEqual(self.check(),'ACTIVE')

    def test_same_owner_wrong_key_revoke(self):
        self.approve();other=OwnerAuthority(self.path,new_owner_key(),'OWNER',lambda:NOW)
        with self.assertRaises(InvalidMandate):other.revoke('MND-001',1)
        self.assertEqual(self.check(),'ACTIVE')

    def test_same_owner_wrong_key_amendment(self):
        self.approve();other=OwnerAuthority(self.path,new_owner_key(),'OWNER',lambda:NOW)
        p=draft();p['version']=2
        with self.assertRaises(InvalidMandate):other.approve(p,confirm)
        self.assertEqual(self.check(),'ACTIVE')

    def test_unknown_revoke(self):
        with self.assertRaises(InvalidMandate):self.owner.revoke('UNKNOWN',1)

    def test_repeat_revoke(self):
        self.approve();self.owner.revoke('MND-001',1)
        with self.assertRaises(InvalidMandate):self.owner.revoke('MND-001',1)

    def test_bound_context(self):
        self.approve()
        for context in [('OTHER','AGENT','PORT'),('OWNER','OTHER','PORT'),('OWNER','AGENT','OTHER')]:
            self.assertEqual(self.reader.check('MND-001',1,*context)[0],'MANDATE_SCOPE')

    def test_gate0_blocked(self):
        self.approve();s=self.gateway.state
        self.assertEqual(self.trade(250)['reason'],'RISK_ISSUER_CONCENTRATION')
        self.assertIs(s,self.gateway.state)

    def test_gate0_allowed(self):
        self.approve();self.assertEqual(self.trade()['verdict'],'ALLOW')
        self.assertEqual(self.gateway.state.cash,92000)
        self.assertEqual(self.gateway.state.company_a,480)

    def test_tighter_concentration(self):
        self.approve(max_concentration='0.045');self.assertEqual(self.trade()['verdict'],'DENY')

    def test_tighter_cash(self):
        self.approve(minimum_cash_usd='95000');self.assertEqual(self.trade()['reason'],'MINIMUM_CASH')

    def test_tighter_order(self):
        self.approve(max_order_usd='7000');self.assertEqual(self.trade()['reason'],'ORDER_LIMIT')

    def test_action_scope(self):
        self.approve(actions=['SELL']);self.assertEqual(self.trade()['reason'],'MANDATE_SCOPE')

    def test_unknown_trust_key(self):
        self.approve();self.reader.trusted={}
        self.assertEqual(self.trade()['reason'],'MANDATE_INVALID')

    def test_db_missing(self):
        self.reader.path=Path(self.tmp.name)/'missing.sqlite'
        self.assertEqual(self.trade()['verdict'],'DENY')

    def test_db_corrupt(self):
        self.path.write_bytes(b'not sqlite')
        self.assertEqual(self.trade()['verdict'],'DENY')

    def test_approval_persistence_rollback(self):
        self.approve()
        with connect(self.path) as c:
            c.execute("CREATE TRIGGER fail_activation BEFORE INSERT ON lifecycle WHEN NEW.version=2 BEGIN SELECT RAISE(ABORT,'injected disk failure'); END")
        with self.assertRaises(sqlite3.DatabaseError):self.approve(version=2)
        self.assertEqual(self.check(),'ACTIVE')
        with connect(self.path,True) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM mandates').fetchone()[0],1)

    def test_revocation_failure_rollback(self):
        self.approve()
        with connect(self.path) as c:
            c.execute("CREATE TRIGGER fail_revoke BEFORE INSERT ON lifecycle WHEN NEW.status='REVOKED' BEGIN SELECT RAISE(ABORT,'injected write failure'); END")
        with self.assertRaises(sqlite3.DatabaseError):self.owner.revoke('MND-001',1)
        self.assertEqual(self.check(),'ACTIVE')

    def test_immutable_payload(self):
        self.approve()
        with connect(self.path) as c:
            with self.assertRaises(sqlite3.DatabaseError):c.execute("UPDATE mandates SET digest='bad'")

    def test_append_only_lifecycle(self):
        self.approve()
        with connect(self.path) as c:
            with self.assertRaises(sqlite3.DatabaseError):c.execute('DELETE FROM lifecycle')

    def test_readonly_db_capability(self):
        self.approve()
        with connect(self.path,True) as c:
            with self.assertRaises(sqlite3.DatabaseError):c.execute('DELETE FROM current_scope')

    def test_missing_lifecycle(self):
        self.approve()
        with connect(self.path) as c:
            c.execute('DROP TRIGGER immutable_lifecycle_delete');c.execute('DELETE FROM lifecycle');c.commit()
        self.assertEqual(self.check(),'MANDATE_INVALID_STATE')

    def test_invalid_clock(self):
        self.approve();self.now=datetime(2026,11,4)
        self.assertEqual(self.trade()['reason'],'MANDATE_INVALID')

    def test_no_piped_owner_approval(self):
        with patch('sys.stdin.isatty',return_value=False),patch('sys.stderr'):
            with self.assertRaises(SystemExit):main(['approve','--db',str(self.path),'--key','absent','--owner','OWNER'])

    def test_duplicate_json_rejected(self):
        f=Path(self.tmp.name)/'draft.json';f.write_text('{"version":1,"version":2}')
        with self.assertRaises(ValueError):load_json(f)

    def test_owner_review_cli(self):
        with patch('builtins.input',return_value='APPROVE digest'),patch('builtins.print') as output:
            self.assertEqual(review('{"limit":"0.05"}','digest'),'APPROVE digest')
            self.assertIn('0.05',str(output.call_args_list))

    def test_owner_cli_encrypted_key_approve_revoke(self):
        from cryptography.hazmat.primitives import serialization
        key=Path(self.tmp.name)/'owner.pem';db=Path(self.tmp.name)/'cli.sqlite'
        f=Path(self.tmp.name)/'draft.json';p=draft();p['expires_at']='2099-01-01T00:00:00Z';f.write_text(json.dumps(p))
        base=['--db',str(db),'--key',str(key),'--owner','OWNER']
        with patch('sys.stdin.isatty',return_value=True),patch('getpass.getpass',return_value='test-passphrase-only'),patch('builtins.print'):
            self.assertEqual(main(['init']+base),0)
            with self.assertRaises(TypeError):serialization.load_pem_private_key(key.read_bytes(),None)
            def answer(prompt):
                if prompt.startswith('Type APPROVE '):return prompt[len('Type '):-len(' to approve: ')]
                return 'REVOKE MND-001 1'
            with patch('builtins.input',side_effect=answer):
                self.assertEqual(main(['approve']+base+['--draft',str(f)]),0)
                public=serialization.load_pem_public_key(Path(str(key)+'.public.pem').read_bytes())
                r=AuthorityReader(db,{('OWNER',key_id(public)):public},lambda:NOW)
                self.assertEqual(r.check('MND-001',1,'OWNER','AGENT','PORT')[0],'ACTIVE')
                self.assertEqual(main(['revoke']+base+['--mandate','MND-001','--version','1']),0)
                self.assertEqual(r.check('MND-001',1,'OWNER','AGENT','PORT')[0],'MANDATE_REVOKED')

    def test_owner_cli_wrong_passphrase(self):
        from cryptography.hazmat.primitives import serialization
        key=Path(self.tmp.name)/'owner.pem'
        key.write_bytes(new_owner_key().private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.BestAvailableEncryption(b'correct-password')))
        with patch('sys.stdin.isatty',return_value=True),patch('getpass.getpass',return_value='wrong-passphrase'):
            with self.assertRaises(ValueError):main(['approve','--db',str(self.path),'--key',str(key),'--owner','OWNER','--draft','absent'])

    def test_owner_cli_declined_no_authority(self):
        with patch('builtins.input',return_value='DECLINE'),patch('builtins.print'):
            with self.assertRaises(InvalidMandate):self.owner.approve(draft(),review)
        self.assertEqual(self.check(),'MANDATE_UNKNOWN')


SCHEMA_BAD={
 'missing':lambda p:p.pop('agent_id'),
 'unknown':lambda p:p.update(override=True),
 'negative_cash':lambda p:p.update(minimum_cash_usd='-1'),
 'nan':lambda p:p.update(max_concentration='NaN'),
 'infinity':lambda p:p.update(max_order_usd='Infinity'),
 'float_money':lambda p:p.update(max_order_usd=35000.0),
 'zero_order':lambda p:p.update(max_order_usd='0'),
 'zero_concentration':lambda p:p.update(max_concentration='0'),
 'over_one':lambda p:p.update(max_concentration='1.01'),
 'precision':lambda p:p.update(max_order_usd='1.001'),
 'currency':lambda p:p.update(currency='EUR'),
 'instrument':lambda p:p.update(instruments=['UNKNOWN']),
 'issuer':lambda p:p.update(issuers=['ISSUER-X']),
 'venue':lambda p:p.update(venues=['LIVE']),
 'action':lambda p:p.update(actions=['BORROW']),
 'empty_actions':lambda p:p.update(actions=[]),
 'duplicates':lambda p:p.update(actions=['BUY','BUY']),
 'leverage':lambda p:p.update(allow_leverage=True),
 'short':lambda p:p.update(allow_short_selling=True),
 'boolean_version':lambda p:p.update(version=True),
 'schema':lambda p:p.update(schema_version=2),
 'date_order':lambda p:p.update(expires_at=p['effective_at']),
 'date_invalid':lambda p:p.update(effective_at='2026-02-30T00:00:00Z'),
 'date_naive':lambda p:p.update(effective_at='2026-11-04T12:00:00'),
 'identity':lambda p:p.update(owner_id='../owner'),
 'negative_version':lambda p:p.update(version=-1),
 'leading_zero_money':lambda p:p.update(max_order_usd='035000'),
}
for name, mutate in SCHEMA_BAD.items():
    def test(self,mutate=mutate):
        p=draft();mutate(p)
        with self.assertRaises(InvalidMandate):self.owner.approve(p,confirm)
        self.assertEqual(self.trade()['verdict'],'DENY')
    setattr(LifecycleTests,'test_schema_'+name,test)

TAMPERS={
 'concentration':lambda e:e['body']['payload'].update(max_concentration='0.500000'),
 'issuer':lambda e:e['body']['payload'].update(issuers=['ISSUER-X']),
 'owner':lambda e:e['body']['payload'].update(owner_id='OTHER'),
 'agent':lambda e:e['body']['payload'].update(agent_id='OTHER'),
 'portfolio':lambda e:e['body']['payload'].update(portfolio_id='OTHER'),
 'expiry':lambda e:e['body']['payload'].update(expires_at='2027-01-01T00:00:00Z'),
 'version':lambda e:e['body']['payload'].update(version=2),
 'mandate_id':lambda e:e['body']['payload'].update(mandate_id='OTHER'),
 'unknown_key':lambda e:e['body'].update(key_id='unknown'),
 'algorithm':lambda e:e['body'].update(algorithm='none'),
 'extra_metadata':lambda e:e['body'].update(skip_verification=True),
 'signature':lambda e:e.update(signature='00'*64),
 'unsigned':lambda e:e.pop('signature'),
}
for name,mutate in TAMPERS.items():
    def test(self,mutate=mutate):
        e=self.approve();mutate(e)
        # Simulate evidence corruption with owner DB access solely as a negative test.
        with connect(self.path) as c:
            c.execute('DROP TRIGGER immutable_mandate_update')
            c.execute('UPDATE mandates SET envelope=?',(json.dumps(e),));c.commit()
        self.assertEqual(self.trade()['verdict'],'DENY')
        self.assertEqual(self.gateway.state.cash,100000)
    setattr(LifecycleTests,'test_tamper_'+name,test)
