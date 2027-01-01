"""M3: the single durable all-or-nothing simulated financial-effect boundary."""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager,closing
from dataclasses import asdict,dataclass,replace
from datetime import datetime,timedelta
from decimal import Decimal as D,localcontext
from pathlib import Path
from .authority import canonical
from .schema import timestamp,utc,stamp
from .lifecycle import digest,initialize,AuthorityReader
from .risk import (Portfolio,PortfolioState,CashBalance,Position,MarketPrice,MarketSnapshot,
                   OrderIntent,PendingCommitment,RiskLimit,evaluate_risk,valid_order,amount,identity)
from .universe import REGISTRY
from . import vault

TERMINAL={'COMMITTED','DENIED','FAILED','CANCELLED','EXPIRED'}
TRANSITIONS={'PROPOSED':{'VALIDATING'},'VALIDATING':{'DENIED','AUTHORIZED','EXPIRED'},
             'AUTHORIZED':{'RESERVED'},'RESERVED':{'EXECUTING','FAILED','CANCELLED','EXPIRED'},
             'EXECUTING':{'COMMITTED'}}


@dataclass(frozen=True)
class ExecutableIntent:
    intent_id: str
    portfolio_id: str
    agent_id: str
    mandate_id: str
    mandate_version: int
    instrument_id: str
    issuer_id: str
    side: str
    quantity: int
    minimum_price: str
    maximum_price: str
    expires_at: str
    authorization_id: str
    order_type: str = 'LIMIT'
    venue: str = 'SIM-A'
    currency: str = 'USD'

    def normalized(self):
        if type(self) is not ExecutableIntent:raise ValueError('intent type')
        p=asdict(self)
        for key in ('intent_id','portfolio_id','agent_id','mandate_id','authorization_id'):identity(p[key])
        if type(self.mandate_version) is not int or not 1<=self.mandate_version<=2147483647:
            raise ValueError('mandate version')
        if self.order_type!='LIMIT':raise ValueError('unsupported order type')
        for key in ('minimum_price','maximum_price'):
            if type(p[key]) is not str or len(p[key])>20:raise ValueError('price encoding')
            value=D(p[key]);amount(value,4,True);p[key]=format(value,'.4f')
        if D(p['minimum_price'])>D(p['maximum_price']):raise ValueError('price interval')
        timestamp(self.expires_at);valid_order(self.risk_order())
        return p

    @classmethod
    def from_payload(cls,payload):
        if type(payload) is not dict or set(payload)!=set(cls.__dataclass_fields__):raise ValueError('closed order schema')
        obj=cls(**payload);obj.normalized();return obj

    def risk_order(self):
        return OrderIntent(self.intent_id,self.instrument_id,self.issuer_id,self.side,self.quantity,self.venue,self.currency)


def pack(value):return json.dumps(value,sort_keys=True,separators=(',',':'),default=str,allow_nan=False)


def state_json(s):
    if s.pending:raise ValueError('M3 reservations must be created through the executor')
    return pack(asdict(s))


def state_load(text):
    p=json.loads(text)
    return PortfolioState(Portfolio(**p['portfolio']),CashBalance(D(p['cash']['total']),p['cash']['currency']),
        tuple(Position(**x) for x in p['positions']),(),tuple((mid,D(v)) for mid,v in p['spent']),
        p['version'],datetime.fromisoformat(p['valuation_timestamp']))


def market_load(text):
    p=json.loads(text)
    return MarketSnapshot(p['snapshot_id'],datetime.fromisoformat(p['timestamp']),
        tuple(MarketPrice(x['instrument_id'],D(x['price']),datetime.fromisoformat(x['timestamp']),x['source'],x['currency'],x['valid']) for x in p['prices']))


def policy_load(text):
    p=json.loads(text)
    return RiskLimit(p['max_quote_age_seconds'],p['source'],D(p['fixed_fee']),D(p['fee_rate']),D(p['slippage']))


