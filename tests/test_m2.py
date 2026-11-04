import copy
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D,localcontext
from pathlib import Path
from mandate_os.risk import *
from mandate_os.fixtures import million,draft_v2,NOW
from mandate_os.lifecycle import OwnerAuthority,AuthorityReader,initialize,key_id
from mandate_os.authority import new_owner_key
from mandate_os.gateway import Gateway
from reference_finance import reference


def fixture():
    m=Mandate.parse(draft_v2());s,snap=million()
    return m,s,snap,OrderIntent('ORDER','COMPANY-A','ISSUER-A','BUY',80),RiskLimit()


class M2Tests(unittest.TestCase):
    def setUp(self):self.m,self.s,self.snap,self.o,self.p=fixture()
    def ev(self,**kw):
        return evaluate_risk(kw.get('m',self.m),'AGENT',kw.get('s',self.s),kw.get('snap',self.snap),kw.get('o',self.o),kw.get('p',self.p),kw.get('clock',lambda:NOW))
    def test_original_block(self):
        r=self.ev(o=replace(self.o,quantity=250));self.assertEqual(r.reasons,('RISK_ISSUER_CONCENTRATION',));self.assertEqual(dict(r.projected.issuer_values)['ISSUER-A'],65000)
    def test_original_allow(self):
        r=self.ev();self.assertEqual(r.decision,'ALLOW');self.assertEqual(r.projected.total_cash,92000);self.assertEqual(r.metrics['post_exposure']['ISSUER-A'],D('.048'))
    def test_below_boundary(self):self.assertEqual(self.ev(o=replace(self.o,quantity=99)).decision,'ALLOW')
    def test_exact_boundary(self):self.assertEqual(self.ev(o=replace(self.o,quantity=100)).decision,'ALLOW')
    def test_above_boundary(self):self.assertIn('RISK_ISSUER_CONCENTRATION',self.ev(o=replace(self.o,quantity=101)).reasons)
    def test_fee_at_concentration_boundary(self):self.assertEqual(self.ev(o=replace(self.o,quantity=100),p=replace(self.p,fixed_fee=D('.01'))).decision,'DENY')
    def test_alias_aggregated(self):
        s=replace(self.s,positions=self.s.positions+(Position('COMPANY-A-ALT','ISSUER-A',50),))
        r=self.ev(s=s,o=replace(self.o,instrument_id='COMPANY-A-ALT',quantity=100))
        self.assertEqual(dict(r.projected.issuer_values)['ISSUER-A'],55000);self.assertEqual(r.decision,'DENY')
    def test_cash_exact(self):self.assertEqual(self.ev(s=replace(self.s,cash=CashBalance(D('58000'))),m=replace(self.m,max_concentration=D('1'))).decision,'ALLOW')
    def test_cash_below(self):self.assertIn('MINIMUM_CASH',self.ev(s=replace(self.s,cash=CashBalance(D('57999.99')))).reasons)
    def test_fee_cash_breach(self):self.assertIn('MINIMUM_CASH',self.ev(s=replace(self.s,cash=CashBalance(D('58000'))),p=replace(self.p,fixed_fee=D('.01'))).reasons)
    def test_pending_cash_vs_nav(self):
        pending=PendingCommitment(self.m.mandate_id,replace(self.o,intent_id='PENDING',quantity=70))
        r=self.ev(s=replace(self.s,pending=(pending,)))
        self.assertEqual(r.metrics['nav'],1000000);self.assertEqual(r.metrics['pre_reserved_cash'],7000);self.assertEqual(r.metrics['pre_available_cash'],93000)
        self.assertEqual(r.projected.available_cash,85000);self.assertIn('RISK_ISSUER_CONCENTRATION',r.reasons)
    def test_pending_duplicate(self):
        c=PendingCommitment(self.m.mandate_id,replace(self.o,intent_id='PENDING'))
        self.assertEqual(self.ev(s=replace(self.s,pending=(c,c))).decision,'INVALID_INPUT')
    def test_pending_sell_not_funding(self):
        c=PendingCommitment(self.m.mandate_id,replace(self.o,intent_id='PENDING',side='SELL',quantity=100))
        r=self.ev(s=replace(self.s,cash=CashBalance(D('50000')),pending=(c,)))
        self.assertIn('MINIMUM_CASH',r.reasons);self.assertEqual(r.metrics['pre_available_cash'],50000)
    def test_pending_sell_no_concentration_offset(self):
        c=PendingCommitment(self.m.mandate_id,replace(self.o,intent_id='PENDING',side='SELL',quantity=100))
        self.assertEqual(self.ev(s=replace(self.s,pending=(c,)),o=replace(self.o,quantity=150)).decision,'DENY')
    def test_reserved_shares(self):
        c=PendingCommitment(self.m.mandate_id,replace(self.o,intent_id='PENDING',side='SELL',quantity=350))
        self.assertIn('SHORT_SALE',self.ev(s=replace(self.s,pending=(c,)),o=replace(self.o,side='SELL')).reasons)
    def test_short(self):self.assertIn('SHORT_SALE',self.ev(o=replace(self.o,side='SELL',quantity=401)).reasons)
    def test_cumulative_exact(self):self.assertEqual(self.ev(s=replace(self.s,spent=((self.m.mandate_id,D('92000')),))).decision,'ALLOW')
    def test_cumulative_over(self):self.assertIn('CUMULATIVE_LIMIT',self.ev(s=replace(self.s,spent=((self.m.mandate_id,D('92000.01')),))).reasons)
    def test_cumulative_pending_and_fee(self):
        c=PendingCommitment(self.m.mandate_id,replace(self.o,intent_id='PENDING',quantity=1))
        r=self.ev(s=replace(self.s,pending=(c,),spent=((self.m.mandate_id,D('91900')),)),p=replace(self.p,fixed_fee=D('.01')))
        self.assertIn('CUMULATIVE_LIMIT',r.reasons)
    def test_cumulative_sale_no_refund(self):
        s=replace(self.s,spent=((self.m.mandate_id,D('90000')),))
        self.assertEqual(dict(self.ev(s=s,o=replace(self.o,side='SELL')).projected.spent)[self.m.mandate_id],90000)
    def test_fees_round_up(self):
        r=self.ev(p=replace(self.p,fixed_fee=D('.01'),fee_rate=D('.000001')))
        self.assertEqual(r.metrics['fees'],D('.02'));self.assertEqual(r.projected.nav,D('999999.98'))
    def test_slippage_nav_loss(self):
        r=self.ev(p=replace(self.p,slippage=D('.01')))
        self.assertEqual(r.metrics['order_gross'],8080);self.assertEqual(r.projected.nav,999920)
    def test_execution_at_bound(self):self.assertEqual(self.ev(p=replace(self.p,slippage=D('.01')),o=replace(self.o,execution_price=D('101'))).decision,'ALLOW')
    def test_execution_outside_bound(self):self.assertEqual(self.ev(p=replace(self.p,slippage=D('.01')),o=replace(self.o,execution_price=D('101.0001'))).decision,'INVALID_INPUT')
    def test_price_change_recomputed(self):
        snap=replace(self.snap,prices=tuple(replace(p,price=D('200')) if p.instrument_id=='COMPANY-A' else p for p in self.snap.prices))
        self.assertEqual(self.ev(snap=snap).decision,'DENY')
    def test_risk_reducing_explicit(self):
        s,snap=million(company_a=600,cash=D('80000'))
        r=self.ev(s=s,snap=snap,m=replace(self.m,allow_risk_reducing=True),o=replace(self.o,side='SELL',quantity=50))
        self.assertEqual(r.reasons,('RISK_REDUCING',));self.assertEqual(r.decision,'ALLOW')
    def test_risk_reducing_not_implicit(self):
        s,_=million(company_a=600,cash=D('80000'))
        self.assertEqual(self.ev(s=s,o=replace(self.o,side='SELL',quantity=50)).decision,'DENY')
    def test_reduction_cannot_override_order(self):
        s,_=million(company_a=600,cash=D('80000'))
        self.assertIn('ORDER_LIMIT',self.ev(s=s,m=replace(self.m,allow_risk_reducing=True,max_order_usd=D('100')),o=replace(self.o,side='SELL',quantity=50)).reasons)
    def test_reduction_worsens_other_breach(self):
        positions=tuple(replace(p,quantity=600) if p.instrument_id in ('COMPANY-A','EQUITY-01') else p for p in self.s.positions)
        r=self.ev(s=replace(self.s,positions=positions),m=replace(self.m,allow_risk_reducing=True),o=replace(self.o,side='SELL',quantity=20),p=replace(self.p,fixed_fee=D('1')))
        self.assertEqual(r.decision,'DENY')
    def test_immutable_denial(self):
        before=copy.deepcopy((self.s,self.snap));self.ev(o=replace(self.o,quantity=250));self.assertEqual(before,(self.s,self.snap))
    def test_context_independent_precision(self):
        expected=self.ev()
        with localcontext() as c:c.prec=3;actual=self.ev()
        self.assertEqual(actual,expected)
    def test_reference(self):
        r=self.ev();ref=reference(self.m,'AGENT',self.s,self.snap,self.o,self.p)
        self.assertEqual(r.projected.nav,ref['post_nav']);self.assertEqual(r.reasons,ref['reasons'])
    def test_gateway_requires_authority(self):
        with tempfile.TemporaryDirectory() as temp:
            db=Path(temp)/'authority.sqlite';initialize(db);k=new_owner_key()
            reader=AuthorityReader(db,{('OWNER',key_id(k.public_key())):k.public_key()},lambda:NOW)
            gateway=Gateway(reader,'OWNER','AGENT','PORT',(self.s,self.snap,self.p))
            self.assertEqual(gateway.evaluate(self.o,'MND-002',1).decision,'DENY')
            owner=OwnerAuthority(db,k,'OWNER',lambda:NOW);owner.approve(draft_v2(),lambda t,d:'APPROVE '+d)
            self.assertEqual(gateway.evaluate(self.o,'MND-002',1).decision,'ALLOW')
            owner.revoke('MND-002',1)
            self.assertEqual(gateway.evaluate(self.o,'MND-002',1).reasons,('MANDATE_REVOKED',))
    def test_v2_schema_signature_round_trip(self):
        self.assertEqual(Mandate.parse(self.m.payload()),self.m)
    def test_v2_unknown_field(self):
        p=draft_v2();p['ignore_risk']=True
        with self.assertRaises(ValueError):Mandate.parse(p)

    def test_order_limit_exact(self):
        self.assertEqual(self.ev(m=replace(self.m,max_order_usd=D('8000'))).decision,'ALLOW')
    def test_order_limit_below(self):
        self.assertIn('ORDER_LIMIT',self.ev(m=replace(self.m,max_order_usd=D('7999.99'))).reasons)
    def test_zero_holdings(self):
        s=replace(self.s,positions=tuple(replace(p,quantity=0) if p.instrument_id=='COMPANY-A' else p for p in self.s.positions))
        self.assertEqual(self.ev(s=s).decision,'ALLOW')
    def test_zero_nav(self):
        self.assertEqual(self.ev(s=replace(self.s,cash=CashBalance(D(0)),positions=())).decision,'INVALID_INPUT')
    def test_missing_price(self):
        self.assertEqual(self.ev(snap=replace(self.snap,prices=self.snap.prices[1:])).reasons,('MISSING_MARKET_PRICE',))
    def test_quote_currency(self):
        snap=replace(self.snap,prices=tuple(replace(p,currency='EUR') for p in self.snap.prices))
        self.assertEqual(self.ev(snap=snap).decision,'INVALID_INPUT')
    def test_quote_timestamp_inconsistent(self):
        snap=replace(self.snap,prices=tuple(replace(p,timestamp=NOW-timedelta(seconds=1)) for p in self.snap.prices))
        self.assertEqual(self.ev(snap=snap).decision,'INVALID_INPUT')
    def test_valuation_timestamp_inconsistent(self):
        self.assertEqual(self.ev(s=replace(self.s,valuation_timestamp=NOW-timedelta(seconds=1))).decision,'STALE_STATE')
    def test_price_depreciation(self):
        snap=replace(self.snap,prices=tuple(replace(p,price=D('50')) if p.instrument_id=='COMPANY-A' else p for p in self.snap.prices))
        self.assertEqual(self.ev(snap=snap).decision,'ALLOW')
    def test_cumulative_spending_carries_to_next_version(self):
        s=replace(self.s,spent=((self.m.mandate_id,D('95000')),))
        self.assertIn('CUMULATIVE_LIMIT',self.ev(s=s,m=replace(self.m,version=2)).reasons)
    def test_reduction_remains_action_scoped(self):
        s,_=million(company_a=600,cash=D('80000'))
        self.assertIn('MANDATE_SCOPE',self.ev(s=s,m=replace(self.m,allow_risk_reducing=True,actions=('BUY',)),o=replace(self.o,side='SELL',quantity=50)).reasons)
    def test_negative_selling_net_proceeds(self):
        r=self.ev(o=replace(self.o,side='SELL',quantity=1),p=replace(self.p,fixed_fee=D('101')))
        self.assertEqual(r.projected.total_cash,99999);self.assertEqual(r.projected.nav,999899)
    def test_penny_execution_rounding(self):
        snap=replace(self.snap,prices=tuple(replace(p,price=D('.0101')) if p.instrument_id=='COMPANY-A' else p for p in self.snap.prices))
        r=self.ev(snap=snap,o=replace(self.o,quantity=1),p=replace(self.p,slippage=D('.001')))
        self.assertEqual(r.metrics['bounded_execution_price'],D('.0102'));self.assertEqual(r.metrics['order_gross'],D('.02'))
    def test_snapshot_pending_fee_loss_not_double_cash(self):
        c=PendingCommitment(self.m.mandate_id,replace(self.o,intent_id='P',quantity=10))
        r=self.ev(s=replace(self.s,pending=(c,)),p=replace(self.p,fixed_fee=D('1')))
        self.assertEqual(r.metrics['nav'],1000000);self.assertEqual(r.projected.nav,999999)
        self.assertEqual(r.projected.conservative_nav,999998);self.assertEqual(r.projected.reserved_cash,1001)
    def test_conservative_bound_dominates_pending_fill_subsets(self):
        import itertools
        pending=(PendingCommitment('MND-002',replace(self.o,intent_id='PB',quantity=10)),
                 PendingCommitment('MND-002',replace(self.o,intent_id='PS',side='SELL',quantity=20)),
                 PendingCommitment('MND-002',replace(self.o,intent_id='OTHER',instrument_id='EQUITY-01',issuer_id='ISSUER-01',quantity=10)))
        p=replace(self.p,fixed_fee=D('.50'),slippage=D('.01'))
        r=self.ev(s=replace(self.s,pending=pending),p=p)
        for mask in itertools.product([False,True],repeat=3):
            cash=r.projected.total_cash;qty=dict(r.projected.quantities)
            for enabled,c in zip(mask,pending):
                if enabled:
                    price=D('101') if c.order.side=='BUY' else D('99')
                    cash+=(-price*c.order.quantity-D('.50')) if c.order.side=='BUY' else (price*c.order.quantity-D('.50'))
                    qty[c.order.instrument_id]+=c.order.quantity if c.order.side=='BUY' else -c.order.quantity
            nav=cash+sum(q*100 for q in qty.values())
            a=(qty.get('COMPANY-A',0)+qty.get('COMPANY-A-ALT',0))*100
            self.assertLessEqual(a*r.projected.conservative_nav,dict(r.projected.issuer_bounds)['ISSUER-A']*nav)
    def test_multiple_failed_rules_preserved(self):
        r=self.ev(o=replace(self.o,quantity=1000),m=replace(self.m,max_order_usd=D('1')))
        self.assertIn('ORDER_LIMIT',r.reasons);self.assertIn('MINIMUM_CASH',r.reasons);self.assertIn('RISK_ISSUER_CONCENTRATION',r.reasons)
    def test_risk_projection_never_mutates_gateway_state(self):
        with tempfile.TemporaryDirectory() as temp:
            db=Path(temp)/'a.sqlite';initialize(db);key=new_owner_key()
            owner=OwnerAuthority(db,key,'OWNER',lambda:NOW);owner.approve(draft_v2(),lambda t,d:'APPROVE '+d)
            reader=AuthorityReader(db,{('OWNER',key_id(key.public_key())):key.public_key()},lambda:NOW)
            g=Gateway(reader,'OWNER','AGENT','PORT',(self.s,self.snap,self.p));before=g.financial
            self.assertEqual(g.evaluate(self.o,'MND-002',1).decision,'ALLOW');self.assertEqual(g.financial,before)
    def test_trusted_clock_failure_is_error(self):
        def broken():raise RuntimeError('clock unavailable')
        self.assertEqual(self.ev(clock=broken).decision,'ERROR')
    def test_v2_new_fields_cryptographically_bound(self):
        import json
        from mandate_os.lifecycle import connect
        with tempfile.TemporaryDirectory() as temp:
            db=Path(temp)/'a.sqlite';initialize(db);key=new_owner_key()
            owner=OwnerAuthority(db,key,'OWNER',lambda:NOW);e=owner.approve(draft_v2(),lambda t,d:'APPROVE '+d)
            reader=AuthorityReader(db,{('OWNER',key_id(key.public_key())):key.public_key()},lambda:NOW)
            gateway=Gateway(reader,'OWNER','AGENT','PORT',(self.s,self.snap,self.p))
            with connect(db) as c:
                c.execute('DROP TRIGGER immutable_mandate_update')
                for field,value in [('allow_risk_reducing',True),('max_cumulative_usd','999999.00'),('asset_classes',['OPTIONS'])]:
                    tampered=copy.deepcopy(e);tampered['body']['payload'][field]=value
                    c.execute('UPDATE mandates SET envelope=?',(json.dumps(tampered),));c.commit()
                    self.assertEqual(gateway.evaluate(self.o,'MND-002',1).reasons,('MANDATE_INVALID',))
    def test_projected_quantity_capacity(self):
        s=replace(self.s,positions=(Position('COMPANY-A','ISSUER-A',10**9),))
        snap=replace(self.snap,prices=tuple(replace(p,price=D('.0001')) if p.instrument_id=='COMPANY-A' else p for p in self.snap.prices))
        self.assertIn('MODEL_CAPACITY',self.ev(s=s,snap=snap,m=replace(self.m,max_concentration=D('1')),o=replace(self.o,quantity=1)).reasons)
    def test_projected_cash_capacity(self):
        s=replace(self.s,cash=CashBalance(D('999999999999.99')))
        self.assertIn('MODEL_CAPACITY',self.ev(s=s,o=replace(self.o,side='SELL',quantity=1)).reasons)
    def test_projected_version_capacity(self):
        self.assertIn('MODEL_CAPACITY',self.ev(s=replace(self.s,version=10**9)).reasons)
    def test_pending_sale_fee_shortfall_reserved(self):
        o=replace(self.o,quantity=1)
        pending=PendingCommitment(self.m.mandate_id,replace(o,intent_id='PENDING',side='SELL'))
        s=replace(self.s,cash=CashBalance(D('201')),pending=(pending,))
        r=self.ev(s=s,o=o,m=replace(self.m,minimum_cash_usd=D(0),max_concentration=D(1)),p=replace(self.p,fixed_fee=D('101')))
        self.assertEqual(r.decision,'DENY');self.assertIn('MINIMUM_CASH',r.reasons)
        self.assertEqual(r.metrics['pre_reserved_cash'],1)
    def test_pending_sale_fee_shortfall_unfunded_state(self):
        o=replace(self.o,quantity=1)
        pending=PendingCommitment(self.m.mandate_id,replace(o,intent_id='PENDING',side='SELL'))
        self.assertEqual(self.ev(s=replace(self.s,cash=CashBalance(D(0)),pending=(pending,)),p=replace(self.p,fixed_fee=D('101'))).decision,'INVALID_INPUT')


