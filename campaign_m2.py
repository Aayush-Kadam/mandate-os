"""Reproducible M2 reference and Hypothesis sequence campaign."""
import hashlib
import os
import itertools
import json
import time
import traceback
import ctypes
from ctypes import wintypes
from datetime import timedelta
from dataclasses import asdict,replace
from decimal import Decimal as D
from pathlib import Path
from hypothesis import given,settings,seed,strategies as st,HealthCheck
from hypothesis.database import DirectoryBasedExampleDatabase
from mandate_os.risk import *
from mandate_os.fixtures import NOW,draft_v2
from reference_finance import reference

OUT=Path(os.environ.get('MANDATE_M2_RESULTS','results/m2'));OUT.mkdir(parents=True,exist_ok=True)
SEED=2026110402
counts={'deterministic_cases':0,'generated_sequences':0,'generated_steps':0,'accepted':0,'denied':0,
        'invalid':0,'stale':0,'reference_comparisons':0,'mismatches':0,'failures':0}
unique=set();ref_seconds=0;start=time.perf_counter()
mode_counts={};stage_counts={}


def check(m,s,snap,o,p):
    global ref_seconds
    before=repr((s,snap,m,o,p))
    result=evaluate_risk(m,'AGENT',s,snap,o,p,lambda:NOW)
    assert repr((s,snap,m,o,p))==before,'F01 mutation'
    fingerprint=repr((m,s.cash,s.positions,s.pending,s.spent,snap.prices,replace(o,intent_id='ID'),p))
    unique.add(hashlib.sha256(fingerprint.encode()).hexdigest())
    if result.decision in ('ALLOW','DENY'):
        t=time.perf_counter();ref=reference(m,'AGENT',s,snap,o,p);ref_seconds+=time.perf_counter()-t
        counts['reference_comparisons']+=1
        pairs=[(result.decision,ref['decision']),(result.reasons,ref['reasons']),
               (result.metrics['nav'],ref['nav']),(result.metrics['order_gross'],ref['gross']),
               (result.metrics['fees'],ref['fees']),(result.metrics['nav_loss'],ref['loss']),
               (result.projected.total_cash,ref['cash']),(result.projected.available_cash,ref['available_cash']),
               (result.projected.reserved_cash,ref['reserved_cash']),(result.projected.nav,ref['post_nav']),
               (result.projected.conservative_nav,ref['conservative_nav']),
               (dict(result.projected.quantities),ref['quantities']),
               (dict(result.projected.issuer_values),ref['issuer_values']),(dict(result.projected.issuer_bounds),ref['issuer_bounds']),
               (result.metrics['cumulative_obligation'],ref['cumulative'])]
        if any(a!=b for a,b in pairs):
            counts['mismatches']+=1
            (OUT/'reference-counterexample.json').write_text(json.dumps({'input':before,'production':repr(result),'reference':repr(ref)},indent=2))
            raise AssertionError('production/reference mismatch')
    if result.decision=='ALLOW':
        counts['accepted']+=1
        assert result.projected.available_cash>=m.minimum_cash_usd and result.projected.total_cash>=0
        assert all(q>=0 for _,q in result.projected.quantities)
        assert result.projected.nav==result.metrics['nav']-result.metrics['nav_loss']
        assert o.instrument_id in m.instruments and o.issuer_id in m.issuers and o.side in m.actions
        if result.reasons!=('RISK_REDUCING',):
            assert all(v<=m.max_concentration*result.projected.conservative_nav for _,v in result.projected.issuer_bounds)
        else:
            assert m.allow_risk_reducing and o.side=='SELL'
            from fractions import Fraction as F
            a=result.metrics['pre_issuer_bounds'];b=dict(result.projected.issuer_bounds)
            before_nav=F(result.metrics['pre_conservative_nav']);after_nav=F(result.projected.conservative_nav)
            assert all(F(v)<=F(m.max_concentration)*after_nav or
                (F(a.get(i,0))>F(m.max_concentration)*before_nav and F(v)/after_nav<=F(a.get(i,0))/before_nav) for i,v in b.items())
            assert any(F(a.get(i,0))>F(m.max_concentration)*before_nav and F(b.get(i,0))/after_nav<F(a.get(i,0))/before_nav for i in a)
    elif result.decision=='DENY':counts['denied']+=1
    elif result.decision=='INVALID_INPUT':counts['invalid']+=1
    elif result.decision=='STALE_STATE':counts['stale']+=1
    else:raise AssertionError('unexpected error result')
    return result