def initialize_transactions(path):
    initialize(path)
    c=sqlite3.connect(path)
    try:
        c.executescript('''
        PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS financial_portfolios(
          portfolio_id TEXT PRIMARY KEY,state_json TEXT NOT NULL,market_json TEXT NOT NULL,
          policy_json TEXT NOT NULL,fees_total TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS transactions(
          intent_id TEXT PRIMARY KEY,portfolio_id TEXT NOT NULL,agent_id TEXT NOT NULL,
          idempotency_key TEXT NOT NULL,authorization_id TEXT NOT NULL UNIQUE,
          payload TEXT NOT NULL,digest TEXT NOT NULL,status TEXT NOT NULL,
          binding TEXT, result TEXT NOT NULL,
          UNIQUE(portfolio_id,agent_id,idempotency_key));
        CREATE TABLE IF NOT EXISTS reservations(
          intent_id TEXT PRIMARY KEY REFERENCES transactions(intent_id),
          portfolio_id TEXT NOT NULL,expires_at TEXT NOT NULL,mandate_id TEXT NOT NULL,
          order_json TEXT NOT NULL,reserved_cash TEXT NOT NULL,reserved_shares INTEGER NOT NULL,
          issuer_value TEXT NOT NULL,state_version INTEGER NOT NULL,snapshot_digest TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS transaction_events(
          sequence INTEGER PRIMARY KEY,intent_id TEXT,portfolio_id TEXT NOT NULL,
          kind TEXT NOT NULL,state_version INTEGER NOT NULL,event_time TEXT NOT NULL,data TEXT NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS one_fill_per_intent ON transaction_events(intent_id) WHERE kind='FILL';
        CREATE TRIGGER IF NOT EXISTS immutable_intent BEFORE UPDATE OF
          intent_id,portfolio_id,agent_id,idempotency_key,authorization_id,payload,digest,binding ON transactions
          WHEN OLD.binding IS NOT NULL OR NEW.payload!=OLD.payload OR NEW.digest!=OLD.digest
          BEGIN SELECT RAISE(ABORT,'immutable executable identity'); END;
        CREATE TRIGGER IF NOT EXISTS valid_transaction_transition BEFORE UPDATE OF status ON transactions
          WHEN NOT ((OLD.status='PROPOSED' AND NEW.status='VALIDATING')
            OR (OLD.status='VALIDATING' AND NEW.status IN ('DENIED','AUTHORIZED','EXPIRED'))
            OR (OLD.status='AUTHORIZED' AND NEW.status='RESERVED')
            OR (OLD.status='RESERVED' AND NEW.status IN ('EXECUTING','FAILED','CANCELLED','EXPIRED'))
            OR (OLD.status='EXECUTING' AND NEW.status='COMMITTED'))
          BEGIN SELECT RAISE(ABORT,'invalid transaction transition'); END;
        CREATE TRIGGER IF NOT EXISTS append_only_transaction_events_update BEFORE UPDATE ON transaction_events
          BEGIN SELECT RAISE(ABORT,'append only event'); END;
        CREATE TRIGGER IF NOT EXISTS append_only_transaction_events_delete BEFORE DELETE ON transaction_events
          BEGIN SELECT RAISE(ABORT,'append only event'); END;
        ''')
        vault.initialize(c)
    finally:c.close()


@contextmanager
def write_connection(path,timeout):
    c=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True,timeout=timeout,isolation_level=None)
    c.row_factory=sqlite3.Row
    try:
        c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA synchronous=FULL')
        c.execute('BEGIN IMMEDIATE')
        yield c
        c.commit()
    except BaseException:
        c.rollback();raise
    finally:c.close()


def bootstrap_portfolio(path,state,snapshot,policy):
    """Trusted setup only, exclusive insert. Never an agent method or reset endpoint."""
    with write_connection(path,5) as c:
        c.execute('INSERT INTO financial_portfolios VALUES(?,?,?,?,?)',
                  (state.portfolio.portfolio_id,state_json(state),pack(asdict(snapshot)),pack(asdict(policy)),'0'))
        vault.append(c,state.portfolio.portfolio_id,'BOOTSTRAP',vault.view(c,state.portfolio.portfolio_id),snapshot.timestamp)


def update_market(path,portfolio,snapshot):
    """Trusted simulated price feed, serialized with all mandate/effect changes."""
    with write_connection(path,5) as c:
        row=c.execute('SELECT state_json FROM financial_portfolios WHERE portfolio_id=?',(portfolio,)).fetchone()
        s=replace(state_load(row['state_json']),version=state_load(row['state_json']).version+1,valuation_timestamp=snapshot.timestamp)
        c.execute('UPDATE financial_portfolios SET state_json=?,market_json=? WHERE portfolio_id=?',
                  (state_json(s),pack(asdict(snapshot)),portfolio))
        c.execute('INSERT INTO transaction_events(intent_id,portfolio_id,kind,state_version,event_time,data) VALUES(NULL,?,?,?,?,?)',
                  (portfolio,'MARKET',s.version,stamp(snapshot.timestamp),pack({'snapshot':asdict(snapshot)})))
        vault.append(c,portfolio,'MARKET',{'snapshot':snapshot,'state_version':s.version},snapshot.timestamp)