for field,value in [('allow_risk_reducing','true'),('asset_classes',['OPTIONS']),('max_cumulative_usd','NaN'),('allow_leverage',True)]:
    def test(self,field=field,value=value):
        p=draft_v2();p[field]=value
        with self.assertRaises(ValueError):Mandate.parse(p)
    setattr(M2Tests,'test_v2_reject_'+field,test)


BAD={
 'negative_cash':lambda t:dict(s=replace(t.s,cash=CashBalance(D('-1')))),
 'nan_cash':lambda t:dict(s=replace(t.s,cash=CashBalance(D('NaN')))),
 'infinite_fee':lambda t:dict(p=replace(t.p,fixed_fee=D('Infinity'))),
 'float_cash':lambda t:dict(s=replace(t.s,cash=CashBalance(100000.0))),
 'bad_quantity':lambda t:dict(o=replace(t.o,quantity=True)),
 'zero_quantity':lambda t:dict(o=replace(t.o,quantity=0)),
 'negative_position':lambda t:dict(s=replace(t.s,positions=(Position('COMPANY-A','ISSUER-A',-1),))),
 'negative_version':lambda t:dict(s=replace(t.s,version=-1)),
 'unsupported_currency':lambda t:dict(o=replace(t.o,currency='EUR')),
 'unsupported_instrument':lambda t:dict(o=replace(t.o,instrument_id='UNKNOWN')),
 'spoofed_issuer':lambda t:dict(o=replace(t.o,issuer_id='ISSUER-01')),
 'wrong_venue':lambda t:dict(o=replace(t.o,venue='LIVE')),
 'zero_price':lambda t:dict(snap=replace(t.snap,prices=tuple(replace(p,price=D(0)) if p.instrument_id=='COMPANY-A' else p for p in t.snap.prices))),
 'source':lambda t:dict(snap=replace(t.snap,prices=tuple(replace(p,source='AGENT') for p in t.snap.prices))),
 'invalid_price_flag':lambda t:dict(snap=replace(t.snap,prices=tuple(replace(p,valid=False) for p in t.snap.prices))),
 'duplicate_price':lambda t:dict(snap=replace(t.snap,prices=t.snap.prices[:49]+(t.snap.prices[0],))),
 'duplicate_position':lambda t:dict(s=replace(t.s,positions=t.s.positions+(t.s.positions[0],))),
 'duplicate_spending':lambda t:dict(s=replace(t.s,spent=(('MND-002',D('1')),('MND-002',D('1'))))),
 'over_reserved_cash':lambda t:dict(s=replace(t.s,pending=(PendingCommitment('MND-002',replace(t.o,intent_id='P',quantity=1001)),))),
 'over_reserved_shares':lambda t:dict(s=replace(t.s,pending=(PendingCommitment('MND-002',replace(t.o,intent_id='P',side='SELL',quantity=401)),))),
 'excess_price_precision':lambda t:dict(o=replace(t.o,execution_price=D('100.00001'))),
 'negative_slippage':lambda t:dict(p=replace(t.p,slippage=D('-.01'))),
}
for name,mutation in BAD.items():
    def test(self,mutation=mutation):self.assertEqual(self.ev(**mutation(self)).decision,'INVALID_INPUT')
    setattr(M2Tests,'test_invalid_'+name,test)

for age,expected in [(0,'ALLOW'),(300,'ALLOW'),(301,'STALE_STATE'),(-1,'STALE_STATE')]:
    def test(self,age=age,expected=expected):self.assertEqual(self.ev(clock=lambda:NOW+timedelta(seconds=age)).decision,expected)
    setattr(M2Tests,'test_quote_age_'+str(age).replace('-','future_'),test)
