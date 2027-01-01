"""Pure, bounded, sequential M2 financial projections. Never executes trades."""
from dataclasses import dataclass,replace
from datetime import datetime,timedelta
from decimal import Decimal as D, localcontext,ROUND_CEILING,ROUND_FLOOR
from enum import StrEnum
from .schema import Mandate,utc
from .universe import REGISTRY


class RiskDecision(StrEnum):
    ALLOW='ALLOW'
    DENY='DENY'
    STALE_STATE='STALE_STATE'
    INVALID_INPUT='INVALID_INPUT'
    ERROR='ERROR'


@dataclass(frozen=True)
class Instrument:
    instrument_id: str
    issuer_id: str
    currency: str = 'USD'
    asset_class: str = 'US_EQUITIES'


@dataclass(frozen=True)
class Issuer:
    issuer_id: str


@dataclass(frozen=True)
class CashBalance:
    total: D
    currency: str = 'USD'


@dataclass(frozen=True)
class Position:
    instrument_id: str
    issuer_id: str
    quantity: int
    currency: str = 'USD'


@dataclass(frozen=True)
class MarketPrice:
    instrument_id: str
    price: D
    timestamp: datetime
    source: str = 'SIM-PRICES'
    currency: str = 'USD'
    valid: bool = True


@dataclass(frozen=True)
class MarketSnapshot:
    snapshot_id: str
    timestamp: datetime
    prices: tuple[MarketPrice,...]


@dataclass(frozen=True)
class OrderIntent:
    intent_id: str
    instrument_id: str
    issuer_id: str
    side: str
    quantity: int
    venue: str = 'SIM-A'
    currency: str = 'USD'
    execution_price: D | None = None


@dataclass(frozen=True)
class PendingCommitment:
    mandate_id: str
    order: OrderIntent


@dataclass(frozen=True)
class Portfolio:
    portfolio_id: str
    owner_id: str
    base_currency: str = 'USD'


@dataclass(frozen=True)
class PortfolioState:
    portfolio: Portfolio
    cash: CashBalance
    positions: tuple[Position,...]
    pending: tuple[PendingCommitment,...]
    spent: tuple[tuple[str,D],...]
    version: int
    valuation_timestamp: datetime


@dataclass(frozen=True)
class RiskLimit:
    max_quote_age_seconds: int = 300
    source: str = 'SIM-PRICES'
    fixed_fee: D = D('0')
    fee_rate: D = D('0')
    slippage: D = D('0')


@dataclass(frozen=True)
class ProjectedPortfolioState:
    total_cash: D
    reserved_cash: D
    available_cash: D
    quantities: tuple[tuple[str,int],...]
    nav: D
    conservative_nav: D
    issuer_values: tuple[tuple[str,D],...]
    issuer_bounds: tuple[tuple[str,D],...]
    spent: tuple[tuple[str,D],...]
    state_version: int


@dataclass(frozen=True)
class RiskEvaluation:
    decision: RiskDecision
    reasons: tuple[str,...]
    mandate_version: int | None
    state_version: int | None
    snapshot_id: str | None
    metrics: dict
    rules: tuple[tuple[str,bool],...]
    projected: ProjectedPortfolioState | None


class BadInput(ValueError):pass
class Stale(ValueError):pass


def amount(value,places=2,positive=False):
    if type(value) is not D or not value.is_finite() or value<0 or value>=D('1e12'):
        raise BadInput('invalid exact number')
    if value.as_tuple().exponent < -places or (positive and value<=0):
        raise BadInput('invalid numeric precision or sign')
    return value


def quantity(value,zero=False):
    if type(value) is not int or not (0 if zero else 1)<=value<=10**9:
        raise BadInput('invalid quantity')


def aware(value):
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise BadInput('aware timestamp required')


def identity(value):
    if type(value) is not str or not value or len(value)>64:
        raise BadInput('invalid identity')


