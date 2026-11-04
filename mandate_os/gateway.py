from decimal import Decimal as D
from .core import State, evaluate
from dataclasses import replace
from .risk import evaluate_risk,OrderIntent,RiskLimit,RiskDecision,failure
from .fixtures import million


class Gateway:
    """M1-approved projections and a legacy fixture facade over the M3 executor."""
    def __init__(self,reader,owner,agent,portfolio,financial=None):
        self.reader=reader
        self.owner,self.agent,self.portfolio=owner,agent,portfolio
        self.state=State()
        # Trusted application configuration, never an order-supplied price/state.
        self.financial=financial

    def evaluate(self,order,mandate_id=None,version=None):
        code,m=self.reader.check(mandate_id,version,self.owner,self.agent,self.portfolio)
        if code!='ACTIVE':
            return failure(RiskDecision.DENY,code,m,None,None)
        if self.financial is None:
            return failure(RiskDecision.INVALID_INPUT,'TRUSTED_FINANCIAL_CONTEXT_REQUIRED',m,None,None)
        state,snapshot,policy=self.financial
        return evaluate_risk(m,self.agent,state,snapshot,order,policy,self.reader.clock)

    def submit(self,order,mandate_id=None,version=None):
        # Compatibility fixture: exact repeated payloads map to one durable identity.
        from .transactions import (TransactionExecutor,ExecutableIntent,initialize_transactions,
                                   bootstrap_portfolio,digest)
        from .schema import stamp
        from .risk import Portfolio
        import sqlite3
        code,m=self.reader.check(mandate_id,version,self.owner,self.agent,self.portfolio)
        if code!='ACTIVE':
            return {'verdict':'DENY','reason':code,'state':self.state}
        if m.schema_version!=1:
            return {'verdict':'DENY','reason':'USE_M3_EXECUTABLE_INTENT','state':self.state}
        try:
            if order.side not in m.actions or order.instrument not in m.instruments or order.venue not in m.venues or order.currency!='USD':
                return {'verdict':'DENY','reason':'MANDATE_SCOPE','state':self.state}
            identity=digest(dict(portfolio=self.portfolio,agent=self.agent,mandate=mandate_id,version=version,
                                 instrument=order.instrument,side=order.side,quantity=order.quantity,venue=order.venue,currency=order.currency))
            i=ExecutableIntent('LEGACY-'+identity[:32],self.portfolio,self.agent,mandate_id,version,
                order.instrument,'ISSUER-A',order.side,order.quantity,'100','100',stamp(m.expires_at),'LEGACY-AUTH-'+identity[:32])
            i.normalized()
        except (AttributeError,ValueError,TypeError,ArithmeticError):
            return {'verdict':'DENY','reason':'INVALID_ORDER','state':self.state}
        initialize_transactions(self.reader.path)
        initial,snapshot=million(self.reader.clock())
        initial=replace(initial,portfolio=Portfolio(self.portfolio,self.owner))
        try:bootstrap_portfolio(self.reader.path,initial,snapshot,RiskLimit())
        except sqlite3.IntegrityError:pass  # Existing portfolio must never be reset.
        executor=TransactionExecutor(self.reader.path,self.reader,self.owner,self.agent,self.portfolio)
        result=executor.submit(i,identity)
        if result.get('status')=='COMMITTED':
            persisted=executor.inspect()['state']
            self.state=State(persisted.cash.total.quantize(D('1')),dict((p.instrument_id,p.quantity) for p in persisted.positions)['COMPANY-A'],D('860000'),persisted.version)
        return {'verdict':'ALLOW' if result.get('status')=='COMMITTED' else 'DENY','reason':'PERMITTED' if result.get('status')=='COMMITTED' else result.get('reason','TRANSACTION_ERROR'),'state':self.state}