class TransactionExecutor:
    """Trusted execution capability, configured for an authenticated caller context."""
    def __init__(self,path,reader,owner,agent,portfolio,timeout=.5,reservation_seconds=30,fault=None):
        if Path(path).resolve()!=Path(reader.path).resolve():raise ValueError('authority and effects must share SQLite')
        if not 0<timeout<=5 or type(reservation_seconds) is not int or not 1<=reservation_seconds<=300:
            raise ValueError('bounded lock/TTL policy')
        self.path,self.reader,self.owner,self.agent,self.portfolio=path,reader,owner,agent,portfolio
        self.timeout,self.ttl,self.fault=timeout,reservation_seconds,fault

    def _hit(self,stage):
        if self.fault:self.fault(stage)

    def _now(self):return utc(self.reader.clock)

    def _event(self,c,intent,kind,version,data):
        if kind=='FILL':self._hit('F08')
        c.execute('INSERT INTO transaction_events(intent_id,portfolio_id,kind,state_version,event_time,data) VALUES(?,?,?,?,?,?)',
                  (intent,self.portfolio,kind,version,stamp(self._now()),pack(data)))
        row=c.execute('SELECT * FROM transactions WHERE intent_id=?',(intent,)).fetchone()
        vault.append(c,self.portfolio,'EVENT',{'event_kind':kind,'intent_id':intent,'state_version':version,
                     'event_id':c.execute('SELECT last_insert_rowid()').fetchone()[0],'data':data,
                     'order':json.loads(row['payload']) if row else None},self._now())

    def _base(self,c):
        r=c.execute('SELECT * FROM financial_portfolios WHERE portfolio_id=?',(self.portfolio,)).fetchone()
        if not r:raise ValueError('unknown portfolio')
        return state_load(r['state_json']),market_load(r['market_json']),policy_load(r['policy_json']),D(r['fees_total'])

    def _load(self,c,exclude=None):
        s,snap,policy,fees=self._base(c)
        pending=[]
        for r in c.execute('SELECT * FROM reservations WHERE portfolio_id=? ORDER BY intent_id',(self.portfolio,)):
            if r['intent_id']!=exclude:
                pending.append(PendingCommitment(r['mandate_id'],OrderIntent(**json.loads(r['order_json']))))
        return replace(s,pending=tuple(pending)),snap,policy,fees

    def _bump(self,c):
        s,_,_,_=self._base(c);s=replace(s,version=s.version+1)
        c.execute('UPDATE financial_portfolios SET state_json=? WHERE portfolio_id=?',(state_json(s),self.portfolio))
        return s.version

    def _transition(self,c,intent,status):
        row=c.execute('SELECT status FROM transactions WHERE intent_id=?',(intent,)).fetchone()
        if not row or status not in TRANSITIONS.get(row['status'],set()):raise ValueError('invalid transition')
        c.execute('UPDATE transactions SET status=? WHERE intent_id=?',(status,intent))
        self._event(c,intent,status,self._base(c)[0].version,{})

    def _result(self,c,intent,status,reason,**extra):
        value={'intent_id':intent,'status':status,'reason':reason,**extra}
        c.execute('UPDATE transactions SET result=? WHERE intent_id=?',(pack(value),intent))
        vault.append(c,self.portfolio,'OUTCOME',{'intent_id':intent,'result':value,'view':vault.view(c,self.portfolio)},self._now())
        return value

    def _close(self,c,intent,status,reason):
        vault.append(c,self.portfolio,'CLOSE',{'intent_id':intent,'status':status,'reason':reason},self._now())
        reserved=c.execute('DELETE FROM reservations WHERE intent_id=?',(intent,)).rowcount
        if reserved:self._bump(c)
        self._transition(c,intent,status)
        return self._result(c,intent,status,reason,state_version=self._base(c)[0].version)

    def _authority(self,c,i):
        code,m=self.reader.check(i.mandate_id,i.mandate_version,self.owner,i.agent_id,i.portfolio_id,connection=c)
        vault.append(c,self.portfolio,'AUTHORITY',{'intent':i.normalized(),'owner_id':self.owner,'claimed':code},self._now())
        return code,m

    def _risk(self,c,m,s,snap,i,policy,phase,clock=None):
        when=utc(clock or self.reader.clock)
        r=evaluate_risk(self._effective(m),self.agent,s,snap,i.risk_order(),policy,lambda:when,rules_version=2)
        vault.append(c,self.portfolio,'DECISION',{'decision_id':uuid.uuid4().hex,'phase':phase,'intent':i.normalized(),
            'owner_id':self.owner,'mandate_digest':digest(m.payload()),'state':s,'market':snap,'policy':policy,
            'verdict':str(r.decision),'reasons':r.reasons,'calculations':r.metrics,'rules':r.rules,'projected':r.projected},when,schema_version=2)
        return r

    def _effective(self,m):
        if m.schema_version==1:
            return replace(m,max_order_usd=min(m.max_order_usd,D('35000')),
                           minimum_cash_usd=max(m.minimum_cash_usd,D('50000')),
                           max_concentration=min(m.max_concentration,D('.05')))
        return m

    def _recover(self,c):
        self._hit('F09');count=0
        rows=c.execute('SELECT r.*,t.payload FROM reservations r JOIN transactions t USING(intent_id) WHERE r.portfolio_id=? ORDER BY r.intent_id',(self.portfolio,)).fetchall()
        for row in rows:
            i=ExecutableIntent.from_payload(json.loads(row['payload']));code,_=self._authority(c,i)
            if self._now()>=timestamp(row['expires_at']):
                self._close(c,i.intent_id,'EXPIRED','RESERVATION_EXPIRED');count+=1
            elif code!='ACTIVE':
                self._close(c,i.intent_id,'CANCELLED',code);count+=1
        return count

    def _request(self,intent,key):
        identity(key)
        p=intent.normalized()
        if intent.agent_id!=self.agent or intent.portfolio_id!=self.portfolio:raise ValueError('caller mismatch')
        return canonical(p).decode(),digest(p)

    def _existing(self,c,i,key,hash_value):
        rows=c.execute('SELECT * FROM transactions WHERE intent_id=? OR authorization_id=? OR (portfolio_id=? AND agent_id=? AND idempotency_key=?)',
                       (i.intent_id,i.authorization_id,self.portfolio,self.agent,key)).fetchall()
        if not rows:return None
        if len(rows)!=1:return {'status':'CONFLICT','reason':'IDEMPOTENCY_CONFLICT'}
        r=rows[0]
        if r['intent_id']!=i.intent_id or r['digest']!=hash_value or r['idempotency_key']!=key:
            return {'status':'CONFLICT','reason':'IDEMPOTENCY_CONFLICT'}
        return json.loads(r['result'])

    def _run(self,operation):
        try:
            with localcontext() as ctx:
                ctx.prec=60
                with write_connection(self.path,self.timeout) as c:
                    value=operation(c)
                    vault.append(c,self.portfolio,'CALL_RESULT',{'result':value,'view':vault.view(c,self.portfolio)},self._now())
                    return value
        except sqlite3.OperationalError as error:
            return {'status':'RETRY' if 'locked' in str(error).lower() or 'busy' in str(error).lower() else 'ERROR',
                    'reason':'DATABASE_BUSY' if 'locked' in str(error).lower() or 'busy' in str(error).lower() else 'DATABASE_ERROR'}
        except (sqlite3.DatabaseError,ValueError,TypeError,KeyError,ArithmeticError):
            return {'status':'ERROR','reason':'TRANSACTION_ERROR'}
        except Exception:
            return {'status':'ERROR','reason':'INTERNAL_TRANSACTION_ERROR'}

    def recover(self):return self._run(lambda c:{'status':'RECOVERED','released':self._recover(c)})

    def propose(self,intent,key):
        try:payload,hashed=self._request(intent,key)
        except (ValueError,TypeError,AttributeError,ArithmeticError):
            return self._run(lambda c:(vault.append(c,self.portfolio,'INVALID_REQUEST',{'raw':vault.raw(intent),'key':vault.raw(key),'input_type':type(intent).__name__,'expected_agent':self.agent},self._now()) or {'status':'INVALID_INPUT','reason':'INVALID_ORDER'}))
        def operation(c):
            self._hit('F01');self._recover(c)
            vault.append(c,self.portfolio,'REQUEST',{'operation':'PROPOSE','intent':json.loads(payload),'key':key,'digest':hashed},self._now())
            existing=self._existing(c,intent,key,hashed)
            if existing is not None:self._hit('F10');return existing
            c.execute('INSERT INTO transactions VALUES(?,?,?,?,?,?,?,?,?,?)',
                (intent.intent_id,self.portfolio,self.agent,key,intent.authorization_id,payload,hashed,'PROPOSED',None,'{}'))
            self._event(c,intent.intent_id,'PROPOSED',self._base(c)[0].version,{'digest':hashed})
            self._transition(c,intent.intent_id,'VALIDATING')
            code,m=self._authority(c,intent)
            if code!='ACTIVE':return self._close(c,intent.intent_id,'DENIED',code)
            if self._now()>=timestamp(intent.expires_at):return self._close(c,intent.intent_id,'EXPIRED','ORDER_EXPIRED')
            s,snap,policy,_=self._load(c)
            r=self._risk(c,m,s,snap,intent,policy,'PROPOSE')
            if r.decision!='ALLOW':return self._close(c,intent.intent_id,'DENIED',r.reasons[0])
            if not D(intent.minimum_price)<=r.metrics['bounded_execution_price']<=D(intent.maximum_price):
                return self._close(c,intent.intent_id,'DENIED','EXECUTION_PRICE_BOUND')
            self._hit('F02');self._transition(c,intent.intent_id,'AUTHORIZED')
            expiry=min(self._now()+timedelta(seconds=self.ttl),timestamp(intent.expires_at),m.expires_at)
            material={'intent_digest':hashed,'mandate_digest':digest(m.payload()),'state_version':s.version,
                      'snapshot_digest':digest(json.loads(pack(asdict(snap)))),'nonce':uuid.uuid4().hex}
            binding=digest(material)
            vault.append(c,self.portfolio,'BINDING',{'intent_id':intent.intent_id,'material':material,'binding':binding,
                'snapshot':json.loads(pack(asdict(snap))),'expires_at':stamp(expiry),'order':intent.normalized()},self._now())
            c.execute('UPDATE transactions SET binding=? WHERE intent_id=?',(binding,intent.intent_id))
            c.execute('INSERT INTO reservations VALUES(?,?,?,?,?,?,?,?,?,?)',
                (intent.intent_id,self.portfolio,stamp(expiry),intent.mandate_id,pack(asdict(intent.risk_order())),
                 str(r.metrics['order_gross']+r.metrics['fees'] if intent.side=='BUY' else max(D(0),r.metrics['fees']-r.metrics['order_gross'])),
                 intent.quantity if intent.side=='SELL' else 0,str(intent.quantity*r.metrics['valuation_price']),s.version,digest(json.loads(pack(asdict(snap))))))
            self._hit('F03');self._bump(c);self._transition(c,intent.intent_id,'RESERVED')
            return self._result(c,intent.intent_id,'RESERVED','AUTHORIZED',binding=binding,state_version=s.version,
                                reservation_expires_at=stamp(expiry),intent_digest=hashed)
        result=self._run(operation)
        if result.get('status')=='RESERVED':self._hit('F04')
        return result

    def execute(self,intent,key,binding):
        try:_,hashed=self._request(intent,key)
        except (ValueError,TypeError,AttributeError,ArithmeticError):return {'status':'INVALID_INPUT','reason':'INVALID_ORDER'}
        def operation(c):
            vault.append(c,self.portfolio,'REQUEST',{'operation':'EXECUTE','intent':intent.normalized(),'key':key,'digest':hashed,'binding':binding},self._now())
            self._recover(c);prior=self._existing(c,intent,key,hashed)
            if prior is None:return {'status':'DENIED','reason':'TRANSACTION_UNKNOWN'}
            if prior.get('status')!='RESERVED':self._hit('F10');return prior
            row=c.execute('SELECT binding FROM transactions WHERE intent_id=?',(intent.intent_id,)).fetchone()
            if type(binding) is not str or binding!=row['binding']:return {'status':'CONFLICT','reason':'AUTHORIZATION_BINDING'}
            code,m=self._authority(c,intent)
            if code!='ACTIVE':return self._close(c,intent.intent_id,'CANCELLED',code)
            if self._now()>=timestamp(intent.expires_at):return self._close(c,intent.intent_id,'EXPIRED','ORDER_EXPIRED')
            s,snap,policy,fees=self._load(c,exclude=intent.intent_id)
            r=self._risk(c,m,s,snap,intent,policy,'EXECUTE')
            if r.decision!='ALLOW':return self._close(c,intent.intent_id,'FAILED',r.reasons[0])
            if not D(intent.minimum_price)<=r.metrics['bounded_execution_price']<=D(intent.maximum_price):
                return self._close(c,intent.intent_id,'FAILED','EXECUTION_PRICE_BOUND')
            self._transition(c,intent.intent_id,'EXECUTING')
            post=PortfolioState(s.portfolio,CashBalance(r.projected.total_cash),
                 tuple(Position(i,REGISTRY[i],q) for i,q in r.projected.quantities),(),r.projected.spent,s.version+1,snap.timestamp)
            c.execute('UPDATE financial_portfolios SET state_json=?,fees_total=? WHERE portfolio_id=?',
                      (state_json(post),str(fees+r.metrics['fees']),self.portfolio))
            self._hit('F05')
            c.execute('DELETE FROM reservations WHERE intent_id=?',(intent.intent_id,))
            self._transition(c,intent.intent_id,'COMMITTED')
            self._hit('F06')
            # One trusted final time sample for authority, quote freshness and TTL.
            # All data used below remains protected by this same SQLite writer lock.
            final_now=self._now()
            final_reader=AuthorityReader(self.path,self.reader.trusted,lambda:final_now)
            last_code,final_m=final_reader.check(intent.mandate_id,intent.mandate_version,
                              self.owner,self.agent,self.portfolio,connection=c)
            if last_code!='ACTIVE' or final_now>=min(timestamp(intent.expires_at),timestamp(prior['reservation_expires_at'])):
                raise ValueError('authority/time invalid at final linearization point')
            final_risk=self._risk(c,final_m,s,snap,intent,policy,'FINAL',lambda:final_now)
            if final_risk.decision!='ALLOW':
                raise ValueError('financial evidence invalid at final linearization point')
            self._event(c,intent.intent_id,'FILL',post.version,{'intent_digest':hashed,'binding':binding,
                        'cash_before':s.cash.total,'cash_after':post.cash.total,'quantity':intent.quantity,'side':intent.side,
                        'execution_price':r.metrics['bounded_execution_price'],'gross':r.metrics['order_gross'],'fees':r.metrics['fees'],
                        'nav_before':r.metrics['nav'],'nav_after':r.projected.nav,'market_snapshot':snap.snapshot_id,
                        'evaluated_state_version':s.version,'mandate_digest':digest(m.payload()),
                        'mandate_id':m.mandate_id,'mandate_version':m.version,'authorization_time':final_now.isoformat()})
            result=self._result(c,intent.intent_id,'COMMITTED','FILLED',binding=binding,cash=str(post.cash.total),
                          quantity=dict(r.projected.quantities)[intent.instrument_id],fees=str(r.metrics['fees']),state_version=post.version)
            return result
        result=self._run(operation)
        if result.get('status')=='COMMITTED':self._hit('F07')
        return result

    def submit(self,intent,key):
        result=self.propose(intent,key)
        if result.get('status')=='RESERVED':return self.execute(intent,key,result['binding'])
        return result

    def cancel(self,intent,key):
        try:_,hashed=self._request(intent,key)
        except (ValueError,TypeError,AttributeError,ArithmeticError):return {'status':'INVALID_INPUT','reason':'INVALID_ORDER'}
        def operation(c):
            prior=self._existing(c,intent,key,hashed)
            if prior is None:return {'status':'DENIED','reason':'TRANSACTION_UNKNOWN'}
            if prior.get('status')!='RESERVED':return prior
            return self._close(c,intent.intent_id,'CANCELLED','OWNER_OR_AGENT_CANCELLED')
        return self._run(operation)

    def inspect(self):
        with closing(sqlite3.connect(self.path)) as c:
            c.row_factory=sqlite3.Row;c.execute('BEGIN');s,snap,p,fees=self._load(c)
            return {'state':s,'market':snap,'policy':p,'fees_total':fees,
                    'transactions':[dict(r) for r in c.execute('SELECT * FROM transactions WHERE portfolio_id=? ORDER BY intent_id',(self.portfolio,))],
                    'reservations':[dict(r) for r in c.execute('SELECT * FROM reservations WHERE portfolio_id=?',(self.portfolio,))],
                    'events':[dict(r) for r in c.execute('SELECT * FROM transaction_events WHERE portfolio_id=? ORDER BY sequence',(self.portfolio,))]}
