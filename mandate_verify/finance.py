"""Independent exact rational implementation of documented M2 wire semantics."""
from fractions import Fraction as F
from datetime import datetime,timedelta,timezone
from decimal import Decimal,localcontext
import re


def moment(s):
    if not isinstance(s,str):raise ValueError('timestamp string')
    d=datetime.fromisoformat(s.replace('Z','+00:00'))
    if d.tzinfo is None or d.utcoffset() is None:raise ValueError('timezone required')
    return d.astimezone(timezone.utc)


def number(x,scale=2,positive=False):
    if type(x) is not str or not re.fullmatch(r'(0|[1-9]\d{0,11})(\.\d+)?',x):raise ValueError('exact decimal string')
    v=F(x)
    if v>=10**12 or v<0 or (positive and v==0) or (v*10**scale).denominator!=1:raise ValueError('amount/precision')
    return v


def integer(x,zero=False):
    if type(x) is not int or not (0 if zero else 1)<=x<=10**9:raise ValueError('quantity/version')
    return x


def decimal(v):
    with localcontext() as ctx:
        ctx.prec=60
        x=Decimal(v.numerator)/Decimal(v.denominator)
        s=format(x,'f')
        return s.rstrip('0').rstrip('.') if '.' in s else s


def round_units(v,scale,up):
    q=v*scale;n=-((-q.numerator)//q.denominator) if up else q.numerator//q.denominator
    return F(n,scale)


def calculate(m,s,snap,o,policy,now,registry,*,rules_version=1):
    try:
        if type(rules_version) is not int or rules_version not in (1,2):raise ValueError('risk rules version')
        return _calculate(m,s,snap,o,policy,now,registry,rules_version)
    except TimeoutError as e:return {'verdict':'STALE_STATE','reasons':[str(e)]}
    except (ValueError,KeyError,TypeError,ZeroDivisionError,OverflowError):return {'verdict':'INVALID_INPUT','reasons':['INVALID_FINANCIAL_INPUT']}


def _calculate(m,s,snap,o,p,now,registry,rules_version):
    cash=number(s['cash']['total']);integer(s['version'],True)
    if s['portfolio']['base_currency']!='USD' or s['cash']['currency']!='USD':raise ValueError('currency')
    if not 0<=p['max_quote_age_seconds']<=86400 or type(p['max_quote_age_seconds']) is not int:raise ValueError('age policy')
    if s['valuation_timestamp']!=snap['timestamp'] and moment(s['valuation_timestamp'])!=moment(snap['timestamp']):raise TimeoutError('VALUATION_SNAPSHOT_MISMATCH')
    if not timedelta(0)<=now-moment(snap['timestamp'])<=timedelta(seconds=p['max_quote_age_seconds']):raise TimeoutError('MARKET_SNAPSHOT_STALE')
    fixed=number(p['fixed_fee']);rate=number(p['fee_rate'],6);slip=number(p['slippage'],6)
    if rate>1 or slip>=1:raise ValueError('cost policy')
    prices={}
    if len(snap['prices'])>50 or len(s['positions'])>50 or len(s['pending'])>100 or len(s['spent'])>100:raise ValueError('size')
    for q in snap['prices']:
        i=q['instrument_id']
        if i not in registry or i in prices or q['currency']!='USD' or q['source']!=p['source'] or q['valid'] is not True or moment(q['timestamp'])!=moment(snap['timestamp']):raise ValueError('price evidence')
        prices[i]=number(q['price'],4,True)
    qty={}
    for pos in s['positions']:
        i=pos['instrument_id']
        if i not in registry or pos['issuer_id']!=registry[i] or i in qty or pos['currency']!='USD':raise ValueError('position identity')
        qty[i]=integer(pos['quantity'],True)
    def valid_order(t):
        integer(t['quantity'])
        if t['instrument_id'] not in registry or registry[t['instrument_id']]!=t['issuer_id'] or t['side'] not in ['BUY','SELL'] or t['currency']!='USD' or t['venue']!='SIM-A':raise ValueError('order')
    valid_order(o);seen={o['intent_id']};required=set(qty)|{o['instrument_id']}
    for commitment in s['pending']:
        t=commitment['order'];valid_order(t)
        if t['intent_id'] in seen:raise ValueError('duplicate pending')
        seen.add(t['intent_id']);required.add(t['instrument_id'])
    if not required<=prices.keys():raise TimeoutError('MISSING_MARKET_PRICE')
    def trade(t):
        buy=t['side']=='BUY';q=prices[t['instrument_id']]
        lo=round_units(q*(1-slip),10000,False);hi=round_units(q*(1+slip),10000,True)
        if lo<=0:raise ValueError('bound')
        if t.get('execution_price') is not None and not lo<=number(t['execution_price'],4,True)<=hi:raise ValueError('execution')
        price=hi if buy else lo;g=round_units(t['quantity']*price,100,buy);fee=round_units(fixed+rate*g,100,True)
        loss=fee+(g-t['quantity']*q if buy else t['quantity']*q-g)
        return g,fee,loss,price,lo,hi
    reserved=F(0);losses=F(0);pb={};ps={};pending_spend={}
    for commitment in s['pending']:
        t=commitment['order'];g,f,l,*_=trade(t);losses+=l;i=t['instrument_id']
        if t['side']=='BUY':
            reserved+=g+f;pb[i]=pb.get(i,0)+t['quantity'];mid=commitment['mandate_id'];pending_spend[mid]=pending_spend.get(mid,F(0))+g+f
        else:reserved+=max(F(0),f-g);ps[i]=ps.get(i,0)+t['quantity']
    if reserved>cash or any(n>qty.get(i,0) for i,n in ps.items()):raise ValueError('invalid reservations')
    used={}
    for mid,v in s['spent']:
        if mid in used:raise ValueError('duplicate spend')
        used[mid]=number(v)
    def values(positions):
        out={}
        for i,n in positions.items():j=registry[i];out[j]=out.get(j,F(0))+n*prices[i]
        return out
    def bound(positions):
        out=dict(positions)
        for i,n in pb.items():out[i]=out.get(i,0)+n
        return values(out)
    initial=values(qty);nav=cash+sum(initial.values(),F(0));pre=bound(qty)
    if nav<=0 or nav-losses<=0:raise ValueError('NAV')
    g,f,loss,price,lo,hi=trade(o);buy=o['side']=='BUY'
    post_cash=cash-g-f if buy else cash+g-f;post=dict(qty);i=o['instrument_id'];post[i]=post.get(i,0)+(o['quantity'] if buy else -o['quantity'])
    marked=values(post);post_nav=post_cash+sum(marked.values(),F(0));conservative=post_nav-losses;bounds=bound(post)
    cap=number(m['max_concentration'],6,True);order_cap=number(m['max_order_usd'],2,True);minimum=number(m['minimum_cash_usd'])
    if m['schema_version']==1:cap=min(cap,F(5,100));order_cap=min(order_cap,F(35000));minimum=max(minimum,F(50000))
    cumulative=used.get(m['mandate_id'],F(0))+pending_spend.get(m['mandate_id'],F(0))+(g+f if buy else F(0))
    checks=[('MANDATE_SCOPE',m['agent_id']==o['agent_id'] and m['owner_id']==s['portfolio']['owner_id'] and m['portfolio_id']==s['portfolio']['portfolio_id'] and o['side'] in m['actions'] and i in m['instruments'] and o['issuer_id'] in m['issuers'] and o['venue'] in m['venues']),
            ('ORDER_LIMIT',g<=order_cap),('SHORT_SALE',post[i]>=ps.get(i,0)),('MINIMUM_CASH',post_cash-reserved>=minimum and post_cash>=0),
            ('CUMULATIVE_LIMIT',m.get('max_cumulative_usd') is None or cumulative<=number(m['max_cumulative_usd'],2,True))]
    next_used=used.get(m['mandate_id'],F(0))+(g+f if buy else F(0))
    capacity=s['version']<10**9 and post_cash<10**12 and next_used<10**12 and all(n<=10**9 and n+pb.get(i,0)<=10**9 for i,n in post.items()) and all(post.get(i,0)+n<=10**9 for i,n in pb.items())
    # Independently reconstruct projected spend identities, without application imports.
    if rules_version==2 and buy:
        future_ids=set(used)
        future_ids.update(commitment['mandate_id'] for commitment in s['pending'] if commitment['order']['side']=='BUY')
        future_ids.add(m['mandate_id'])
        capacity=capacity and len(future_ids)<=100
    checks.append(('MODEL_CAPACITY',capacity))
    safe=conservative>0 and all(v<=cap*conservative for v in bounds.values());reducing=False
    if not safe and not buy and m.get('allow_risk_reducing',False) and conservative>0:
        issues=set(pre)|set(bounds)
        reducing=all(bounds.get(j,0)<=cap*conservative or (pre.get(j,0)>cap*(nav-losses) and bounds.get(j,0)/conservative<=pre.get(j,0)/(nav-losses)) for j in issues) and any(pre.get(j,0)>cap*(nav-losses) and bounds.get(j,0)/conservative<pre.get(j,0)/(nav-losses) for j in issues)
    checks.append(('RISK_ISSUER_CONCENTRATION',safe or reducing));reasons=[k for k,ok in checks if not ok]
    spent=dict(used)
    if buy:spent[m['mandate_id']]=spent.get(m['mandate_id'],F(0))+g+f
    return {'verdict':'DENY' if reasons else 'ALLOW','reasons':reasons or (['RISK_REDUCING'] if reducing else ['PERMITTED']),
        'rules':checks,'nav':nav,'cash':post_cash,'available_cash':post_cash-reserved,'reserved_cash':reserved,
        'post_nav':post_nav,'conservative_nav':conservative,'quantities':post,'spent':spent,'issuer_values':marked,'issuer_bounds':bounds,
        'gross':g,'fees':f,'loss':loss,'price':price,'low':lo,'high':hi,'pending_loss':losses,'cumulative':cumulative,
        'pre_cash':cash,'pre_values':initial,'pre_bounds':pre,'pre_conservative_nav':nav-losses}
