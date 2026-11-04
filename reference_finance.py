"""M2 rational reference, no production calculations or decision helpers imported.

Inputs must already be structurally valid, fresh synthetic USD snapshots.
Uses exact Fraction and integer rounding independently of Decimal implementation.
"""
from fractions import Fraction as F


def reference(m,agent,s,snapshot,o,policy):
    price={p.instrument_id:F(p.price) for p in snapshot.prices}
    issuer={p.instrument_id:p.issuer_id for p in s.positions}
    issuer[o.instrument_id]=o.issuer_id
    for c in s.pending:issuer[c.order.instrument_id]=c.order.issuer_id
    q={p.instrument_id:p.quantity for p in s.positions}
    def rounding(value,scale,up):
        n=value*scale
        units=-((-n.numerator)//n.denominator) if up else n.numerator//n.denominator
        return F(units,scale)
    def trade(t):
        mark=price[t.instrument_id];buy=t.side=='BUY'
        execute=rounding(mark*(1+F(policy.slippage) if buy else 1-F(policy.slippage)),10000,buy)
        gross=rounding(t.quantity*execute,100,buy)
        fee=rounding(F(policy.fixed_fee)+F(policy.fee_rate)*gross,100,True)
        loss=fee+(gross-t.quantity*mark if buy else t.quantity*mark-gross)
        return gross,fee,loss
    pending=[(c,trade(c.order)) for c in s.pending]
    reserved=sum(((g+f if c.order.side=='BUY' else max(F(0),f-g)) for c,(g,f,l) in pending),F(0))
    pending_loss=sum((l for _,(_,_,l) in pending),F(0))
    def marked(qty):
        result={}
        for name,n in qty.items():
            j=issuer[name];result[j]=result.get(j,F(0))+n*price[name]
        return result
    def envelope(qty):
        result=marked(qty)
        for c,_ in pending:
            t=c.order
            if t.side=='BUY':result[t.issuer_id]=result.get(t.issuer_id,F(0))+t.quantity*price[t.instrument_id]
        return result
    current=F(s.cash.total)+sum(marked(q).values(),F(0))
    pre_bounds=envelope(q);g,f,l=trade(o);buy=o.side=='BUY'
    cash=F(s.cash.total)+(-g-f if buy else g-f)
    post=dict(q);post[o.instrument_id]=post.get(o.instrument_id,0)+(o.quantity if buy else -o.quantity)
    nav=cash+sum(marked(post).values(),F(0));denominator=nav-pending_loss
    bounded=envelope(post);limit=F(m.max_concentration)
    failures=[]
    if not (agent==m.agent_id and s.portfolio.owner_id==m.owner_id and s.portfolio.portfolio_id==m.portfolio_id and o.side in m.actions and o.instrument_id in m.instruments and o.issuer_id in m.issuers and o.venue in m.venues):failures.append('MANDATE_SCOPE')
    if g>F(m.max_order_usd):failures.append('ORDER_LIMIT')
    reserved_qty=sum(c.order.quantity for c,_ in pending if c.order.side=='SELL' and c.order.instrument_id==o.instrument_id)
    if post[o.instrument_id]<reserved_qty:failures.append('SHORT_SALE')
    if cash-reserved<F(m.minimum_cash_usd) or cash<0:failures.append('MINIMUM_CASH')
    cumulative=F(dict(s.spent).get(m.mandate_id,0))+sum((g0+f0 for c,(g0,f0,l0) in pending if c.mandate_id==m.mandate_id and c.order.side=='BUY'),F(0))+(g+f if buy else F(0))
    if m.max_cumulative_usd is not None and cumulative>F(m.max_cumulative_usd):failures.append('CUMULATIVE_LIMIT')
    next_spent=F(dict(s.spent).get(m.mandate_id,0))+(g+f if buy else F(0))
    future=dict(post)
    for c,_ in pending:
        if c.order.side=='BUY':future[c.order.instrument_id]=future.get(c.order.instrument_id,0)+c.order.quantity
    if s.version>=10**9 or cash>=10**12 or next_spent>=10**12 or any(n>10**9 for n in future.values()):
        failures.append('MODEL_CAPACITY')
    safe=denominator>0 and all(v<=limit*denominator for v in bounded.values())
    reducing=False
    if not safe and m.allow_risk_reducing and not buy and denominator>0:
        previous_denominator=current-pending_loss
        issues=set(pre_bounds)|set(bounded)
        no_new_or_worse=all(not (bounded.get(j,0)>limit*denominator) or
            (pre_bounds.get(j,0)>limit*previous_denominator and bounded.get(j,0)/denominator<=pre_bounds.get(j,0)/previous_denominator) for j in issues)
        strictly_better=any(pre_bounds.get(j,0)>limit*previous_denominator and bounded.get(j,0)/denominator<pre_bounds.get(j,0)/previous_denominator for j in issues)
        reducing=no_new_or_worse and strictly_better
    if not safe and not reducing:failures.append('RISK_ISSUER_CONCENTRATION')
    return {'decision':'DENY' if failures else 'ALLOW','reasons':tuple(failures) or (('RISK_REDUCING',) if reducing else ('PERMITTED',)),
            'nav':current,'cash':cash,'available_cash':cash-reserved,'reserved_cash':reserved,'post_nav':nav,
            'conservative_nav':denominator,'gross':g,'fees':f,'loss':l,'quantities':post,
            'issuer_values':marked(post),'issuer_bounds':bounded,'cumulative':cumulative}