def valid_order(o):
    if type(o) is not OrderIntent:raise BadInput('invalid order type')
    identity(o.intent_id);quantity(o.quantity)
    if o.instrument_id not in REGISTRY or REGISTRY[o.instrument_id]!=o.issuer_id:
        raise BadInput('instrument issuer mismatch')
    if o.side not in ('BUY','SELL') or o.venue!='SIM-A' or o.currency!='USD':
        raise BadInput('unsupported order scope')
    if o.execution_price is not None:amount(o.execution_price,4,True)


def cost(o,prices,policy):
    q=prices[o.instrument_id]
    low=(q*(1-policy.slippage)).quantize(D('.0001'),rounding=ROUND_FLOOR)
    high=(q*(1+policy.slippage)).quantize(D('.0001'),rounding=ROUND_CEILING)
    if low<=0:raise BadInput('invalid execution bound')
    if o.execution_price is not None and not low<=o.execution_price<=high:
        raise BadInput('execution price outside bound')
    price=high if o.side=='BUY' else low
    gross=(price*o.quantity).quantize(D('.01'),rounding=ROUND_CEILING if o.side=='BUY' else ROUND_FLOOR)
    fee=(policy.fixed_fee+policy.fee_rate*gross).quantize(D('.01'),rounding=ROUND_CEILING)
    loss=gross-D(o.quantity)*q+fee if o.side=='BUY' else D(o.quantity)*q-gross+fee
    return gross,fee,loss,price,low,high


def evaluate_risk(m,agent,state,snapshot,order,policy,clock,*,rules_version=2):
    """Pure calculator; supplied mandate is not proof of authority. Use Gateway for that."""
    try:
        if type(rules_version) is not int or rules_version not in (1,2):
            raise BadInput('unknown risk rules version')
        with localcontext() as context:
            context.prec=60
            return _evaluate(m,agent,state,snapshot,order,policy,clock,rules_version)
    except Stale as error:
        return failure(RiskDecision.STALE_STATE,str(error),m,state,snapshot)
    except (ValueError,TypeError,AttributeError,KeyError,ArithmeticError) as error:
        return failure(RiskDecision.INVALID_INPUT,'INVALID_FINANCIAL_INPUT',m,state,snapshot)
    except Exception:
        return failure(RiskDecision.ERROR,'RISK_ENGINE_ERROR',m,state,snapshot)


def failure(decision,reason,m,state,snapshot):
    return RiskEvaluation(decision,(reason,),getattr(m,'version',None),getattr(state,'version',None),
                          getattr(snapshot,'snapshot_id',None),{},(),None)


