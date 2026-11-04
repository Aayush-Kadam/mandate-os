from dataclasses import dataclass, replace
from decimal import Decimal as D


@dataclass(frozen=True)
class State:
    cash: D = D('100000')
    company_a: int = 400
    other_value: D = D('860000')
    version: int = 0

    @property
    def nav(self):
        return self.cash + self.company_a * D('100') + self.other_value


@dataclass(frozen=True)
class Order:
    side: str
    quantity: int
    instrument: str = 'COMPANY-A'
    venue: str = 'SIM-A'
    currency: str = 'USD'


def evaluate(state, order):
    """Gate 0 pure calculation. Fixed trusted price, zero fees, no pending orders."""
    if (type(order.quantity) is not int or order.quantity <= 0
            or order.side not in ('BUY', 'SELL')
            or (order.instrument, order.venue, order.currency) != ('COMPANY-A', 'SIM-A', 'USD')):
        return 'DENY', 'INVALID_ORDER', state
    notional = D(order.quantity) * D('100')
    if notional > D('35000'):
        return 'DENY', 'ORDER_LIMIT', state
    direction = 1 if order.side == 'BUY' else -1
    projected = replace(state, cash=state.cash-direction*notional,
                        company_a=state.company_a+direction*order.quantity,
                        version=state.version+1)
    if projected.cash < D('50000'):
        return 'DENY', 'MINIMUM_CASH', state
    if projected.company_a < 0:
        return 'DENY', 'SHORT_SALE', state
    # Cross multiplication avoids rounded ratios deciding authorization.
    if projected.nav <= 0 or D(projected.company_a)*100 > D('.05')*projected.nav:
        return 'DENY', 'RISK_ISSUER_CONCENTRATION', state
    return 'ALLOW', 'PERMITTED', projected


class Simulator:
    """Compatibility facade; execution requires an M1-authorized gateway."""
    def __init__(self, gateway=None, mandate_id=None, version=None):
        self.gateway = gateway
        self.mandate_id, self.version = mandate_id, version

    @property
    def state(self):
        return self.gateway.state if self.gateway else State()

    def submit(self, order):
        if self.gateway is None:
            return {'verdict':'DENY','reason':'MANDATE_REQUIRED','state':self.state}
        return self.gateway.submit(order,self.mandate_id,self.version)
