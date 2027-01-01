"""Standalone chain/signature/authority/financial replay; no application imports."""
from copy import deepcopy
from fractions import Fraction as F
import hashlib
import re
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from evidence_format import canonical,digest,record_hash,loads
from .finance import calculate,moment,number,integer,decimal


class Rejected(Exception):
    def __init__(self,code,message):self.code,self.message=code,message


def require(ok,code,message):
    if not ok:raise Rejected(code,message)


def unique_rows(rows,key,code,message):
    keys=[key(row) for row in rows]
    require(len(keys)==len(set(keys)),code,message)


def encoded_amount(value):
    require(type(value) is str and re.fullmatch(r'-?(0|[1-9]\d*)(\.\d+)?',value) is not None and len(value)<=512,'UNSUPPORTED_FORMAT','financial values must be exact decimal strings')
    return F(value)


def verify_signature(public_hex,signature,data):
    try:Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(bytes.fromhex(signature),data)
    except Exception:raise Rejected('INVALID_SIGNATURE','Ed25519 verification failed')


def mandate(envelope,trust):
    require(set(envelope)=={'body','signature'},'MANDATE_MISMATCH','approval envelope fields')
    body=envelope['body'];require(set(body)=={'algorithm','key_id','approved_by','approved_at','payload'},'MANDATE_MISMATCH','approval metadata')
    owner=body['approved_by'];kid=body['key_id'];public=trust.get('owners',{}).get(owner,{}).get(kid)
    require(public is not None and body['algorithm']=='Ed25519','INVALID_SIGNATURE','unknown owner signing key')
    require(hashlib.sha256(bytes.fromhex(public)).hexdigest()==kid,'INVALID_SIGNATURE','owner key ID mismatch')
    verify_signature(public,envelope['signature'],b'MANDATE-OS-APPROVAL-v1\x00'+canonical(body))
    m=body['payload'];base={'schema_version','mandate_id','version','owner_id','agent_id','portfolio_id','currency','actions','instruments','issuers','venues','max_concentration','max_order_usd','minimum_cash_usd','allow_leverage','allow_short_selling','effective_at','expires_at'}
    require(type(m['schema_version']) is int and m['schema_version'] in (1,2),'UNSUPPORTED_FORMAT','mandate schema')
    required=base|({'max_cumulative_usd','allow_risk_reducing','asset_classes'} if m['schema_version']==2 else set())
    require(set(m)==required,'MANDATE_MISMATCH','closed mandate fields')
    require(type(m['version']) is int and 1<=m['version']<=2147483647,'MANDATE_MISMATCH','mandate version')
    require(m['owner_id']==owner,'MANDATE_MISMATCH','approval owner mismatch')
    for key in ('mandate_id','owner_id','agent_id','portfolio_id'):require(type(m[key]) is str and re.fullmatch('[A-Z][A-Z0-9-]{0,63}',m[key]) is not None,'MANDATE_MISMATCH','invalid mandate identity')
    require(m['currency']=='USD' and m['allow_leverage'] is False and m['allow_short_selling'] is False,'MANDATE_MISMATCH','unsupported currency/borrowing')
    for field,allowed in [('actions',{'BUY','SELL'}),('instruments',set(trust['registry'])),('issuers',set(trust['registry'].values())),('venues',{'SIM-A'})]:
        values=m[field];require(type(values) is list and bool(values) and len(values)==len(set(values)) and set(values)<=allowed,'MANDATE_MISMATCH','invalid mandate scope')
        require(values==sorted(values),'MANDATE_MISMATCH','noncanonical scope ordering')
    cap=number(m['max_concentration'],6,True);number(m['max_order_usd'],2,True);number(m['minimum_cash_usd'])
    require(cap<=1 and moment(m['effective_at'])<moment(m['expires_at']),'MANDATE_MISMATCH','invalid authority limits/time')
    for field in ('effective_at','expires_at'):require(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ',m[field]) is not None,'MANDATE_MISMATCH','noncanonical mandate time')
    require(moment(body['approved_at'])<moment(m['expires_at']),'MANDATE_MISMATCH','expired approval')
    if m['schema_version']==1:require(m['instruments']==['COMPANY-A'] and m['issuers']==['ISSUER-A'],'MANDATE_MISMATCH','v1 universe')
    else:
        number(m['max_cumulative_usd'],2,True)
        require(type(m['allow_risk_reducing']) is bool and m['asset_classes']==['US_EQUITIES'],'MANDATE_MISMATCH','asset/exception policy')
        require(all(trust['registry'][i] in m['issuers'] for i in m['instruments']),'MANDATE_MISMATCH','issuer authority contradiction')
    return m


def normalized_order(p,registry):
    fields={'intent_id','portfolio_id','agent_id','mandate_id','mandate_version','instrument_id','issuer_id','side','quantity','minimum_price','maximum_price','expires_at','authorization_id','order_type','venue','currency'}
    require(type(p) is dict and set(p)==fields,'TRANSACTION_MISMATCH','executable fields')
    integer(p['quantity']);require(type(p['mandate_version']) is int and 1<=p['mandate_version']<=2147483647,'TRANSACTION_MISMATCH','mandate version')
    require(p['instrument_id'] in registry and registry[p['instrument_id']]==p['issuer_id'],'TRANSACTION_MISMATCH','issuer identity')
    require(p['side'] in ['BUY','SELL'] and p['venue']=='SIM-A' and p['currency']=='USD' and p['order_type']=='LIMIT','TRANSACTION_MISMATCH','unsupported execution')
    require(number(p['minimum_price'],4,True)<=number(p['maximum_price'],4,True),'TRANSACTION_MISMATCH','execution bounds')
    moment(p['expires_at'])
    for key in ['minimum_price','maximum_price']:require(p[key]==f"{__import__('decimal').Decimal(p[key]):.4f}",'TRANSACTION_MISMATCH','noncanonical execution price')
    return p


class Replay:
    def __init__(self,portfolio,trust):
        self.portfolio,self.trust=portfolio,trust;self.registry=trust['registry'];self.state=None;self.market=None;self.policy=None;self.fees=F(0)
        self.mandates={};self.status={};self.current={};self.orders={};self.keys={};self.states={};self.bindings={};self.pending={};self.decisions={};self.auth={};self.closed={};self.outcomes={};self.fills=set();self.request=None;self.decision_count=0
        self.event_ids=set();self.last_event_id=0

    def market_equal(self,a,b):
        def items(s):return {p['instrument_id']:(F(p['price']),moment(p['timestamp']),p['source'],p['currency'],p['valid']) for p in s['prices']}
        unique_rows(a['prices'],lambda p:p['instrument_id'],'STATE_MISMATCH','duplicate market quote')
        unique_rows(b['prices'],lambda p:p['instrument_id'],'STATE_MISMATCH','duplicate replay market quote')
        return a['snapshot_id']==b['snapshot_id'] and moment(a['timestamp'])==moment(b['timestamp']) and items(a)==items(b) and len(a['prices'])==len(b['prices'])

    def key(self,i):return (i['mandate_id'],i['mandate_version'])

    def authority(self,i,owner,when):
        key=self.key(i);m=self.mandates.get(key)
        if m is None:return 'MANDATE_UNKNOWN'
        if (owner,i['agent_id'],i['portfolio_id'])!=(m['owner_id'],m['agent_id'],m['portfolio_id']):return 'MANDATE_SCOPE'
        status=self.status.get(key)
        if status!='ACTIVE':return 'MANDATE_'+status if status else 'MANDATE_INVALID_STATE'
        if self.current.get((owner,i['agent_id'],i['portfolio_id']))!=key:return 'MANDATE_SUPERSEDED'
        if when<moment(m['effective_at']):return 'MANDATE_NOT_EFFECTIVE'
        if when>=moment(m['expires_at']):return 'MANDATE_EXPIRED'
        return 'ACTIVE'

    def financial_equal(self,s,expected_version=None):
        require(self.state is not None,'INCOMPLETE_EVIDENCE','missing authenticated bootstrap')
        require(s['portfolio']==self.state['portfolio'],'STATE_MISMATCH','portfolio scope')
        require(F(s['cash']['total'])==F(self.state['cash']['total']) and s['cash']['currency']=='USD','STATE_MISMATCH','cash differs from replay')
        unique_rows(s['positions'],lambda p:p['instrument_id'],'STATE_MISMATCH','duplicate holdings')
        unique_rows(s['spent'],lambda p:p[0],'STATE_MISMATCH','duplicate cumulative spending')
        require({p['instrument_id']:(p['issuer_id'],p['quantity'],p['currency']) for p in s['positions']}=={p['instrument_id']:(p['issuer_id'],p['quantity'],p['currency']) for p in self.state['positions']},'STATE_MISMATCH','holdings differ from replay')
        require({k:F(v) for k,v in s['spent']}=={k:F(v) for k,v in self.state['spent']},'STATE_MISMATCH','cumulative spending differs')
        require(s['version']==(self.state['version'] if expected_version is None else expected_version),'STATE_MISMATCH','state version')
        require(moment(s['valuation_timestamp'])==moment(self.state['valuation_timestamp']),'STATE_MISMATCH','valuation time')

    def check_view(self,v,skip_result=None):
        require(v is not None,'INCOMPLETE_EVIDENCE','missing portfolio snapshot');self.financial_equal(v['state'])
        require(v['state']['pending']==[],'STATE_MISMATCH','persisted state pending must be empty; reservations are separate')
        unique_rows(v['reservations'],lambda x:x['intent_id'],'STATE_MISMATCH','duplicate reservations')
        unique_rows(v['transactions'],lambda x:x['intent_id'],'TRANSACTION_MISMATCH','duplicate transaction rows')
        require(F(v['fees_total'])==self.fees,'STATE_MISMATCH','fees total')
        require({x['intent_id'] for x in v['reservations']}==set(self.pending),'STATE_MISMATCH','reservation identity')
        require(self.market_equal(v['market'],self.market),'STATE_MISMATCH','snapshot market')
        require(v['policy']['source']==self.policy['source'] and v['policy']['max_quote_age_seconds']==self.policy['max_quote_age_seconds'] and all(F(v['policy'][k])==F(self.policy[k]) for k in ('fixed_fee','fee_rate','slippage')),'STATE_MISMATCH','snapshot policy')
        for row in v['reservations']:
            iid=row['intent_id'];i=self.orders[iid];proof=self.bindings[iid];ref,_=self.decisions[(iid,'PROPOSE')]
            cash=ref['gross']+ref['fees'] if i['side']=='BUY' else max(F(0),ref['fees']-ref['gross'])
            require(F(row['reserved_cash'])==cash and row['reserved_shares']==(i['quantity'] if i['side']=='SELL' else 0),'STATE_MISMATCH','reservation amount')
            require(row['mandate_id']==i['mandate_id'] and row['state_version']==proof['material']['state_version'] and row['snapshot_digest']==proof['material']['snapshot_digest'] and moment(row['expires_at'])==moment(proof['expires_at']),'STATE_MISMATCH','reservation proof')
            mark=next(q['price'] for q in proof['snapshot']['prices'] if q['instrument_id']==i['instrument_id'])
            require(F(row['issuer_value'])==i['quantity']*F(mark),'STATE_MISMATCH','reserved issuer value')
            stored=loads(row['order_json']);require(all(stored[k]==i[k] for k in ('intent_id','instrument_id','issuer_id','side','quantity','venue','currency')),'TRANSACTION_MISMATCH','reserved order')
        rows={x['intent_id']:x for x in v['transactions']}
        require(set(rows)==set(self.orders),'INCOMPLETE_EVIDENCE','transaction references incomplete')
        for iid,row in rows.items():
            require(loads(row['payload'])==self.orders[iid] and row['digest']==digest(self.orders[iid]) and row['status']==self.states[iid],'TRANSACTION_MISMATCH','transaction identity/status')
            require(row['idempotency_key']==self.keys[iid],'TRANSACTION_MISMATCH','idempotency key')
            if iid in self.bindings:require(row['binding']==self.bindings[iid]['binding'],'TRANSACTION_MISMATCH','authorization binding')
            if iid in self.outcomes and iid!=skip_result:require(loads(row['result'])==self.outcomes[iid],'TRANSACTION_MISMATCH','stored outcome modified')
        require({iid for iid,st in self.states.items() if st=='COMMITTED'}==self.fills,'INCOMPLETE_EVIDENCE','missing or duplicate committed fill')

    def apply(self,b):
        kind=b['kind'];d=b['data'];now=moment(b['time'])
        if kind=='MANDATE_EVENT':
            m=mandate(d['approval'],self.trust);key=(m['mandate_id'],m['version']);scope=(m['owner_id'],m['agent_id'],m['portfolio_id'])
            require(m['portfolio_id']==self.portfolio and key==(d['mandate_id'],d['version']),'MANDATE_MISMATCH','lifecycle binding')
            require(now>=moment(d['approval']['body']['approved_at']),'MANDATE_MISMATCH','lifecycle predates approval')
            if key in self.mandates:require(self.mandates[key]==m,'MANDATE_MISMATCH','approved version was modified')
            self.mandates[key]=m
            if d['status']=='ACTIVE':
                prior=self.current.get(scope)
                require((prior is None and m['version']==1) or (prior is not None and prior[0]==key[0] and key[1]==prior[1]+1 and self.status[prior]=='SUPERSEDED'),'MANDATE_MISMATCH','version activation order')
                self.current[scope]=key
            else:require(d['status'] in ('REVOKED','SUPERSEDED') and self.status.get(key)=='ACTIVE','MANDATE_MISMATCH','invalid lifecycle change')
            self.status[key]=d['status'];return
        if kind=='BOOTSTRAP':
            require(self.state is None,'STATE_MISMATCH','duplicate bootstrap');self.state=deepcopy(d['state']);self.market=d['market'];self.policy=d['policy'];self.fees=F(d['fees_total'])
            require(not d['transactions'] and not d['reservations'] and not self.state['pending'],'INCOMPLETE_EVIDENCE','bootstrap must precede transactions')
            require(self.state['portfolio']['portfolio_id']==self.portfolio,'STATE_MISMATCH','bootstrap cross-portfolio substitution')
            number(self.state['cash']['total']);integer(self.state['version'],True)
            require(self.state['cash']['currency']=='USD' and self.state['portfolio']['base_currency']=='USD','UNSUPPORTED_FORMAT','bootstrap currency')
            positions=self.state['positions'];quotes=self.market['prices']
            require(len(positions)<=50 and len(quotes)<=50 and len({x['instrument_id'] for x in positions})==len(positions) and len({x['instrument_id'] for x in quotes})==len(quotes),'STATE_MISMATCH','bootstrap duplicates/size')
            unique_rows(self.state['spent'],lambda p:p[0],'STATE_MISMATCH','duplicate bootstrap cumulative spending')
            for mandate_id,amount in self.state['spent']:
                require(type(mandate_id) is str and re.fullmatch('[A-Z][A-Z0-9-]{0,63}',mandate_id) is not None,'STATE_MISMATCH','invalid bootstrap spending identity')
                number(amount)
            prices={q['instrument_id']:number(q['price'],4,True) for q in quotes}
            require(all(q['instrument_id'] in self.registry and q['source']==self.policy['source'] and q['currency']=='USD' and q['valid'] is True and moment(q['timestamp'])==moment(self.market['timestamp']) for q in quotes),'STATE_MISMATCH','bootstrap market evidence')
            for pos in positions:
                integer(pos['quantity'],True)
                require(pos['instrument_id'] in prices and self.registry[pos['instrument_id']]==pos['issuer_id'] and pos['currency']=='USD','STATE_MISMATCH','bootstrap position mapping')
            require(F(self.state['cash']['total'])+sum(x['quantity']*prices[x['instrument_id']] for x in positions)>0,'FINANCIAL_MISMATCH','nonpositive initial NAV')
            return
        require(self.state is not None,'INCOMPLETE_EVIDENCE','history starts without bootstrap')
        if kind=='MARKET':
            require(d['state_version']==self.state['version']+1,'STATE_MISMATCH','market version')
            unique_rows(d['snapshot']['prices'],lambda p:p['instrument_id'],'STATE_MISMATCH','duplicate market quote')
            self.state['version']+=1;self.market=d['snapshot'];self.state['valuation_timestamp']=self.market['timestamp'];return
        if kind=='REQUEST':
            normalized_order(d['intent'],self.registry);require(d['digest']==digest(d['intent']),'TRANSACTION_MISMATCH','intent digest')
            self.request=d;return
        if kind=='AUTHORITY':
            code=self.authority(d['intent'],d['owner_id'],now)
            require(code==d['claimed'],'MANDATE_MISMATCH','recorded authority does not follow signed history')
            self.auth[d['intent']['intent_id']]=code;return
        if kind=='DECISION':
            i=d['intent'];iid=i['intent_id'];normalized_order(i,self.registry)
            require(self.authority(i,d['owner_id'],now)=='ACTIVE','MANDATE_MISMATCH','risk decision under invalid authority')
            m=self.mandates[self.key(i)];require(d['mandate_digest']==digest(m),'MANDATE_MISMATCH','decision mandate digest')
            version=self.state['version']-1 if d['phase']=='FINAL' else self.state['version'];self.financial_equal(d['state'],version)
            expected=set(self.pending)-({iid} if d['phase']!='PROPOSE' else set())
            unique_rows(d['state']['pending'],lambda x:x['order']['intent_id'],'STATE_MISMATCH','duplicate pending commitments')
            got={x['order']['intent_id']:x for x in d['state']['pending']}
            require(set(got)==expected,'STATE_MISMATCH','pending commitments omitted/substituted')
            for pid in expected:
                p=self.orders[pid];o=got[pid]['order'];require(got[pid]['mandate_id']==p['mandate_id'] and all(o[k]==p[k] for k in ('intent_id','instrument_id','issuer_id','side','quantity','venue','currency')),'TRANSACTION_MISMATCH','pending economics')
            require(self.market_equal(d['market'],self.market),'STATE_MISMATCH','market snapshot substituted')
            # Bootstrap JSON preserves Decimal scale, typed decision wire normalizes it.
            require(d['policy']['source']==self.policy['source'] and d['policy']['max_quote_age_seconds']==self.policy['max_quote_age_seconds'] and all(F(d['policy'][k])==F(self.policy[k]) for k in ('fixed_fee','fee_rate','slippage')),'STATE_MISMATCH','execution policy substituted')
            ref=calculate(m,d['state'],d['market'],i,d['policy'],now,self.registry,rules_version=b['schema_version'])
            require(ref['verdict']==d['verdict'] and ref['reasons']==d['reasons'],'FINANCIAL_MISMATCH','independent decision/reason mismatch')
            if 'nav' in ref:
                mapping={'nav':'nav','order_gross':'gross','fees':'fees','nav_loss':'loss','pre_total_cash':'pre_cash','pre_reserved_cash':'reserved_cash','pre_available_cash':None,'pending_nav_loss':'pending_loss','cumulative_obligation':'cumulative','bounded_execution_price':'price','minimum_execution_price':'low','maximum_execution_price':'high'}
                for actual,key in mapping.items():
                    expected_value=ref['pre_cash']-ref['reserved_cash'] if key is None else ref[key]
                    require(encoded_amount(d['calculations'][actual])==expected_value,'FINANCIAL_MISMATCH','recorded calculation '+actual)
                calc=d['calculations'];quote=F(next(q['price'] for q in d['market']['prices'] if q['instrument_id']==i['instrument_id']))
                for field,expected_value in [('valuation_price',quote),('expected_execution_price',quote),('order_cash_obligation',ref['gross']+ref['fees'] if i['side']=='BUY' else ref['fees'])]:require(F(calc[field])==expected_value,'FINANCIAL_MISMATCH','recorded '+field)
                for field,expected_key in [('pre_issuer_values','pre_values'),('pre_issuer_bounds','pre_bounds')]:require({k:F(v) for k,v in calc[field].items()}==ref[expected_key],'FINANCIAL_MISMATCH','pre issuer aggregation')
                for field,values,denominator in [('pre_exposure',ref['pre_values'],ref['nav']),('post_exposure',ref['issuer_values'],ref['post_nav']),('conservative_exposure',ref['issuer_bounds'],ref['conservative_nav'])]:
                    expected_ratios={k:decimal(v/denominator) for k,v in values.items()} if denominator>0 else {}
                    require(calc[field]==expected_ratios,'FINANCIAL_MISMATCH','reported exposure ratio '+field)
                expected_marks={p['instrument_id']:(self.registry[p['instrument_id']],p['quantity'],F(next(q['price'] for q in d['market']['prices'] if q['instrument_id']==p['instrument_id']))) for p in d['state']['positions']}
                unique_rows(calc['marked_positions'],lambda x:x[0],'FINANCIAL_MISMATCH','duplicate marked positions')
                require(len(calc['marked_positions'])==len(expected_marks),'FINANCIAL_MISMATCH','marked positions missing')
                for instrument,issuer,q,mark,value in calc['marked_positions']:
                    require((issuer,q,F(mark))==expected_marks[instrument] and F(value)==q*F(mark),'FINANCIAL_MISMATCH','position valuation')
                projected=d['projected'];require(projected is not None,'INCOMPLETE_EVIDENCE','missing projection')
                for field in ('quantities','spent','issuer_values','issuer_bounds'):
                    unique_rows(projected[field],lambda x:x[0],'FINANCIAL_MISMATCH','duplicate projected '+field)
                for k,expected_key in [('total_cash','cash'),('reserved_cash','reserved_cash'),('available_cash','available_cash'),('nav','post_nav'),('conservative_nav','conservative_nav')]:require(encoded_amount(projected[k])==ref[expected_key],'FINANCIAL_MISMATCH','projected '+k)
                require(dict(projected['quantities'])==ref['quantities'] and {k:F(v) for k,v in projected['spent']}==ref['spent'],'FINANCIAL_MISMATCH','projected holdings/usage')
                for k,expected_key in [('issuer_values','issuer_values'),('issuer_bounds','issuer_bounds')]:require({j:F(v) for j,v in projected[k]}==ref[expected_key],'FINANCIAL_MISMATCH','issuer aggregation')
                require(projected['state_version']==d['state']['version']+1 and d['rules']==[[k,ok] for k,ok in ref['rules']],'FINANCIAL_MISMATCH','rules/state version')
            else:require(d['projected'] is None and not d['calculations'],'FINANCIAL_MISMATCH','invalid evidence has a projection')
            self.decisions[(iid,d['phase'])]=(ref,now);self.decision_count+=1;return
        if kind=='BINDING':
            iid=d['intent_id'];i=self.orders[iid];material=d['material']
            require(digest(material)==d['binding'] and material['intent_digest']==digest(i) and material['mandate_digest']==digest(self.mandates[self.key(i)]),'TRANSACTION_MISMATCH','authorization material/digest')
            require(material['state_version']==self.state['version'] and material['snapshot_digest']==digest(d['snapshot']),'TRANSACTION_MISMATCH','authorization state/quote binding')
            require(self.market_equal(d['snapshot'],self.market),'TRANSACTION_MISMATCH','binding quotes not the evaluated snapshot')
            require(d['order']==i and type(material['nonce']) is str and re.fullmatch('[0-9a-f]{32}',material['nonce']) is not None,'TRANSACTION_MISMATCH','binding exact order/nonce')
            require(now<moment(d['expires_at'])<=min(moment(i['expires_at']),moment(self.mandates[self.key(i)]['expires_at'])),'TRANSACTION_MISMATCH','reservation validity')
            self.bindings[iid]=d;return
        if kind=='CLOSE':
            iid=d['intent_id'];i=self.orders[iid];reason=d['reason'];allowed=False
            if reason=='OWNER_OR_AGENT_CANCELLED':allowed=d['status']=='CANCELLED'
            elif reason=='RESERVATION_EXPIRED':allowed=iid in self.bindings and now>=moment(self.bindings[iid]['expires_at'])
            elif reason.startswith('MANDATE_'):allowed=reason==self.authority(i,self.state['portfolio']['owner_id'],now) and reason!='ACTIVE'
            elif reason=='ORDER_EXPIRED':allowed=now>=moment(i['expires_at'])
            else:
                phase='PROPOSE' if d['status']=='DENIED' else 'EXECUTE';ref,_=self.decisions[(iid,phase)]
                allowed=(ref['verdict']!='ALLOW' and reason==ref['reasons'][0]) or (ref['verdict']=='ALLOW' and reason=='EXECUTION_PRICE_BOUND' and not F(i['minimum_price'])<=ref['price']<=F(i['maximum_price']))
            require(allowed,'FINANCIAL_MISMATCH','unsupported recorded rejection/cancellation reason')
            self.closed[iid]=d;return
        if kind=='EVENT':
            st=d['event_kind'];iid=d['intent_id'];i=d['order']
            require(type(d['event_id']) is int and d['event_id']>self.last_event_id and d['event_id'] not in self.event_ids,'TRANSACTION_MISMATCH','event reference/order')
            self.event_ids.add(d['event_id']);self.last_event_id=d['event_id']
            if st=='PROPOSED':
                normalized_order(i,self.registry);require(iid not in self.orders and self.request is not None and i==self.request['intent'],'TRANSACTION_MISMATCH','missing/duplicate original intent')
                require(all(i['authorization_id']!=old['authorization_id'] for old in self.orders.values()),'TRANSACTION_MISMATCH','authorization reused')
                require(all(old['agent_id']!=i['agent_id'] or self.keys[k]!=self.request['key'] for k,old in self.orders.items()),'TRANSACTION_MISMATCH','idempotency key reused')
                self.orders[iid]=i;self.keys[iid]=self.request['key'];self.states[iid]=st
            elif st=='FILL':
                require(d['state_version']==self.state['version'],'STATE_MISMATCH','fill event version')
                self.fill(iid,d['data']);return
            else:
                previous=self.states.get(iid);graph={'PROPOSED':{'VALIDATING'},'VALIDATING':{'DENIED','EXPIRED','AUTHORIZED'},'AUTHORIZED':{'RESERVED'},'RESERVED':{'EXECUTING','FAILED','CANCELLED','EXPIRED'},'EXECUTING':{'COMMITTED'}}
                require(st in graph.get(previous,set()) and self.orders[iid]==i,'TRANSACTION_MISMATCH','invalid transaction transition/order')
                if st=='AUTHORIZED':require(self.decisions[(iid,'PROPOSE')][0]['verdict']=='ALLOW','FINANCIAL_MISMATCH','authorization without risk ALLOW')
                if st=='RESERVED':
                    require(iid in self.bindings,'INCOMPLETE_EVIDENCE','reservation without binding');self.pending[iid]=i;self.state['version']+=1
                if st in ('FAILED','CANCELLED','EXPIRED','DENIED'):require(iid in self.closed,'INCOMPLETE_EVIDENCE','terminal missing decision')
                if st in ('FAILED','CANCELLED','EXPIRED') and iid in self.pending:self.pending.pop(iid);self.state['version']+=1
                if st=='COMMITTED':
                    require(iid in self.pending and self.decisions[(iid,'EXECUTE')][0]['verdict']=='ALLOW','INCOMPLETE_EVIDENCE','commit missing reservation/risk');self.pending.pop(iid);self.state['version']+=1
                self.states[iid]=st
            require(d['state_version']==self.state['version'],'STATE_MISMATCH','event version');return
        if kind in ('OUTCOME','CALL_RESULT','SNAPSHOT'):
            self.check_view(d if kind=='SNAPSHOT' else d['view'],d['intent_id'] if kind=='OUTCOME' else None)
            if kind=='OUTCOME':
                iid=d['intent_id'];require(d['result']['status']==self.states[iid],'TRANSACTION_MISMATCH','outcome status');self.outcomes[iid]=d['result']
            if kind=='CALL_RESULT' and d['result']['status'] in ('COMMITTED','RESERVED','FAILED','CANCELLED','EXPIRED','DENIED') and 'intent_id' in d['result']:
                require(d['result']==self.outcomes[d['result']['intent_id']],'TRANSACTION_MISMATCH','call result differs from durable outcome')
            return
        if kind=='INVALID_REQUEST':
            # Invalid non-wire Python input is tagged rather than converted to floats.
            try:
                normalized_order(d['raw'],self.registry)
                valid=d.get('input_type')=='ExecutableIntent' and d['raw']['portfolio_id']==self.portfolio and d['raw']['agent_id']==d.get('expected_agent')
            except Exception:valid=False
            require(not valid,'TRANSACTION_MISMATCH','valid executable was recorded as malformed');return
        raise Rejected('UNSUPPORTED_FORMAT','unknown evidence record kind '+kind)

    def fill(self,iid,data):
        require(iid not in self.fills and self.states.get(iid)=='COMMITTED','TRANSACTION_MISMATCH','duplicate/invalid fill')
        require((iid,'FINAL') in self.decisions,'INCOMPLETE_EVIDENCE','fill lacks final revalidation')
        ref,when=self.decisions[(iid,'FINAL')];i=self.orders[iid]
        require(ref['verdict']=='ALLOW' and self.authority(i,self.state['portfolio']['owner_id'],when)=='ACTIVE','FINANCIAL_MISMATCH','unauthorized fill')
        require(moment(data['authorization_time'])==when and when<moment(self.bindings[iid]['expires_at']),'TRANSACTION_MISMATCH','fill validity point')
        require(data['binding']==self.bindings[iid]['binding'] and data['intent_digest']==digest(i) and data['mandate_digest']==digest(self.mandates[self.key(i)]),'TRANSACTION_MISMATCH','fill authority binding')
        require(data['quantity']==i['quantity'] and data['side']==i['side'] and data['evaluated_state_version']==self.state['version']-1,'TRANSACTION_MISMATCH','fill quantity/version')
        for k,expected in [('cash_before',F(self.state['cash']['total'])),('cash_after',ref['cash']),('gross',ref['gross']),('fees',ref['fees']),('execution_price',ref['price']),('nav_before',ref['nav']),('nav_after',ref['post_nav'])]:require(F(data[k])==expected,'FINANCIAL_MISMATCH','fill '+k)
        require(F(i['minimum_price'])<=ref['price']<=F(i['maximum_price']),'FINANCIAL_MISMATCH','fill outside intent bound')
        self.state['cash']['total']=decimal(ref['cash']);self.state['positions']=[{'instrument_id':j,'issuer_id':self.registry[j],'quantity':q,'currency':'USD'} for j,q in sorted(ref['quantities'].items())]
        self.state['spent']=[[j,decimal(v)] for j,v in sorted(ref['spent'].items())];self.fees+=ref['fees'];self.fills.add(iid)


def verify(bundle,trust,checkpoint=None,strict=True):
    start=time.perf_counter();chain_start=start
    try:
        if type(bundle) is dict and 'schema_version' not in bundle and any(k in bundle for k in ('attack_id','initial_nav','verification')):
            raise Rejected('INCOMPLETE_EVIDENCE','legacy diagnostic lacks complete native chain, binding nonce and separately trusted checkpoint; cannot invent historical evidence')
        require(type(bundle) is dict and set(bundle)=={'schema_version','stream_id','portfolio_id','records','checkpoint'} and type(bundle['schema_version']) is int and bundle['schema_version']==1,'UNSUPPORTED_FORMAT','bundle schema')
        if checkpoint is None:raise Rejected('INCONCLUSIVE','separately retained checkpoint required')
        cp=checkpoint['body'];require(type(cp['schema_version']) is int and cp['schema_version']==1 and cp['algorithm']=='Ed25519' and type(cp['sequence']) is int and cp['sequence']>0,'INVALID_CHECKPOINT','checkpoint algorithm/version')
        require(set(cp)=={'schema_version','algorithm','key_id','stream_id','portfolio_id','sequence','head_hash','created_at'},'INVALID_CHECKPOINT','checkpoint fields')
        pub=trust.get('audit_keys',{}).get(cp['key_id']);require(pub is not None,'INVALID_CHECKPOINT','audit key is not independently trusted')
        require(hashlib.sha256(bytes.fromhex(pub)).hexdigest()==cp['key_id'],'INVALID_CHECKPOINT','audit key identity')
        verify_signature(pub,checkpoint['signature'],b'MANDATE-OS-CHECKPOINT-v1\x00'+canonical(cp));moment(cp['created_at'])
        require(bundle['checkpoint']==checkpoint and cp['stream_id']==bundle['stream_id'] and cp['portfolio_id']==bundle['portfolio_id'],'INVALID_CHECKPOINT','checkpoint scope/substitution')
        require(type(bundle['records']) is list and len(bundle['records'])==cp['sequence'],'INCOMPLETE_EVIDENCE','trusted checkpoint record count not present')
        previous='0'*64;decision_version=1
        for seq,record in enumerate(bundle['records'],1):
            b=record['body'];require(set(record)=={'body','previous_hash','hash'} and set(b)=={'schema_version','stream_id','portfolio_id','sequence','kind','time','data'},'UNSUPPORTED_FORMAT','audit fields')
            v=b['schema_version']
            require(type(v) is int and (v==1 or v==2 and b['kind']=='DECISION'),'UNSUPPORTED_FORMAT','record version')
            if b['kind']=='DECISION':
                require(v>=decision_version,'UNSUPPORTED_FORMAT','risk decision version downgrade')
                decision_version=v
            require(type(b['sequence']) is int and b['sequence']==seq and b['stream_id']==bundle['stream_id'] and b['portfolio_id']==bundle['portfolio_id'],'INVALID_HASH_CHAIN','record identity/order/scope')
            require(record['previous_hash']==previous and record['hash']==record_hash(b,previous),'INVALID_HASH_CHAIN','broken chain/hash')
            previous=record['hash']
        require(previous==cp['head_hash'],'INVALID_CHECKPOINT','head not committed by retained checkpoint')
        chain_seconds=time.perf_counter()-chain_start;replay_start=time.perf_counter();replay=Replay(bundle['portfolio_id'],trust)
        for record in bundle['records']:replay.apply(record['body'])
        require(bundle['records'][-1]['body']['kind']=='SNAPSHOT','INCOMPLETE_EVIDENCE','no committed final snapshot')
        require(replay.state is not None,'INCOMPLETE_EVIDENCE','no replay baseline')
        marks={q['instrument_id']:F(q['price']) for q in replay.market['prices']};issuer_values={}
        for p in replay.state['positions']:
            j=replay.registry[p['instrument_id']];issuer_values[j]=issuer_values.get(j,F(0))+p['quantity']*marks[p['instrument_id']]
        final_nav=F(replay.state['cash']['total'])+sum(issuer_values.values(),F(0))
        return {'verdict':'VERIFIED','records':len(bundle['records']),'decisions':replay.decision_count,'fills':len(replay.fills),
                'final_cash':replay.state['cash']['total'],'final_version':replay.state['version'],
                'final_nav':decimal(final_nav),'issuer_exposure':{j:decimal(v/final_nav) for j,v in issuer_values.items()} if final_nav>0 else {},
                'chain_seconds':chain_seconds,'replay_seconds':time.perf_counter()-replay_start,'total_seconds':time.perf_counter()-start}
    except Rejected as e:return {'verdict':e.code,'message':e.message,'total_seconds':time.perf_counter()-start}
    except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError,RecursionError) as e:
        return {'verdict':'UNSUPPORTED_FORMAT','message':'malformed or incomplete value: '+type(e).__name__,'total_seconds':time.perf_counter()-start}