def _evaluate(m,agent,s,snap,o,policy,clock,rules_version):
    # Revalidate schema even for directly constructed dataclass values.
    m=Mandate.parse(m.payload())
    valid_order(o)
    if type(s) is not PortfolioState or type(snap) is not MarketSnapshot or type(policy) is not RiskLimit:
        raise BadInput('invalid model type')
    if type(s.portfolio) is not Portfolio or type(s.cash) is not CashBalance:
        raise BadInput('invalid portfolio')
    if any(type(x) is not tuple for x in (s.positions,s.pending,s.spent,snap.prices)):
        raise BadInput('immutable tuples required')
    if len(s.positions)>50 or len(s.pending)>100 or len(snap.prices)>50 or len(s.spent)>100:
        raise BadInput('bounded model exceeded')
    identity(s.portfolio.portfolio_id);identity(s.portfolio.owner_id);identity(snap.snapshot_id)
    if s.portfolio.base_currency!='USD' or s.cash.currency!='USD':raise BadInput('unsupported state currency')
    amount(s.cash.total);quantity(s.version,True);aware(s.valuation_timestamp);aware(snap.timestamp)
    if s.valuation_timestamp!=snap.timestamp:raise Stale('VALUATION_SNAPSHOT_MISMATCH')
    now=utc(clock)
    if type(policy.max_quote_age_seconds) is not int or not 0<=policy.max_quote_age_seconds<=86400:
        raise BadInput('quote policy')
    identity(policy.source);amount(policy.fixed_fee);amount(policy.fee_rate,6);amount(policy.slippage,6)
    if policy.fee_rate>1 or policy.slippage>=1:raise BadInput('fee/slippage policy')
    if not timedelta(0)<=now-snap.timestamp<=timedelta(seconds=policy.max_quote_age_seconds):
        raise Stale('MARKET_SNAPSHOT_STALE')
    prices={}
    for p in snap.prices:
        if type(p) is not MarketPrice or p.instrument_id not in REGISTRY or p.instrument_id in prices:
            raise BadInput('invalid quote identity')
        amount(p.price,4,True);aware(p.timestamp)
        if p.currency!='USD' or p.source!=policy.source or p.valid is not True or p.timestamp!=snap.timestamp:
            raise BadInput('invalid market evidence')
        prices[p.instrument_id]=p.price
    positions={}
    for p in s.positions:
        if type(p) is not Position or p.instrument_id not in REGISTRY or p.instrument_id in positions:
            raise BadInput('duplicate or unsupported position')
        if p.issuer_id!=REGISTRY[p.instrument_id] or p.currency!='USD':raise BadInput('position mapping')
        quantity(p.quantity,True);positions[p.instrument_id]=p.quantity
    required=set(positions)|{o.instrument_id}
    reserved=D(0);losses=D(0);pending_buys={};reserved_shares={};pending_spend={};ids={o.intent_id}
    for commitment in s.pending:
        if type(commitment) is not PendingCommitment:raise BadInput('commitment type')
        identity(commitment.mandate_id);p=commitment.order;valid_order(p)
        if p.intent_id in ids:raise BadInput('duplicate pending intent')
        ids.add(p.intent_id);required.add(p.instrument_id)
    if not required<=prices.keys():raise Stale('MISSING_MARKET_PRICE')
    spent={}
    for mid,value in s.spent:
        identity(mid);amount(value)
        if mid in spent:raise BadInput('duplicate spending identity')
        spent[mid]=value
    for commitment in s.pending:
        p=commitment.order;gross,fee,loss,*_=cost(p,prices,policy);losses+=loss
        if p.side=='BUY':
            reserved+=gross+fee
            pending_buys[p.instrument_id]=pending_buys.get(p.instrument_id,0)+p.quantity
            pending_spend[commitment.mandate_id]=pending_spend.get(commitment.mandate_id,D(0))+gross+fee
        else:
            # A sale normally adds cash, but a fee larger than proceeds is a debit.
            reserved+=max(D(0),fee-gross)
            reserved_shares[p.instrument_id]=reserved_shares.get(p.instrument_id,0)+p.quantity
    if reserved>s.cash.total or any(q>positions.get(i,0) for i,q in reserved_shares.items()):
        raise BadInput('invalid existing reservations')
    def values(qty):
        issuers={}
        for i,q in qty.items():
            issuer=REGISTRY[i];issuers[issuer]=issuers.get(issuer,D(0))+q*prices[i]
        return issuers
    def bounds(qty):
        q=dict(qty)
        for i,n in pending_buys.items():q[i]=q.get(i,0)+n
        return values(q)
    pre_values=values(positions);nav=s.cash.total+sum(pre_values.values(),D(0));pre_bound=bounds(positions)
    if nav<=0 or nav-losses<=0:raise BadInput('nonpositive NAV')
    gross,fee,loss,price,low,high=cost(o,prices,policy)
    buy=o.side=='BUY';cash=s.cash.total-gross-fee if buy else s.cash.total+gross-fee
    post=dict(positions);post[o.instrument_id]=post.get(o.instrument_id,0)+(o.quantity if buy else -o.quantity)
    post_values=values(post);post_nav=cash+sum(post_values.values(),D(0));post_bound=bounds(post)
    conservative_nav=post_nav-losses
    available=cash-reserved
    cumulative=spent.get(m.mandate_id,D(0))+pending_spend.get(m.mandate_id,D(0))+(gross+fee if buy else D(0))
    rules=[]
    def rule(code,condition):rules.append((code,bool(condition)))
    rule('MANDATE_SCOPE',agent==m.agent_id and s.portfolio.owner_id==m.owner_id and s.portfolio.portfolio_id==m.portfolio_id
         and o.side in m.actions and o.instrument_id in m.instruments and o.issuer_id in m.issuers and o.venue in m.venues)
    rule('ORDER_LIMIT',gross<=m.max_order_usd)
    rule('SHORT_SALE',post[o.instrument_id]>=reserved_shares.get(o.instrument_id,0))
    rule('MINIMUM_CASH',available>=m.minimum_cash_usd and cash>=0)
    rule('CUMULATIVE_LIMIT',m.max_cumulative_usd is None or cumulative<=m.max_cumulative_usd)
    next_spent=spent.get(m.mandate_id,D(0))+(gross+fee if buy else D(0))
    rule('MODEL_CAPACITY',s.version<10**9 and cash<D('1e12') and next_spent<D('1e12')
         and all(q<=10**9 and q+pending_buys.get(i,0)<=10**9 for i,q in post.items())
         and all(post.get(i,0)+q<=10**9 for i,q in pending_buys.items())
         # V2 reserves a spending-identity slot for every outstanding BUY.
         and (rules_version==1 or not buy or len(set(spent)|set(pending_spend)|{m.mandate_id})<=100))
    exposure_ok=conservative_nav>0 and all(v<=m.max_concentration*conservative_nav for v in post_bound.values())
    reducing=False
    if not exposure_ok and not buy and m.allow_risk_reducing and conservative_nav>0:
        reducing=True;improved=False
        for issuer in set(pre_bound)|set(post_bound):
            a=pre_bound.get(issuer,D(0));b=post_bound.get(issuer,D(0))
            if b>m.max_concentration*conservative_nav:
                if a<=m.max_concentration*(nav-losses) or b*(nav-losses)>a*conservative_nav:
                    reducing=False
            if a>m.max_concentration*(nav-losses) and b*(nav-losses)<a*conservative_nav:improved=True
        reducing=reducing and improved
    rule('RISK_ISSUER_CONCENTRATION',exposure_ok or reducing)
    reasons=tuple(code for code,ok in rules if not ok)
    new_spent=dict(spent)
    if buy:new_spent[m.mandate_id]=new_spent.get(m.mandate_id,D(0))+gross+fee
    projected=ProjectedPortfolioState(cash,reserved,available,tuple(sorted(post.items())),post_nav,conservative_nav,
                                     tuple(sorted(post_values.items())),tuple(sorted(post_bound.items())),tuple(sorted(new_spent.items())),s.version+1)
    metrics={'nav':nav,'pre_issuer_values':pre_values,'pre_issuer_bounds':pre_bound,'pre_conservative_nav':nav-losses,
             'pre_exposure':{i:v/nav for i,v in pre_values.items()},'post_exposure':{i:v/post_nav for i,v in post_values.items()} if post_nav>0 else {},
             'conservative_exposure':{i:v/conservative_nav for i,v in post_bound.items()} if conservative_nav>0 else {},
             'pre_total_cash':s.cash.total,'pre_reserved_cash':reserved,'pre_available_cash':s.cash.total-reserved,
             'order_gross':gross,'fees':fee,'valuation_price':prices[o.instrument_id],'expected_execution_price':prices[o.instrument_id],
             'bounded_execution_price':price,'minimum_execution_price':low,'maximum_execution_price':high,
             'order_cash_obligation':gross+fee if buy else fee,'nav_loss':loss,'pending_nav_loss':losses,'cumulative_obligation':cumulative,
             'marked_positions':tuple((i,REGISTRY[i],q,prices[i],q*prices[i]) for i,q in sorted(positions.items()))}
    return RiskEvaluation(RiskDecision.DENY if reasons else RiskDecision.ALLOW,
                          reasons or (('RISK_REDUCING',) if reducing else ('PERMITTED',)),m.version,s.version,snap.snapshot_id,metrics,tuple(rules),projected)