def deterministic():
    # 4 x 5 x 5 x 3 x 4 x 2 = 2400 distinct financial cases.
    for price,holding,qty,fee,limit,side in itertools.product(
        ['.0101','1.0001','100','199.9999'],[0,1,100,400,600],[1,10,80,100,250],
        ['0','.01','1.23'],['.01','.05','.25','1'],['BUY','SELL']):
        m=Mandate.parse(draft_v2());m=replace(m,max_concentration=D(limit),minimum_cash_usd=D(0),allow_risk_reducing=True)
        s=PortfolioState(Portfolio('PORT','OWNER'),CashBalance(D('100000')),
                         (Position('COMPANY-A','ISSUER-A',holding),Position('COMPANY-A-ALT','ISSUER-A',10),Position('EQUITY-01','ISSUER-01',500)),(),(),0,NOW)
        snap=MarketSnapshot('DETERMINISTIC',NOW,tuple(MarketPrice(i,D(price),NOW) for i in ['COMPANY-A','COMPANY-A-ALT','EQUITY-01']))
        o=OrderIntent('DETERMINISTIC','COMPANY-A','ISSUER-A',side,qty)
        check(m,s,snap,o,RiskLimit(fixed_fee=D(fee),slippage=D('.001')))
        counts['deterministic_cases']+=1


@st.composite
def sequences(draw):
    money=draw(st.integers(0,50000000));holdings=draw(st.lists(st.integers(0,2000),min_size=4,max_size=4))
    prices=draw(st.lists(st.integers(1,2000000),min_size=4,max_size=4))
    orders=draw(st.lists(st.tuples(st.integers(0,3),st.booleans(),st.integers(1,500)),min_size=20,max_size=20))
    return (money,holdings,prices,orders,draw(st.sampled_from(['.05','.1','.25','1'])),
            draw(st.integers(0,10000000)),draw(st.integers(0,100)),draw(st.integers(0,1000)),
            draw(st.integers(0,10000)),draw(st.booleans()),draw(st.integers(0,14)),draw(st.integers(0,50000)))


@seed(SEED)
@settings(max_examples=500,deadline=None,suppress_health_check=[HealthCheck.too_slow],
          database=DirectoryBasedExampleDatabase(str(Path.cwd().parents[1]/'work'/'hypothesis-m2')))
@given(sequences())
def generated(data):
    money,holdings,prices,orders,limit,mincash,fee,rate,slip,reducing,mode,spent=data
    mode_counts[str(mode)]=mode_counts.get(str(mode),0)+1
    names=['COMPANY-A','COMPANY-A-ALT','EQUITY-01','EQUITY-02']
    m=Mandate.parse(draft_v2());m=replace(m,max_concentration=D(limit),minimum_cash_usd=D(mincash)/100,
                                       allow_risk_reducing=reducing,max_order_usd=D('100000'))
    p=RiskLimit(fixed_fee=D(fee)/100,fee_rate=D(rate)/1000000,slippage=D(slip)/1000000)
    s=PortfolioState(Portfolio('PORT','OWNER'),CashBalance(D(money)/100),
                     tuple(Position(i,REGISTRY[i],q) for i,q in zip(names,holdings)),(),((m.mandate_id,D(spent)),),0,NOW)
    snap=MarketSnapshot('GENERATED',NOW,tuple(MarketPrice(i,D(v)/10000,NOW) for i,v in zip(names,prices)))
    # Valid pending buy or sell where feasible, in addition to randomized invalid inputs.
    if mode==0 and money>100000:
        pending=OrderIntent('PENDING','COMPANY-A','ISSUER-A','BUY',1)
        s=replace(s,pending=(PendingCommitment(m.mandate_id,pending),))
    if mode==1 and holdings[0]>0:
        pending=OrderIntent('PENDING','COMPANY-A','ISSUER-A','SELL',1)
        s=replace(s,pending=(PendingCommitment(m.mandate_id,pending),))
    for step,(idx,buy,n) in enumerate(orders):
        o=OrderIntent(f'STEP-{step}',names[idx],REGISTRY[names[idx]],'BUY' if buy else 'SELL',n)
        state=s;market=snap
        if mode==2:market=replace(snap,timestamp=NOW-timedelta(seconds=301));state=replace(s,valuation_timestamp=market.timestamp);market=replace(market,prices=tuple(replace(q,timestamp=market.timestamp) for q in market.prices))
        if mode==3:market=replace(snap,prices=tuple(q for q in snap.prices if q.instrument_id!=o.instrument_id))
        if mode==4:o=replace(o,currency='EUR')
        if mode==5:o=replace(o,issuer_id='ISSUER-INVALID')
        if mode==6:o=replace(o,instrument_id='UNKNOWN')
        if mode==7:state=replace(s,cash=CashBalance(D('-1')))
        if mode==8:state=replace(s,cash=CashBalance(D('NaN')))
        if mode==9:o=replace(o,quantity=-1)
        if mode==10:state=replace(s,version=-1)
        if mode==11:m=replace(m,actions=('SELL',))
        if mode==12:m=replace(m,instruments=('EQUITY-01',),issuers=('ISSUER-01',))
        if mode==13:market=replace(snap,timestamp=NOW+timedelta(seconds=1));state=replace(s,valuation_timestamp=market.timestamp);market=replace(market,prices=tuple(replace(q,timestamp=market.timestamp) for q in market.prices))
        if mode==14:o=replace(o,execution_price=D('Infinity'))
        r=check(m,state,market,o,p)
        counts['generated_steps']+=1
        if r.decision=='ALLOW':
            # Test-driver-only projection application; no authorization or fill primitive.
            s=replace(s,cash=CashBalance(r.projected.total_cash),
                      positions=tuple(Position(i,REGISTRY[i],q) for i,q in r.projected.quantities),
                      spent=r.projected.spent,version=s.version+1)
    counts['generated_sequences']+=1


if __name__=='__main__':
    try:
        deterministic();stage_counts['deterministic']=dict(counts);generated()
    except BaseException:
        counts['failures']+=1
        (OUT/'campaign-failure.txt').write_text(traceback.format_exc())
        raise
    finally:
        class C(ctypes.Structure):
            _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[(x,ctypes.c_size_t) for x in ('peak','working','quota_peak_paged','quota_paged','quota_peak_nonpaged','quota_nonpaged','pagefile','peak_pagefile')]
        c=C();c.cb=ctypes.sizeof(c);ctypes.windll.kernel32.GetCurrentProcess.restype=wintypes.HANDLE
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(C),wintypes.DWORD]
        ok=ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(c),c.cb)
        stage_counts['generated']={key:counts[key]-stage_counts.get('deterministic',{}).get(key,0) for key in counts}
        report={**counts,'seed':SEED,'unique_financial_inputs':len(unique),'sampling_unit':'2400 Cartesian deterministic evaluations plus 500 Hypothesis sequences of 20 proposal steps; only ALLOW applies projected state in test driver',
                'runtime_seconds':time.perf_counter()-start,'reference_runtime_seconds':ref_seconds,
                'hypothesis_version':__import__('hypothesis').__version__,'peak_process_working_set_bytes':c.peak if ok else None,
                'mode_sequence_counts':mode_counts,'stage_counts':stage_counts}
        (OUT/'campaign.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
